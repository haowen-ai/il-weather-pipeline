"""Read and write the two tables ingestion owns the data for.

Column names follow section 6 of the Technical Design, which is the contract
with the schema files in `sql/ddl/`:

- `core.locations`: one row per city, unique on (name, admin1, country_code).
- `raw.api_responses`: one row per API response, append-only.

`PgStore` works on any DB-API connection with `%s` parameters (psycopg2). It
never commits: the caller decides where the transaction ends.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Protocol

from weather_pipeline.ingestion.geocoding import GeocodedLocation, location_key

LOCATION_COLUMNS = (
    "location_id", "name", "admin1", "country_code", "latitude", "longitude",
    "grid_latitude", "grid_longitude", "elevation_m", "timezone", "geocoded_at",
)


class Store(Protocol):
    """What the ingestion steps need from the database."""

    def load_locations(self) -> dict[str, dict[str, Any]]: ...

    def insert_location(self, geo: GeocodedLocation) -> int: ...

    def set_grid_cell(self, location_id: int, latitude: float, longitude: float) -> None: ...

    def save_response(
        self,
        *,
        source: str,
        request_key: str,
        location_id: int | None,
        request_url: str,
        payload: dict[str, Any],
        fetched_at: datetime,
        run_id: str,
    ) -> int: ...


class PgStore:
    def __init__(self, conn):
        self.conn = conn

    def load_locations(self) -> dict[str, dict[str, Any]]:
        """Every stored city, keyed by `Name,Admin1,CC`."""
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT {', '.join(LOCATION_COLUMNS)} FROM core.locations")
            rows = [dict(zip(LOCATION_COLUMNS, row)) for row in cur.fetchall()]
        return {location_key(row): row for row in rows}

    def insert_location(self, geo: GeocodedLocation) -> int:
        """Store a geocoded city and return its id. If the city is already
        there, the stored row is kept unchanged, so coordinates never drift."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO core.locations
                    (name, admin1, country_code, latitude, longitude,
                     elevation_m, timezone, geocoded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (name, admin1, country_code) DO NOTHING
                RETURNING location_id
                """,
                (geo.name, geo.admin1, geo.country_code, geo.latitude, geo.longitude,
                 geo.elevation_m, geo.timezone, geo.geocoded_at),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "SELECT location_id FROM core.locations "
                    "WHERE name = %s AND admin1 = %s AND country_code = %s",
                    (geo.name, geo.admin1, geo.country_code),
                )
                row = cur.fetchone()
        return int(row[0])

    def set_grid_cell(self, location_id: int, latitude: float, longitude: float) -> None:
        """Record the archive model's grid cell the first time it is seen."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE core.locations
                SET grid_latitude = %s, grid_longitude = %s
                WHERE location_id = %s AND grid_latitude IS NULL
                """,
                (latitude, longitude, location_id),
            )

    def save_response(
        self,
        *,
        source: str,
        request_key: str,
        location_id: int | None,
        request_url: str,
        payload: dict[str, Any],
        fetched_at: datetime,
        run_id: str,
    ) -> int:
        """Append one response, unchanged, and return its `response_id`."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO raw.api_responses
                    (source, request_key, location_id, request_url, payload,
                     fetched_at, run_id)
                VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)
                RETURNING response_id
                """,
                (source, request_key, location_id, request_url, json.dumps(payload),
                 fetched_at, run_id),
            )
            return int(cur.fetchone()[0])
