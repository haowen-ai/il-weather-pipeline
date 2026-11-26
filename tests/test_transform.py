"""SQL tests for the transform (Technical Design, section 12, "SQL").

Each test writes hand-made archive and forecast responses straight into
``raw.api_responses`` in ``weather_test`` and runs the transform on them, so
no network and no ingestion code is involved.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import fetch_all
from weather_pipeline.transform import run_transform

UTC = timezone.utc
VARIABLES = (
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation", "rain", "snowfall", "wind_speed_10m", "wind_direction_10m",
)


@pytest.fixture
def sql_dir(settings):
    return settings.project_root / "sql"


def add_city(conn, name: str = "Chicago") -> int:
    rows = fetch_all(
        conn,
        """
        INSERT INTO core.locations
            (name, admin1, country_code, latitude, longitude, timezone, geocoded_at)
        VALUES (%s, 'Illinois', 'US', 41.85, -87.65, 'America/Chicago', now())
        RETURNING location_id
        """,
        (name,),
    )
    return rows[0][0]


def payload(start: datetime, hours: int, temp=10.0, overrides=None) -> dict:
    """An Open-Meteo-shaped hourly payload, times in GMT without offset."""
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(hours)]
    hourly = {"time": times}
    for var in VARIABLES:
        hourly[var] = [temp] * hours
    for (var, i), value in (overrides or {}).items():
        hourly[var][i] = value
    return {"latitude": 41.86, "longitude": -87.65, "hourly": hourly}


def add_response(conn, location_id, run_id, body, fetched_at, source="archive") -> int:
    rows = fetch_all(
        conn,
        """
        INSERT INTO raw.api_responses
            (source, request_key, location_id, request_url, payload, fetched_at, run_id)
        VALUES (%s, %s, %s, 'https://example.test', %s::jsonb, %s, %s)
        RETURNING response_id
        """,
        (source, f"{source}:test", location_id, json.dumps(body), fetched_at, run_id),
    )
    conn.commit()
    return rows[0][0]


def staging(conn, location_id):
    return fetch_all(
        conn,
        "SELECT observed_at, temperature_c, is_provisional, source_response_id "
        "FROM staging.weather_hourly WHERE location_id = %s ORDER BY observed_at",
        (location_id,),
    )


def daily(conn, location_id, day: date):
    rows = fetch_all(
        conn,
        "SELECT hours_expected, hours_present, provisional_hours, is_complete, "
        "temp_mean_c FROM mart.weather_daily WHERE location_id = %s AND local_date = %s",
        (location_id, day),
    )
    return rows[0] if rows else None


LONG_AGO = datetime(2025, 6, 1, tzinfo=UTC)  # far enough that nothing is provisional


def test_loads_hours_and_builds_local_days(weather_db, sql_dir):
    city = add_city(weather_db)
    # 2025-01-10 local (UTC-6) runs 06:00 UTC on the 10th to 06:00 UTC on the 11th.
    add_response(weather_db, city, "r1", payload(datetime(2025, 1, 10, 6, tzinfo=UTC), 24),
                 LONG_AGO)

    counts = run_transform(weather_db, "r1", sql_dir)

    assert (counts.hours_read, counts.hours_kept, counts.hours_written) == (24, 24, 24)
    assert counts.days_rebuilt == 1
    assert daily(weather_db, city, date(2025, 1, 10)) == (24, 24, 0, True, 10)


def test_running_twice_changes_nothing(weather_db, sql_dir):
    city = add_city(weather_db)
    add_response(weather_db, city, "r1", payload(datetime(2025, 1, 1, tzinfo=UTC), 72),
                 LONG_AGO)

    run_transform(weather_db, "r1", sql_dir)
    first = (staging(weather_db, city),
             fetch_all(weather_db, "SELECT * FROM mart.weather_daily ORDER BY 1, 2"))
    run_transform(weather_db, "r1", sql_dir)
    second = (staging(weather_db, city),
              fetch_all(weather_db, "SELECT * FROM mart.weather_daily ORDER BY 1, 2"))

    assert len(first[0]) == 72
    # updated_at moves; every other column must be identical.
    strip = lambda rows: [r[:-1] for r in rows]  # noqa: E731
    assert first[0] == second[0]
    assert strip(first[1]) == strip(second[1])


def test_newest_response_wins_within_one_run(weather_db, sql_dir):
    city = add_city(weather_db)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    add_response(weather_db, city, "r1", payload(start, 24, temp=1.0), LONG_AGO)
    newer = add_response(weather_db, city, "r1", payload(start, 24, temp=2.0),
                         LONG_AGO + timedelta(hours=1))

    counts = run_transform(weather_db, "r1", sql_dir)

    assert counts.hours_read == 48 and counts.hours_kept == 24
    rows = staging(weather_db, city)
    assert {r[1] for r in rows} == {2} and {r[3] for r in rows} == {newer}


def test_an_older_response_never_overwrites_a_newer_one(weather_db, sql_dir):
    city = add_city(weather_db)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    newer = add_response(weather_db, city, "new", payload(start, 24, temp=2.0),
                         LONG_AGO + timedelta(days=1))
    add_response(weather_db, city, "old", payload(start, 24, temp=1.0), LONG_AGO)

    run_transform(weather_db, "new", sql_dir)
    counts = run_transform(weather_db, "old", sql_dir)

    assert counts.hours_written == 0 and counts.days_rebuilt == 0
    rows = staging(weather_db, city)
    assert {r[1] for r in rows} == {2} and {r[3] for r in rows} == {newer}


def test_a_later_refetch_settles_provisional_hours(weather_db, sql_dir):
    city = add_city(weather_db)
    start = datetime(2025, 1, 10, 6, tzinfo=UTC)  # local 2025-01-10
    # Fetched right after the day ended: every hour is within 48 h, so provisional.
    add_response(weather_db, city, "r1", payload(start, 24), start + timedelta(hours=24))
    run_transform(weather_db, "r1", sql_dir)
    assert daily(weather_db, city, date(2025, 1, 10))[2:4] == (24, False)

    # Fetched again three days later: now final, and the day is complete.
    add_response(weather_db, city, "r2", payload(start, 24, temp=11.0),
                 start + timedelta(days=3))
    run_transform(weather_db, "r2", sql_dir)
    assert daily(weather_db, city, date(2025, 1, 10)) == (24, 24, 0, True, 11)


def test_future_and_all_null_hours_are_dropped(weather_db, sql_dir):
    city = add_city(weather_db)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    nulls = {(var, 0): None for var in VARIABLES}           # hour 0: every measure null
    nulls[("temperature_2m", 1)] = None                     # hour 1: one null, kept
    body = payload(start, 24, overrides=nulls)
    add_response(weather_db, city, "r1", body, start + timedelta(hours=11, minutes=30))

    counts = run_transform(weather_db, "r1", sql_dir)

    # Hours 12..23 lie after the fetch; hour 0 is all null. Hours 1..11 remain.
    assert counts.hours_read == 24 and counts.hours_kept == 11
    rows = staging(weather_db, city)
    assert rows[0][0] == start + timedelta(hours=1) and rows[0][1] is None
    assert rows[-1][0] == start + timedelta(hours=11)


@pytest.mark.parametrize(
    "local_day, utc_start, expected_hours",
    [
        # Clocks go forward: local midnight is 06:00 UTC, the next is 05:00 UTC.
        (date(2025, 3, 9), datetime(2025, 3, 9, 6, tzinfo=UTC), 23),
        # Clocks go back: local midnight is 05:00 UTC, the next is 06:00 UTC.
        (date(2025, 11, 2), datetime(2025, 11, 2, 5, tzinfo=UTC), 25),
    ],
)
def test_daylight_saving_days(weather_db, sql_dir, local_day, utc_start, expected_hours):
    city = add_city(weather_db)
    # Two extra hours each side so the neighbouring days are partial.
    add_response(weather_db, city, "r1",
                 payload(utc_start - timedelta(hours=2), expected_hours + 4),
                 datetime(2026, 1, 1, tzinfo=UTC))

    run_transform(weather_db, "r1", sql_dir)

    assert daily(weather_db, city, local_day)[:4] == (
        expected_hours, expected_hours, 0, True
    )
    assert daily(weather_db, city, local_day - timedelta(days=1))[3] is False
    assert daily(weather_db, city, local_day + timedelta(days=1))[3] is False


def test_daily_hours_reconcile_with_staging(weather_db, sql_dir):
    a, b = add_city(weather_db, "Chicago"), add_city(weather_db, "Peoria")
    for city in (a, b):
        add_response(weather_db, city, "r1",
                     payload(datetime(2025, 3, 1, tzinfo=UTC), 24 * 40), LONG_AGO)

    run_transform(weather_db, "r1", sql_dir)

    assert fetch_all(weather_db, "SELECT sum(hours_present) FROM mart.weather_daily") == \
        fetch_all(weather_db, "SELECT count(*) FROM staging.weather_hourly")


def test_forecast_is_replaced_only_when_every_city_is_present(weather_db, sql_dir):
    a, b = add_city(weather_db, "Chicago"), add_city(weather_db, "Peoria")
    now = datetime(2026, 11, 23, tzinfo=UTC)
    for city in (a, b):
        add_response(weather_db, city, "r1", payload(now, 168), now, source="forecast")

    counts = run_transform(weather_db, "r1", sql_dir)
    assert counts.forecast_replaced and counts.forecast_rows == 336

    # A later run with one city missing leaves the table alone.
    add_response(weather_db, a, "r2", payload(now + timedelta(days=1), 168, temp=5.0),
                 now + timedelta(days=1), source="forecast")
    counts = run_transform(weather_db, "r2", sql_dir)
    assert not counts.forecast_replaced and counts.forecast_rows == 336
    assert fetch_all(
        weather_db, "SELECT DISTINCT issued_at FROM staging.weather_forecast_hourly"
    ) == [(now,)]


def test_a_failed_transform_leaves_nothing_behind(weather_db, sql_dir, tmp_path):
    city = add_city(weather_db)
    add_response(weather_db, city, "r1", payload(datetime(2025, 1, 1, tzinfo=UTC), 24),
                 LONG_AGO)
    broken = tmp_path / "sql"
    (broken / "staging").mkdir(parents=True)
    (broken / "marts").mkdir()
    for name in ("staging/load_hourly.sql", "staging/load_forecast.sql"):
        (broken / name).write_text((sql_dir / name).read_text())
    (broken / "marts/rebuild_daily.sql").write_text("SELECT no_such_function();")

    with pytest.raises(Exception):
        run_transform(weather_db, "r1", broken)

    assert staging(weather_db, city) == []
