import json
from datetime import date, datetime, timedelta, timezone

import pytest

from weather_pipeline.ingestion import archive, forecast, geocoding
from weather_pipeline.ingestion.http import ApiResponse, HttpClient
from weather_pipeline.ingestion.sample import (
    SampleClient,
    SampleError,
    build_sample,
    make_client,
)

VARIABLES = ("temperature_2m", "rain")
CITIES = [
    {"name": "Chicago", "admin1": "Illinois", "country_code": "US"},
    {"name": "Springfield", "admin1": "Illinois", "country_code": "US"},
]
COORDS = {"Chicago": (41.85, -87.65), "Springfield": (39.80172, -89.64371)}
FETCHED_AT = datetime(2026, 11, 23, 15, 30, tzinfo=timezone.utc)


def hourly(start: date, end: date, offset: float = 0.0):
    n = ((end - start).days + 1) * 24
    t0 = datetime(start.year, start.month, start.day)
    times = [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
    return {"time": times, **{v: [offset + i for i in range(n)] for v in VARIABLES}}


class FakeApi:
    """Plays the live API while the sample is built."""

    def __init__(self):
        self.call_count = 0

    def get_json(self, url, params=None):
        self.call_count += 1
        if url == geocoding.GEOCODING_URL:
            lat, lon = COORDS[params["name"]]
            payload = {"results": [
                {"name": params["name"], "admin1": "Missouri", "country_code": "US",
                 "latitude": 1.0, "longitude": 2.0, "timezone": "America/Chicago"},
                {"name": params["name"], "admin1": "Illinois", "country_code": "US",
                 "latitude": lat, "longitude": lon, "elevation": 180.0,
                 "timezone": "America/Chicago"},
            ]}
        elif url == archive.ARCHIVE_URL:
            s, e = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
            payload = {"latitude": params["latitude"] + 0.01, "longitude": params["longitude"],
                       "hourly_units": {"time": "iso8601", "temperature_2m": "°C", "rain": "mm"},
                       "hourly": hourly(s, e)}
        elif url == forecast.FORECAST_URL:
            today = FETCHED_AT.date()
            payload = {"hourly": hourly(today, today + timedelta(days=params["forecast_days"] - 1), 100)}
        else:
            raise AssertionError(url)
        return ApiResponse(url=f"{url}?fake", payload=payload, fetched_at=FETCHED_AT)


@pytest.fixture
def sample_dir(tmp_path, monkeypatch):
    # build_sample ends the window "today"; pin today to FETCHED_AT's date.
    import weather_pipeline.ingestion.sample as sample_mod

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return FETCHED_AT

    monkeypatch.setattr(sample_mod, "datetime", FixedDatetime)
    build_sample(FakeApi(), tmp_path, CITIES, start=date(2026, 10, 26),
                 variables=VARIABLES, model="ecmwf_ifs", forecast_days=7)
    return tmp_path


def test_manifest_has_what_resolve_clock_needs(sample_dir):
    manifest = json.loads((sample_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["as_of"] == "2026-11-23T15:30:00Z"
    assert manifest["window_start"] == "2026-10-26"
    assert manifest["window_end"] == "2026-11-23"
    assert len(manifest["responses"]) == 6  # three per city
    assert {e["file"] for e in manifest["responses"]} >= {
        "geocoding/springfield_illinois_us.json", "archive/chicago_illinois_us.json",
    }


def test_resolve_clock_reads_the_manifest(sample_dir, monkeypatch):
    from weather_pipeline.tasks import resolve_clock

    settings = type("S", (), {"source_mode": "sample", "sample_dir": sample_dir})()
    clock = resolve_clock(settings)
    assert clock.as_of == FETCHED_AT
    assert (clock.available_start, clock.available_end) == (date(2026, 10, 26), date(2026, 11, 23))


def test_geocoding_replays_with_match_rule(sample_dir):
    client = SampleClient(sample_dir)
    geo, resp = geocoding.geocode(client, CITIES[1])
    assert (geo.latitude, geo.longitude) == COORDS["Springfield"]  # not Missouri's
    assert resp.fetched_at == FETCHED_AT
    assert client.call_count == 0


def test_archive_replays_only_requested_days(sample_dir):
    client = SampleClient(sample_dir)
    chicago = {**CITIES[0], "latitude": 41.85, "longitude": -87.65}
    as_of = datetime(2030, 1, 1, tzinfo=timezone.utc)  # replayed years later
    chunks = archive.fetch_archive(client, chicago, date(2026, 11, 9), date(2026, 11, 23),
                                   as_of=as_of, variables=VARIABLES, model="ecmwf_ifs")
    assert len(chunks) == 1
    c = chunks[0]
    assert c.hours == 15 * 24
    assert c.response.payload["hourly"]["time"][0] == "2026-11-09T00:00"
    assert c.response.payload["hourly"]["time"][-1] == "2026-11-23T23:00"
    # The saved series starts on 10-26, so 11-09 00:00 is hour 14 * 24.
    assert c.response.payload["hourly"]["rain"][0] == 14 * 24
    assert c.fetched_at == FETCHED_AT  # original time, not the replay time
    assert "start_date=2026-11-09" in c.response.url


def test_archive_subset_of_variables(sample_dir):
    client = SampleClient(sample_dir)
    resp = client.get_json(archive.ARCHIVE_URL, params={
        "latitude": 41.85, "longitude": -87.65, "start_date": "2026-11-01",
        "end_date": "2026-11-01", "hourly": "rain"})
    assert set(resp.payload["hourly"]) == {"time", "rain"}
    assert set(resp.payload["hourly_units"]) == {"time", "rain"}


def test_archive_outside_sample_window(sample_dir):
    client = SampleClient(sample_dir)
    with pytest.raises(SampleError, match="outside the sample"):
        client.get_json(archive.ARCHIVE_URL, params={
            "latitude": 41.85, "longitude": -87.65, "start_date": "2026-10-20",
            "end_date": "2026-11-01", "hourly": "rain"})


def test_forecast_replays(sample_dir):
    client = SampleClient(sample_dir)
    springfield = {**CITIES[1], "latitude": 39.80172, "longitude": -89.64371}
    fc = forecast.fetch_forecast(client, springfield, days=7, variables=VARIABLES)
    assert fc.hours == 168
    assert fc.request_key == "forecast:Springfield,Illinois,US:2026-11-23:2026-11-29"


def test_unknown_city_and_coordinates(sample_dir):
    client = SampleClient(sample_dir)
    with pytest.raises(SampleError, match="Peoria"):
        client.get_json(geocoding.GEOCODING_URL, params={"name": "Peoria"})
    with pytest.raises(SampleError, match="forecast"):
        client.get_json(forecast.FORECAST_URL, params={"latitude": 0, "longitude": 0})


def test_missing_manifest(tmp_path):
    with pytest.raises(SampleError, match="manifest"):
        SampleClient(tmp_path)


def test_make_client(sample_dir):
    assert isinstance(make_client("sample", sample_dir, None), SampleClient)
    assert isinstance(make_client("api", sample_dir, {"min_interval_s": 1}), HttpClient)
    with pytest.raises(ValueError):
        make_client("offline", sample_dir, None)
