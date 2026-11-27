from datetime import date, datetime, timedelta

import pytest

from weather_pipeline.ingestion.archive import ArchiveResponseError
from weather_pipeline.ingestion.forecast import (
    FORECAST_URL,
    build_params,
    fetch_forecast,
    forecast_dates,
    request_key,
)
from weather_pipeline.ingestion.http import ApiResponse

CHICAGO = {
    "location_id": 1, "name": "Chicago", "admin1": "Illinois", "country_code": "US",
    "latitude": 41.85, "longitude": -87.65,
}
VARIABLES = ("temperature_2m", "rain")


def make_payload(start: date, days: int, variables=VARIABLES):
    n = days * 24
    t0 = datetime(start.year, start.month, start.day)
    times = [(t0 + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
    return {
        "latitude": 41.85271, "longitude": -87.65361, "timezone": "GMT",
        "hourly": {"time": times, **{v: [1.0] * n for v in variables}},
    }


def test_build_params():
    assert build_params(CHICAGO, 7, VARIABLES) == {
        "latitude": 41.85, "longitude": -87.65,
        "hourly": "temperature_2m,rain", "forecast_days": 7, "timezone": "GMT",
    }


def test_request_key():
    assert request_key(CHICAGO, date(2026, 11, 23), date(2026, 11, 29)) == \
        "forecast:Chicago,Illinois,US:2026-11-23:2026-11-29"


def test_forecast_dates_come_from_the_response():
    assert forecast_dates(make_payload(date(2026, 12, 29), 7), 7) == (date(2026, 12, 29), date(2027, 1, 4))


def test_forecast_dates_without_times():
    with pytest.raises(ArchiveResponseError):
        forecast_dates({"hourly": {"time": []}}, 7)


class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def get_json(self, url, params=None):
        self.calls.append((url, params))
        return ApiResponse(url=url, payload=self.payload)


def test_fetch_forecast():
    client = FakeClient(make_payload(date(2026, 11, 23), 7))
    result = fetch_forecast(client, CHICAGO, days=7, variables=VARIABLES)
    assert client.calls[0][0] == FORECAST_URL
    assert result.request_key == "forecast:Chicago,Illinois,US:2026-11-23:2026-11-29"
    assert result.hours == 168
    assert result.fetched_at.tzinfo is not None


def test_fetch_forecast_short_response_fails():
    client = FakeClient(make_payload(date(2026, 11, 23), 6))
    with pytest.raises(ArchiveResponseError, match="Expected 168"):
        fetch_forecast(client, CHICAGO, days=7, variables=VARIABLES)


def test_fetch_forecast_rejects_zero_days():
    with pytest.raises(ValueError):
        fetch_forecast(FakeClient({}), CHICAGO, days=0, variables=VARIABLES)
