"""Fetch the hourly forecast for one city.

One request per city. With `timezone=GMT`, `forecast_days=N` returns N whole
UTC days starting at 00:00 today, so the response also contains the hours of
today that have already passed. Like the archive, each response is returned
unchanged for `raw.api_responses`; the transform decides which hours to keep.

No `models` parameter is sent (section 5 of the Technical Design), so the API
uses its default "best match", which has a finer grid than the archive's
ECMWF IFS. The grid cell it reports therefore differs from the archive's.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Sequence

from weather_pipeline.ingestion.archive import ArchiveResponseError, validate_payload
from weather_pipeline.ingestion.geocoding import location_key
from weather_pipeline.ingestion.http import ApiResponse, HttpClient

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


@dataclass(frozen=True)
class ForecastResponse:
    """One forecast response, ready to be stored as a row of `raw.api_responses`."""

    request_key: str  # e.g. forecast:Chicago,Illinois,US:2026-11-23:2026-11-29
    start_date: date
    end_date: date
    response: ApiResponse
    fetched_at: datetime
    hours: int


def forecast_dates(payload: dict[str, Any], days: int) -> tuple[date, date]:
    """The UTC dates a forecast response covers, inclusive.

    Read from the response's first timestamp rather than from our own clock,
    which can already be past midnight when a request sent just before it
    returns.
    """
    try:
        start = date.fromisoformat(str(payload["hourly"]["time"][0])[:10])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ArchiveResponseError("Forecast response has no usable hourly.time") from exc
    return start, start + timedelta(days=days - 1)


def request_key(location: dict[str, Any], start: date, end: date) -> str:
    return f"forecast:{location_key(location)}:{start.isoformat()}:{end.isoformat()}"


def build_params(location: dict[str, Any], days: int, variables: Sequence[str]) -> dict[str, Any]:
    return {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "hourly": ",".join(variables),
        "forecast_days": days,
        "timezone": "GMT",
    }


def fetch_forecast(
    client: HttpClient,
    location: dict[str, Any],
    *,
    days: int,
    variables: Sequence[str],
) -> ForecastResponse:
    if days < 1:
        raise ValueError(f"forecast days must be at least 1, got {days}")
    response = client.get_json(FORECAST_URL, params=build_params(location, days, variables))
    fetched_at = response.fetched_at
    start, end = forecast_dates(response.payload, days)
    hours = validate_payload(response.payload, variables, start, end)
    key = request_key(location, start, end)
    log.info("Fetched %s: %d hours", key, hours)
    return ForecastResponse(
        request_key=key,
        start_date=start,
        end_date=end,
        response=response,
        fetched_at=fetched_at,
        hours=hours,
    )
