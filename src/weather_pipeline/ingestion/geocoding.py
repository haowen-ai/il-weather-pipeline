"""Turn configured city names into coordinates and a timezone.

City names are ambiguous: a search for "Springfield" returns Springfield,
Missouri first. We take the first result whose `admin1` (state) and
`country_code` match the config entry, and fail if none does.

Storing the result in `core.locations` (and skipping cities already stored, so
coordinates never drift) is added once the schema is merged.

Try it from the repository root:

    python -m weather_pipeline.ingestion.geocoding
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from weather_pipeline.ingestion.http import ApiResponse, HttpClient

log = logging.getLogger(__name__)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
# Springfield, Illinois is not the first result for "Springfield", so ask for
# enough results to include it.
RESULT_COUNT = 10


class GeocodingError(RuntimeError):
    """No geocoding result matches the configured state and country."""


@dataclass(frozen=True)
class GeocodedLocation:
    """One row of `core.locations`, minus the database-assigned id and the
    model grid cell, which comes from the first archive response."""

    name: str
    admin1: str
    country_code: str
    latitude: float
    longitude: float
    elevation_m: float | None
    timezone: str
    geocoded_at: datetime


def location_key(location: dict[str, Any]) -> str:
    """e.g. `Chicago,Illinois,US`. `location` is a city dict as returned by
    `tasks.sync_locations`: at least `name`, `admin1` and `country_code`."""
    return f"{location['name']},{location['admin1']},{location['country_code']}"


def build_params(name: str, count: int = RESULT_COUNT) -> dict[str, Any]:
    return {"name": name, "count": count, "language": "en", "format": "json"}


def pick_match(payload: dict[str, Any], location: dict[str, Any]) -> dict[str, Any]:
    """Return the first result in the same state and country as `location`.

    Matching ignores case and surrounding spaces. The name itself is not
    compared: the API already searched by name, and its spelling of a result
    may differ slightly from ours.
    """
    results = payload.get("results") or []
    want_admin1 = str(location["admin1"]).strip().casefold()
    want_country = str(location["country_code"]).strip().casefold()

    for result in results:
        admin1 = str(result.get("admin1") or "").strip().casefold()
        country = str(result.get("country_code") or "").strip().casefold()
        if admin1 == want_admin1 and country == want_country:
            return result

    seen = [f"{r.get('name')}, {r.get('admin1')}, {r.get('country_code')}" for r in results]
    raise GeocodingError(
        f"No geocoding result for {location_key(location)}. "
        f"Got {len(results)} result(s): {seen or 'none'}"
    )


def parse_result(
    result: dict[str, Any], location: dict[str, Any], geocoded_at: datetime
) -> GeocodedLocation:
    missing = [k for k in ("latitude", "longitude", "timezone") if result.get(k) is None]
    if missing:
        raise GeocodingError(
            f"Geocoding result for {location_key(location)} lacks {', '.join(missing)}"
        )
    elevation = result.get("elevation")
    return GeocodedLocation(
        name=location["name"],
        admin1=location["admin1"],
        country_code=location["country_code"],
        latitude=float(result["latitude"]),
        longitude=float(result["longitude"]),
        elevation_m=float(elevation) if elevation is not None else None,
        timezone=str(result["timezone"]),
        geocoded_at=geocoded_at,
    )


def geocode(
    client: HttpClient, location: dict[str, Any]
) -> tuple[GeocodedLocation, ApiResponse]:
    """Geocode one city. Also returns the raw response, to be stored in
    `raw.api_responses` with source `geocoding`."""
    response = client.get_json(GEOCODING_URL, params=build_params(location["name"]))
    result = pick_match(response.payload, location)
    return parse_result(result, location, response.fetched_at), response


def _main() -> None:
    import yaml

    from weather_pipeline.config import get_settings, load_pipeline_config
    from weather_pipeline.ingestion.http import HttpConfig

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    client = HttpClient(HttpConfig.from_dict(load_pipeline_config(settings).get("http")))
    path = settings.config_dir / "locations.yaml"
    locations = yaml.safe_load(path.read_text(encoding="utf-8"))["locations"]
    for location in locations:
        g, _ = geocode(client, location)
        print(f"{g.name:<12} {g.latitude:>9.4f} {g.longitude:>10.4f} "
              f"{g.elevation_m!s:>7} m  {g.timezone}")
    print(f"HTTP calls: {client.call_count}")


if __name__ == "__main__":
    _main()
