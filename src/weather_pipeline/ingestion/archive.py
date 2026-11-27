"""Fetch one city's hourly history from the Open-Meteo archive.

A date range is split into calendar-year chunks, one request each, so the
backfill is about 60 requests (ten cities, six years) and a daily run is one or
two. Each response is returned unchanged; storing it in `raw.api_responses` is
the caller's job. Discarding hours later than the fetch time, and marking
recent hours provisional, happen in the transform, so the raw table keeps
exactly what the API said.

The archive accepts `end_date` up to today (UTC) and rejects anything later,
so a range is cut off at the `as_of` date before it is requested.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Sequence

from weather_pipeline.ingestion.geocoding import location_key
from weather_pipeline.ingestion.http import ApiResponse, HttpClient

log = logging.getLogger(__name__)

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


class ArchiveResponseError(RuntimeError):
    """The archive answered 200 but not with the hourly data we asked for."""


@dataclass(frozen=True)
class ArchiveChunk:
    """One archive response, ready to be stored as a row of `raw.api_responses`."""

    request_key: str  # e.g. archive:Chicago,Illinois,US:2023-01-01:2023-12-31
    start_date: date
    end_date: date
    response: ApiResponse
    fetched_at: datetime
    hours: int  # number of hourly timestamps in the response


def year_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """Split [start, end] into calendar-year pieces, both ends inclusive.

    >>> year_chunks(date(2021, 6, 1), date(2022, 2, 1))
    [(datetime.date(2021, 6, 1), datetime.date(2021, 12, 31)), (datetime.date(2022, 1, 1), datetime.date(2022, 2, 1))]
    """
    if start > end:
        return []
    chunks = []
    for year in range(start.year, end.year + 1):
        chunk_start = max(start, date(year, 1, 1))
        chunk_end = min(end, date(year, 12, 31))
        chunks.append((chunk_start, chunk_end))
    return chunks


def clamp_end(end: date, as_of: datetime) -> date:
    """The archive rejects an `end_date` after today; `as_of` is "today"."""
    return min(end, as_of.astimezone(timezone.utc).date())


def request_key(location: dict[str, Any], start: date, end: date) -> str:
    return f"archive:{location_key(location)}:{start.isoformat()}:{end.isoformat()}"


def build_params(
    location: dict[str, Any],
    start: date,
    end: date,
    variables: Sequence[str],
    model: str,
) -> dict[str, Any]:
    """Query parameters from section 5 of the Technical Design. `location`
    must carry the geocoded `latitude` and `longitude`."""
    return {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(variables),
        "models": model,
        "timezone": "GMT",
    }


def validate_payload(payload: dict[str, Any], variables: Sequence[str], start: date, end: date) -> int:
    """Check the response has every variable for every hour; return the hour count.

    Values are not checked here: a null or odd value is still stored and is
    reported later by the quality checks. This only catches a response we
    cannot load at all.
    """
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise ArchiveResponseError("Response has no hourly.time array")
    times = hourly["time"]

    missing = [v for v in variables if v not in hourly]
    if missing:
        raise ArchiveResponseError(f"Response lacks variables: {', '.join(missing)}")
    uneven = [v for v in variables if len(hourly[v]) != len(times)]
    if uneven:
        raise ArchiveResponseError(
            f"Arrays not the same length as hourly.time ({len(times)}): {', '.join(uneven)}"
        )

    expected = ((end - start).days + 1) * 24
    if len(times) != expected:
        raise ArchiveResponseError(
            f"Expected {expected} hours for {start} to {end}, got {len(times)}"
        )
    return len(times)


def fetch_archive(
    client: HttpClient,
    location: dict[str, Any],
    start: date,
    end: date,
    *,
    as_of: datetime,
    variables: Sequence[str],
    model: str,
) -> list[ArchiveChunk]:
    """Fetch [start, end] for one city, one request per calendar year."""
    end = clamp_end(end, as_of)
    chunks: list[ArchiveChunk] = []
    for chunk_start, chunk_end in year_chunks(start, end):
        params = build_params(location, chunk_start, chunk_end, variables, model)
        response = client.get_json(ARCHIVE_URL, params=params)
        hours = validate_payload(response.payload, variables, chunk_start, chunk_end)
        key = request_key(location, chunk_start, chunk_end)
        log.info("Fetched %s: %d hours", key, hours)
        chunks.append(
            ArchiveChunk(
                request_key=key,
                start_date=chunk_start,
                end_date=chunk_end,
                response=response,
                fetched_at=response.fetched_at,
                hours=hours,
            )
        )
    return chunks
