"""Tests for the data quality checks (Technical Design, sections 9 and 12).

Each test writes hand-made archive responses into ``raw.api_responses`` in
``weather_test`` and runs the real transform, so staging and the mart are
consistent with each other exactly as they are after a pipeline run. Bad data
is put into the responses; the transform keeps it unchanged (section 8), and
the checks must report it.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import fetch_all
from weather_pipeline.quality import (
    BLOCKING,
    CheckWindow,
    QualityCheckFailed,
    evaluate,
    run_checks,
    thresholds_from_config,
)
from weather_pipeline.transform import run_transform

UTC = timezone.utc
VARIABLES = (
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation", "rain", "snowfall", "wind_speed_10m", "wind_direction_10m",
)
CITIES = (("Chicago", "Illinois", "US"), ("Peoria", "Illinois", "US"))

# The run under test covers three UTC days; "now" is the moment the third ends.
START = datetime(2025, 1, 1, tzinfo=UTC)
WINDOW = (date(2025, 1, 1), date(2025, 1, 3))
AS_OF = datetime(2025, 1, 4, tzinfo=UTC)


@pytest.fixture
def sql_dir(settings):
    return settings.project_root / "sql"


def add_city(conn, name: str) -> int:
    return fetch_all(
        conn,
        """
        INSERT INTO core.locations
            (name, admin1, country_code, latitude, longitude, timezone, geocoded_at)
        VALUES (%s, 'Illinois', 'US', 41.85, -87.65, 'America/Chicago', now())
        RETURNING location_id
        """,
        (name,),
    )[0][0]


def payload(start: datetime, hours: int, overrides=None) -> dict:
    """An Open-Meteo-shaped hourly payload with ordinary values."""
    ordinary = {
        "temperature_2m": 5.0, "apparent_temperature": 2.0, "relative_humidity_2m": 70.0,
        "precipitation": 0.0, "rain": 0.0, "snowfall": 0.0,
        "wind_speed_10m": 12.0, "wind_direction_10m": 180.0,
    }
    times = [(start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(hours)]
    hourly = {"time": times, **{v: [ordinary[v]] * hours for v in VARIABLES}}
    for (var, i), value in (overrides or {}).items():
        hourly[var][i] = value
    return {"latitude": 41.86, "longitude": -87.65, "hourly": hourly}


def load(conn, sql_dir, run_id: str, city_payloads: dict[int, dict]) -> None:
    """Store one archive response per city, fetched at AS_OF, and transform."""
    for location_id, body in city_payloads.items():
        fetch_all(
            conn,
            """
            INSERT INTO raw.api_responses
                (source, request_key, location_id, request_url, payload, fetched_at, run_id)
            VALUES ('archive', 'archive:test', %s, 'https://example.test', %s::jsonb, %s, %s)
            RETURNING response_id
            """,
            (location_id, json.dumps(body), AS_OF, run_id),
        )
    conn.commit()
    run_transform(conn, run_id, sql_dir)


@pytest.fixture
def two_cities(weather_db):
    return [add_city(weather_db, name) for name, _, _ in CITIES]


def window(run_type="scheduled", start=WINDOW[0], end=WINDOW[1], as_of=AS_OF,
           cities=CITIES, run_id="r1") -> CheckWindow:
    return CheckWindow(run_id=run_id, run_type=run_type, window_start=start,
                       window_end=end, as_of=as_of, cities=cities)


def by_name(report):
    return {r.check_name: r for r in report.results}


def stored(conn, run_id="r1"):
    return {
        name: (severity, passed)
        for name, severity, passed in fetch_all(
            conn,
            "SELECT check_name, severity, passed FROM ops.dq_results WHERE run_id = %s",
            (run_id,),
        )
    }


# --------------------------------------------------------------------------


def test_clean_scheduled_run_passes_and_stores_every_result(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})

    report = run_checks(weather_db, window())

    assert all(r.passed for r in report.results), [r for r in report.results if not r.passed]
    assert report.rows_checked == 144
    rows = stored(weather_db)
    # Every check except coverage, which only applies to backfill runs.
    assert set(rows) == {
        "completeness", "uniqueness", "all_cities_present", "freshness",
        "reconciliation", "null_rate", "temperature_range", "humidity_range",
        "wind_direction_range", "non_negative",
    }
    assert all(passed for _, passed in rows.values())


def test_backfill_runs_coverage_instead_of_freshness(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})

    report = run_checks(weather_db, window(run_type="backfill"))

    names = by_name(report)
    assert "coverage" in names and names["coverage"].passed
    assert "freshness" not in names


def test_a_missing_hour_fails_completeness_and_results_are_still_stored(
    weather_db, sql_dir, two_cities
):
    chicago, peoria = two_cities
    # Make one hour of Chicago all-null; the transform drops such hours.
    gap = {(v, 30): None for v in VARIABLES}
    load(weather_db, sql_dir, "r1", {chicago: payload(START, 72, gap),
                                     peoria: payload(START, 72)})

    with pytest.raises(QualityCheckFailed, match="completeness"):
        run_checks(weather_db, window())

    result = by_name(evaluate(weather_db, window()))["completeness"]
    assert result.observed_value == 1
    assert result.details["examples"] == [
        {"city": "Chicago, Illinois", "utc_date": "2025-01-02", "hours": 23}
    ]
    # The failure was committed before the exception.
    assert stored(weather_db)["completeness"] == (BLOCKING, False)


def test_an_unfinished_day_is_not_counted(weather_db, sql_dir, two_cities):
    # Only 60 hours stored, but "now" is 12:00 on the third day: that day is not
    # over yet, so it is not checked for 24 rows.
    load(weather_db, sql_dir, "r1", {c: payload(START, 60) for c in two_cities})

    as_of = START + timedelta(hours=60)
    result = by_name(evaluate(weather_db, window(as_of=as_of)))["completeness"]

    assert result.passed
    assert result.details["city_days_checked"] == 4  # 2 cities x 2 finished days


def test_a_configured_city_without_rows_fails(weather_db, sql_dir, two_cities):
    chicago, _ = two_cities
    load(weather_db, sql_dir, "r1", {chicago: payload(START, 72)})

    with pytest.raises(QualityCheckFailed, match="all_cities_present"):
        run_checks(weather_db, window())

    result = by_name(evaluate(weather_db, window()))["all_cities_present"]
    assert result.details["missing"] == ["Peoria, Illinois"]


def test_a_never_geocoded_city_counts_as_missing(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})
    cities = CITIES + (("Quincy", "Illinois", "US"),)

    result = by_name(evaluate(weather_db, window(cities=cities)))["all_cities_present"]

    assert not result.passed and result.details["missing"] == ["Quincy, Illinois"]


def test_stale_data_fails_freshness(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})
    # Newest hour is 23:00 on 3 Jan; "now" is a day later.
    late = AS_OF + timedelta(days=1)

    result = by_name(evaluate(weather_db, window(as_of=late)))["freshness"]

    assert not result.passed
    assert result.observed_value == 25
    assert result.threshold == 6


def test_backfill_short_of_its_end_date_fails_coverage(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})
    # The run asked for two more days than were stored.
    w = window(run_type="backfill", end=date(2025, 1, 5),
               as_of=datetime(2025, 1, 10, tzinfo=UTC))

    result = by_name(evaluate(weather_db, w))["coverage"]

    assert not result.passed and result.observed_value == 2
    assert result.details["expected_through"] == "2025-01-05T23:00:00+00:00"


def test_mart_out_of_step_with_staging_fails_reconciliation(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})
    with weather_db.cursor() as cur:
        cur.execute(
            # The hours are provisional (fetched at AS_OF), and the mart requires
            # provisional_hours <= hours_present, so lower both.
            "UPDATE mart.weather_daily SET hours_present = hours_present - 1, "
            "provisional_hours = least(provisional_hours, hours_present - 1) "
            "WHERE location_id = %s AND local_date = '2025-01-02'",
            (two_cities[0],),
        )
    weather_db.commit()

    result = by_name(evaluate(weather_db, window()))["reconciliation"]

    assert not result.passed and result.observed_value == 1


def test_suspicious_values_only_warn(weather_db, sql_dir, two_cities):
    chicago, peoria = two_cities
    bad = {
        ("temperature_2m", 5): 70.0,           # above 55 °C
        ("relative_humidity_2m", 6): 120.0,    # above 100 %
        ("wind_direction_10m", 7): 400.0,      # above 360°
        ("precipitation", 8): -1.0,            # negative
        ("snowfall", 9): None,                 # one null among 144 rows: 0.7%
        ("rain", 10): None,
    }
    load(weather_db, sql_dir, "r1", {chicago: payload(START, 72, bad),
                                     peoria: payload(START, 72)})

    report = run_checks(weather_db, window())  # must not raise

    results = by_name(report)
    for name in ("temperature_range", "humidity_range", "wind_direction_range", "non_negative"):
        assert not results[name].passed, name
        assert results[name].observed_value == 1, name
    assert results["temperature_range"].details["max"] == 70.0
    assert results["non_negative"].details["precipitation_mm"]["negative_rows"] == 1
    # 1 null in 144 rows is under the default 1%.
    assert results["null_rate"].passed
    assert all(r.passed for r in report.blocking_failures) and not report.blocking_failures


def test_null_rate_warns_above_threshold(weather_db, sql_dir, two_cities):
    chicago, peoria = two_cities
    nulls = {("snowfall", i): None for i in range(5)}  # 5 of 144 rows: 3.5%
    load(weather_db, sql_dir, "r1", {chicago: payload(START, 72, nulls),
                                     peoria: payload(START, 72)})

    result = by_name(run_checks(weather_db, window()))["null_rate"]

    assert not result.passed
    assert result.details["over_threshold"] == {"snowfall_cm": pytest.approx(5 / 144, abs=1e-6)}


def test_a_retried_run_replaces_its_results(weather_db, sql_dir, two_cities):
    load(weather_db, sql_dir, "r1", {c: payload(START, 72) for c in two_cities})

    run_checks(weather_db, window())
    run_checks(weather_db, window())

    (count,) = fetch_all(weather_db, "SELECT count(*) FROM ops.dq_results")[0]
    assert count == 10


def test_thresholds_come_from_config_with_defaults_for_the_rest():
    merged = thresholds_from_config({"quality": {"freshness_max_lag_hours": 12}})

    assert merged["freshness_max_lag_hours"] == 12
    assert merged["temperature_c"] == [-50, 55]
    assert thresholds_from_config({})["null_rate_max"] == 0.01
