"""The ingestion steps against the committed sample and an in-memory store."""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from weather_pipeline.ingestion import steps
from weather_pipeline.ingestion.sample import SampleClient

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "data" / "sample"
CONFIG = yaml.safe_load((ROOT / "config" / "pipeline.yaml").read_text(encoding="utf-8"))
CITIES = yaml.safe_load((ROOT / "config" / "locations.yaml").read_text(encoding="utf-8"))["locations"]
AS_OF = datetime(2026, 11, 23, 23, 24, 19, tzinfo=timezone.utc)  # the sample's as_of


class MemoryStore:
    def __init__(self):
        self.locations = {}  # key -> row
        self.responses = []
        self.next_id = 1

    def load_locations(self):
        return {k: dict(v) for k, v in self.locations.items()}

    def insert_location(self, geo):
        key = f"{geo.name},{geo.admin1},{geo.country_code}"
        if key not in self.locations:
            self.locations[key] = {
                "location_id": self.next_id, "name": geo.name, "admin1": geo.admin1,
                "country_code": geo.country_code, "latitude": geo.latitude,
                "longitude": geo.longitude, "timezone": geo.timezone,
                "grid_latitude": None, "grid_longitude": None,
            }
            self.next_id += 1
        return self.locations[key]["location_id"]

    def set_grid_cell(self, location_id, latitude, longitude):
        for row in self.locations.values():
            if row["location_id"] == location_id and row["grid_latitude"] is None:
                row["grid_latitude"], row["grid_longitude"] = latitude, longitude

    def save_response(self, **row):
        self.responses.append(row)
        return len(self.responses)


@pytest.fixture
def client():
    return SampleClient(SAMPLE_DIR)


@pytest.fixture
def store():
    return MemoryStore()


def test_sync_locations_geocodes_once(client, store):
    locations, counts = steps.sync_locations(client, store, CITIES, run_id="r1")
    assert [l["name"] for l in locations] == [c["name"] for c in CITIES]
    assert [l["location_id"] for l in locations] == list(range(1, 11))
    springfield = next(l for l in locations if l["name"] == "Springfield")
    assert 39.7 < springfield["latitude"] < 39.9  # Illinois, not Missouri
    assert springfield["timezone"] == "America/Chicago"
    assert counts == steps.Counts(rows_in=10, rows_out=10, api_calls=0)
    geo = [r for r in store.responses if r["source"] == "geocoding"]
    assert len(geo) == 10 and all(r["location_id"] is None for r in geo)

    # A second run finds every city stored and geocodes nothing.
    again, counts2 = steps.sync_locations(client, store, CITIES, run_id="r2")
    assert again == locations
    assert counts2.rows_out == 0
    assert len(store.responses) == 10


def test_sync_locations_adds_only_new_city(client, store):
    steps.sync_locations(client, store, CITIES[:3], run_id="r1")
    locations, counts = steps.sync_locations(client, store, CITIES[:4], run_id="r2")
    assert counts.rows_out == 1
    assert locations[3]["name"] == CITIES[3]["name"]


def test_locations_are_json_safe(client, store):
    import json

    locations, _ = steps.sync_locations(client, store, CITIES, run_id="r1")
    assert json.loads(json.dumps(locations)) == locations
    assert set(locations[0]) == set(steps.LOCATION_FIELDS)


def test_extract_archive_stores_responses_and_grid(client, store):
    locations, _ = steps.sync_locations(client, store, CITIES, run_id="r1")
    chicago = locations[0]
    counts = steps.extract_archive(
        client, store, chicago, date(2026, 11, 9), date(2026, 11, 23),
        as_of=AS_OF, variables=CONFIG["variables"], model=CONFIG["archive"]["model"],
        run_id="r1",
    )
    assert counts == steps.Counts(rows_in=15 * 24, rows_out=1, api_calls=0)
    row = store.responses[-1]
    assert row["source"] == "archive"
    assert row["request_key"] == "archive:Chicago,Illinois,US:2026-11-09:2026-11-23"
    assert row["location_id"] == chicago["location_id"]
    # Each response keeps its own original fetch time from the manifest.
    saved = next(e for e in client.manifest["responses"]
                 if e["source"] == "archive" and e["location"] == "Chicago,Illinois,US")
    assert row["fetched_at"] == datetime.fromisoformat(saved["fetched_at"].replace("Z", "+00:00"))
    assert row["fetched_at"] <= AS_OF
    assert row["run_id"] == "r1"
    assert len(row["payload"]["hourly"]["time"]) == 15 * 24
    stored = store.locations["Chicago,Illinois,US"]
    assert stored["grid_latitude"] == pytest.approx(41.862915)


def test_extract_forecast_stores_every_city(client, store):
    locations, _ = steps.sync_locations(client, store, CITIES, run_id="r1")
    counts = steps.extract_forecast(
        client, store, locations, days=7, variables=CONFIG["variables"], run_id="r1",
    )
    assert counts == steps.Counts(rows_in=10 * 168, rows_out=10, api_calls=0)
    fc = [r for r in store.responses if r["source"] == "forecast"]
    assert [r["location_id"] for r in fc] == list(range(1, 11))


def test_extract_forecast_stores_nothing_if_a_city_fails(client, store):
    locations, _ = steps.sync_locations(client, store, CITIES, run_id="r1")
    broken = locations + [{**locations[0], "location_id": 99, "latitude": 0.0, "longitude": 0.0}]
    before = len(store.responses)
    with pytest.raises(Exception):
        steps.extract_forecast(client, store, broken, days=7,
                               variables=CONFIG["variables"], run_id="r1")
    assert len(store.responses) == before
