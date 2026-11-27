from datetime import date, datetime, timedelta, timezone

import pytest

from weather_pipeline.ingestion.archive import (
    ARCHIVE_URL,
    ArchiveResponseError,
    build_params,
    clamp_end,
    fetch_archive,
    request_key,
    validate_payload,
    year_chunks,
)
from weather_pipeline.ingestion.http import ApiResponse

CHICAGO = {
    "location_id": 1, "name": "Chicago", "admin1": "Illinois", "country_code": "US",
    "latitude": 41.85, "longitude": -87.65,
}
VARIABLES = ("temperature_2m", "rain")


def make_payload(start: date, end: date, variables=VARIABLES):
    """An archive response with one value per hour, shaped like the real one."""
    n = ((end - start).days + 1) * 24
    t0 = datetime(start.year, start.month, start.day)
    times = [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
    hourly = {"time": times, **{v: [0.0] * n for v in variables}}
    return {
        "latitude": 41.862915, "longitude": -87.64877, "elevation": 179.0,
        "timezone": "GMT", "hourly_units": {"time": "iso8601"}, "hourly": hourly,
    }


# --- date chunking -----------------------------------------------------------

def test_year_chunks_within_one_year():
    assert year_chunks(date(2024, 3, 1), date(2024, 3, 14)) == [(date(2024, 3, 1), date(2024, 3, 14))]


def test_year_chunks_full_backfill():
    chunks = year_chunks(date(2021, 1, 1), date(2026, 11, 23))
    assert len(chunks) == 6
    assert chunks[0] == (date(2021, 1, 1), date(2021, 12, 31))
    assert chunks[-1] == (date(2026, 1, 1), date(2026, 11, 23))
    # No gaps or overlaps between consecutive chunks.
    for (_, end), (next_start, _) in zip(chunks, chunks[1:]):
        assert next_start == end + timedelta(days=1)


def test_year_chunks_across_new_year():
    # A daily run's 14-day window in early January spans two years.
    assert year_chunks(date(2025, 12, 25), date(2026, 1, 7)) == [
        (date(2025, 12, 25), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 1, 7)),
    ]


def test_year_chunks_single_day_and_empty():
    assert year_chunks(date(2024, 2, 29), date(2024, 2, 29)) == [(date(2024, 2, 29), date(2024, 2, 29))]
    assert year_chunks(date(2024, 3, 2), date(2024, 3, 1)) == []


def test_clamp_end_to_as_of_date():
    as_of = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
    assert clamp_end(date(2026, 11, 30), as_of) == date(2026, 11, 23)
    assert clamp_end(date(2026, 11, 20), as_of) == date(2026, 11, 20)


def test_clamp_end_uses_utc_date():
    # 20:00 in Chicago on the 23rd is already the 24th in UTC.
    chicago_evening = datetime(2026, 11, 23, 20, 0, tzinfo=timezone(timedelta(hours=-6)))
    assert clamp_end(date(2026, 12, 31), chicago_evening) == date(2026, 11, 24)


# --- URL building --------------------------------------------------------------

def test_build_params():
    params = build_params(CHICAGO, date(2023, 1, 1), date(2023, 12, 31), VARIABLES, "ecmwf_ifs")
    assert params == {
        "latitude": 41.85, "longitude": -87.65,
        "start_date": "2023-01-01", "end_date": "2023-12-31",
        "hourly": "temperature_2m,rain", "models": "ecmwf_ifs", "timezone": "GMT",
    }


def test_request_key_matches_design_example():
    assert request_key(CHICAGO, date(2023, 1, 1), date(2023, 12, 31)) == \
        "archive:Chicago,Illinois,US:2023-01-01:2023-12-31"


# --- response parsing ----------------------------------------------------------

def test_validate_payload_counts_hours():
    start, end = date(2024, 3, 9), date(2024, 3, 11)
    assert validate_payload(make_payload(start, end), VARIABLES, start, end) == 72


def test_validate_payload_missing_variable():
    start = end = date(2024, 3, 9)
    payload = make_payload(start, end, variables=("temperature_2m",))
    with pytest.raises(ArchiveResponseError, match="rain"):
        validate_payload(payload, VARIABLES, start, end)


def test_validate_payload_uneven_arrays():
    start = end = date(2024, 3, 9)
    payload = make_payload(start, end)
    payload["hourly"]["rain"].pop()
    with pytest.raises(ArchiveResponseError, match="rain"):
        validate_payload(payload, VARIABLES, start, end)


def test_validate_payload_wrong_hour_count():
    start, end = date(2024, 3, 9), date(2024, 3, 10)
    payload = make_payload(start, start)  # only one day of hours
    with pytest.raises(ArchiveResponseError, match="Expected 48"):
        validate_payload(payload, VARIABLES, start, end)


def test_validate_payload_without_hourly():
    with pytest.raises(ArchiveResponseError, match="hourly"):
        validate_payload({"error": False}, VARIABLES, date(2024, 1, 1), date(2024, 1, 1))


def test_null_values_are_accepted():
    # Nulls are left for the quality checks, not rejected here.
    start = end = date(2024, 3, 9)
    payload = make_payload(start, end)
    payload["hourly"]["rain"][5] = None
    assert validate_payload(payload, VARIABLES, start, end) == 24


# --- fetch_archive -------------------------------------------------------------

class FakeClient:
    def __init__(self):
        self.calls = []

    def get_json(self, url, params=None):
        self.calls.append((url, params))
        start = date.fromisoformat(params["start_date"])
        end = date.fromisoformat(params["end_date"])
        return ApiResponse(url=f"{url}?start_date={start}", payload=make_payload(start, end))


def test_fetch_archive_one_request_per_year_and_clamped():
    client = FakeClient()
    as_of = datetime(2022, 1, 5, 12, 0, tzinfo=timezone.utc)
    chunks = fetch_archive(
        client, CHICAGO, date(2021, 12, 30), date(2022, 1, 10),
        as_of=as_of, variables=VARIABLES, model="ecmwf_ifs",
    )
    assert [c[0] for c in client.calls] == [ARCHIVE_URL, ARCHIVE_URL]
    assert [c.request_key for c in chunks] == [
        "archive:Chicago,Illinois,US:2021-12-30:2021-12-31",
        "archive:Chicago,Illinois,US:2022-01-01:2022-01-05",  # cut at as_of
    ]
    assert [c.hours for c in chunks] == [48, 120]
    assert all(c.fetched_at.tzinfo is not None for c in chunks)


def test_fetch_archive_window_entirely_after_as_of():
    client = FakeClient()
    as_of = datetime(2022, 1, 5, tzinfo=timezone.utc)
    chunks = fetch_archive(
        client, CHICAGO, date(2022, 1, 6), date(2022, 1, 10),
        as_of=as_of, variables=VARIABLES, model="ecmwf_ifs",
    )
    assert chunks == [] and client.calls == []
