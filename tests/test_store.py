"""PgStore's SQL, checked against a recording connection.

These confirm the statements use the column names in section 6 of the
Technical Design and pass parameters in the right order. Running them against
a real PostgreSQL happens once the tables exist in sql/ddl/.
"""

import json
import re
from datetime import datetime, timezone

from weather_pipeline.ingestion.geocoding import GeocodedLocation
from weather_pipeline.ingestion.store import PgStore

AT = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
GEO = GeocodedLocation(
    name="Springfield", admin1="Illinois", country_code="US",
    latitude=39.80172, longitude=-89.64371, elevation_m=182.0,
    timezone="America/Chicago", geocoded_at=AT,
)


class RecordingCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.executed.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self.conn.results.pop(0)

    def fetchall(self):
        return self.conn.results.pop(0)


class RecordingConn:
    def __init__(self, results=()):
        self.executed = []
        self.results = list(results)
        self.commits = 0

    def cursor(self):
        return RecordingCursor(self)

    def commit(self):
        self.commits += 1


def columns(sql):
    return [c.strip() for c in re.search(r"\(([^)]*)\) VALUES", sql).group(1).split(",")]


def test_save_response_columns_and_params():
    conn = RecordingConn(results=[(42,)])
    rid = PgStore(conn).save_response(
        source="archive", request_key="archive:Chicago,Illinois,US:2023-01-01:2023-12-31",
        location_id=1, request_url="https://x?y", payload={"hourly": {"time": []}},
        fetched_at=AT, run_id="run-1",
    )
    assert rid == 42
    sql, params = conn.executed[0]
    assert sql.startswith("INSERT INTO raw.api_responses")
    assert columns(sql) == ["source", "request_key", "location_id", "request_url",
                            "payload", "fetched_at", "run_id"]
    assert "%s::jsonb" in sql
    assert params[0] == "archive" and params[2] == 1
    assert json.loads(params[4]) == {"hourly": {"time": []}}
    assert params[5] == AT and params[6] == "run-1"
    assert conn.commits == 0  # the caller commits


def test_insert_location_new_city():
    conn = RecordingConn(results=[(7,)])
    assert PgStore(conn).insert_location(GEO) == 7
    sql, params = conn.executed[0]
    assert sql.startswith("INSERT INTO core.locations")
    assert columns(sql) == ["name", "admin1", "country_code", "latitude", "longitude",
                            "elevation_m", "timezone", "geocoded_at"]
    assert "ON CONFLICT (name, admin1, country_code) DO NOTHING" in sql
    assert params == ("Springfield", "Illinois", "US", 39.80172, -89.64371, 182.0,
                      "America/Chicago", AT)
    assert len(conn.executed) == 1


def test_insert_location_existing_city_returns_stored_id():
    conn = RecordingConn(results=[None, (3,)])
    assert PgStore(conn).insert_location(GEO) == 3
    sql, params = conn.executed[1]
    assert sql.startswith("SELECT location_id FROM core.locations")
    assert params == ("Springfield", "Illinois", "US")


def test_set_grid_cell_only_when_unset():
    conn = RecordingConn()
    PgStore(conn).set_grid_cell(3, 39.8, -89.6)
    sql, params = conn.executed[0]
    assert "SET grid_latitude = %s, grid_longitude = %s" in sql
    assert "grid_latitude IS NULL" in sql
    assert params == (39.8, -89.6, 3)


def test_load_locations_keys_by_city():
    row = (1, "Chicago", "Illinois", "US", 41.85, -87.65, None, None, 179.0,
           "America/Chicago", AT)
    conn = RecordingConn(results=[[row]])
    locations = PgStore(conn).load_locations()
    assert list(locations) == ["Chicago,Illinois,US"]
    assert locations["Chicago,Illinois,US"]["location_id"] == 1
    assert locations["Chicago,Illinois,US"]["grid_latitude"] is None
