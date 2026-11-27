"""The three ingestion steps, as `tasks.py` calls them.

Each step takes a client (`HttpClient` or `SampleClient`) and a store, so it
runs the same way against the live API, the saved sample, or a test double.
Each returns the counts `tasks.StepResult` reports:

- `rows_in`: hours received from the API (cities, for `sync_locations`)
- `rows_out`: rows written (responses to `raw.api_responses`, cities to
  `core.locations`)
- `api_calls`: HTTP attempts, including retries; always 0 in sample mode
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Sequence

from weather_pipeline.ingestion import archive, forecast, geocoding
from weather_pipeline.ingestion.geocoding import location_key
from weather_pipeline.ingestion.store import Store

log = logging.getLogger(__name__)

# Fields of a location dict passed between Airflow tasks. JSON-safe.
LOCATION_FIELDS = ("location_id", "name", "admin1", "country_code", "latitude", "longitude", "timezone")


@dataclass(frozen=True)
class Counts:
    rows_in: int = 0
    rows_out: int = 0
    api_calls: int = 0


def _public(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: row.get(k) for k in LOCATION_FIELDS}
    out["latitude"] = float(out["latitude"])
    out["longitude"] = float(out["longitude"])
    return out


def sync_locations(
    client, store: Store, configured: Sequence[dict[str, Any]], run_id: str
) -> tuple[list[dict[str, Any]], Counts]:
    """Geocode configured cities that are not stored yet; return all of them,
    in config order, with `location_id`, coordinates, and timezone."""
    calls_before = client.call_count
    stored = store.load_locations()
    result: list[dict[str, Any]] = []
    added = 0

    for loc in configured:
        key = location_key(loc)
        if key not in stored:
            geo, response = geocoding.geocode(client, loc)
            location_id = store.insert_location(geo)
            store.save_response(
                source="geocoding",
                request_key=f"geocoding:{key}",
                location_id=None,  # section 6: null for geocoding
                request_url=response.url,
                payload=response.payload,
                fetched_at=response.fetched_at,
                run_id=run_id,
            )
            stored[key] = {
                "location_id": location_id, "name": geo.name, "admin1": geo.admin1,
                "country_code": geo.country_code, "latitude": geo.latitude,
                "longitude": geo.longitude, "timezone": geo.timezone,
            }
            added += 1
            log.info("Geocoded %s: %.4f, %.4f", key, geo.latitude, geo.longitude)
        result.append(_public(stored[key]))

    counts = Counts(rows_in=len(configured), rows_out=added,
                    api_calls=client.call_count - calls_before)
    return result, counts


def extract_archive(
    client,
    store: Store,
    location: dict[str, Any],
    start: date,
    end: date,
    *,
    as_of: datetime,
    variables: Sequence[str],
    model: str,
    run_id: str,
) -> Counts:
    """Fetch one city's history for [start, end] and store each response."""
    calls_before = client.call_count
    chunks = archive.fetch_archive(
        client, location, start, end, as_of=as_of, variables=variables, model=model,
    )
    for chunk in chunks:
        store.save_response(
            source="archive",
            request_key=chunk.request_key,
            location_id=location["location_id"],
            request_url=chunk.response.url,
            payload=chunk.response.payload,
            fetched_at=chunk.fetched_at,
            run_id=run_id,
        )
    if chunks:
        payload = chunks[0].response.payload
        if payload.get("latitude") is not None and payload.get("longitude") is not None:
            store.set_grid_cell(location["location_id"], float(payload["latitude"]),
                                float(payload["longitude"]))
    return Counts(
        rows_in=sum(c.hours for c in chunks),
        rows_out=len(chunks),
        api_calls=client.call_count - calls_before,
    )


def extract_forecast(
    client,
    store: Store,
    locations: Sequence[dict[str, Any]],
    *,
    days: int,
    variables: Sequence[str],
    run_id: str,
) -> Counts:
    """Fetch every city's forecast and store each response.

    All cities are fetched before any is stored, so a failure part-way leaves
    nothing behind for this run: the transform replaces the forecast table only
    once all ten are present.
    """
    calls_before = client.call_count
    fetched = [
        (loc, forecast.fetch_forecast(client, loc, days=days, variables=variables))
        for loc in locations
    ]
    for loc, fc in fetched:
        store.save_response(
            source="forecast",
            request_key=fc.request_key,
            location_id=loc["location_id"],
            request_url=fc.response.url,
            payload=fc.response.payload,
            fetched_at=fc.fetched_at,
            run_id=run_id,
        )
    return Counts(
        rows_in=sum(fc.hours for _, fc in fetched),
        rows_out=len(fetched),
        api_calls=client.call_count - calls_before,
    )
