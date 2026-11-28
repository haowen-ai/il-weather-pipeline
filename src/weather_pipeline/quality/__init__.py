"""Data quality checks (Technical Design, section 9).

Each check reads ``staging.weather_hourly`` (and, for reconciliation,
``mart.weather_daily``) over the run's window and produces one
:class:`CheckResult`. :func:`run_checks` runs them all, writes every result to
``ops.dq_results`` whether it passed or not, commits, and only then raises
:class:`QualityCheckFailed` if a blocking check failed. A warning is recorded
and the run continues.

The run's window is a range of UTC dates, the same dates the archive was
requested for: from ``window_start`` 00:00 UTC up to, but not including,
``window_end + 1 day`` 00:00 UTC.

Freshness applies to scheduled runs only and coverage to backfill runs only;
a check that does not apply to the run is not run and writes no row.

Thresholds come from the ``quality`` block of ``config/pipeline.yaml``; any key
left out uses the default in :data:`DEFAULT_THRESHOLDS`.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)

BLOCKING = "blocking"
WARNING = "warning"

DEFAULT_THRESHOLDS: dict[str, Any] = {
    # Freshness: newest stored hour may be at most this far behind as_of.
    "freshness_max_lag_hours": 6,
    # Null rate: largest share of nulls allowed in any one measure (0.01 = 1%).
    "null_rate_max": 0.01,
    "temperature_c": [-50, 55],
    "humidity_pct": [0, 100],
    "wind_direction_deg": [0, 360],
}

MEASURES = (
    "temperature_c",
    "apparent_temperature_c",
    "relative_humidity_pct",
    "precipitation_mm",
    "rain_mm",
    "snowfall_cm",
    "wind_speed_kmh",
    "wind_direction_deg",
)
NON_NEGATIVE = ("precipitation_mm", "rain_mm", "snowfall_cm", "wind_speed_kmh")

# Examples kept in ``details`` for a failing check; enough to start debugging
# without storing thousands of rows.
MAX_EXAMPLES = 20


class QualityCheckFailed(RuntimeError):
    """At least one blocking check failed. The results are already stored."""


@dataclass(frozen=True)
class CheckWindow:
    """What the checks need to know about the run."""

    run_id: str
    run_type: str  # "scheduled" or "backfill"
    window_start: date
    window_end: date
    as_of: datetime
    # Configured cities as (name, admin1, country_code).
    cities: tuple[tuple[str, str, str], ...]

    @property
    def start_ts(self) -> datetime:
        return datetime.combine(self.window_start, time(0), tzinfo=timezone.utc)

    @property
    def end_ts(self) -> datetime:
        """Exclusive end: midnight UTC after ``window_end``."""
        return datetime.combine(
            self.window_end + timedelta(days=1), time(0), tzinfo=timezone.utc
        )


@dataclass(frozen=True)
class CheckResult:
    check_name: str
    severity: str
    passed: bool
    observed_value: float | None = None
    threshold: float | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class QualityReport:
    results: list[CheckResult]
    rows_checked: int

    @property
    def blocking_failures(self) -> list[CheckResult]:
        return [r for r in self.results if r.severity == BLOCKING and not r.passed]

    @property
    def warnings(self) -> list[CheckResult]:
        return [r for r in self.results if r.severity == WARNING and not r.passed]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _rows(cur, sql: str, params: dict) -> list[tuple]:
    cur.execute(sql, params)
    return cur.fetchall()


def _params(w: CheckWindow) -> dict[str, Any]:
    names, admin1s, countries = (list(x) for x in zip(*w.cities)) if w.cities else ([], [], [])
    return {
        "start_ts": w.start_ts,
        "end_ts": w.end_ts,
        "as_of": w.as_of,
        "names": names,
        "admin1s": admin1s,
        "countries": countries,
    }


# The configured cities, matched to core.locations. location_id is null for a
# configured city that has never been geocoded.
_CITIES_CTE = """
configured AS (
    SELECT c.name, c.admin1, c.country_code, l.location_id
    FROM unnest(%(names)s::text[], %(admin1s)s::text[], %(countries)s::text[])
         AS c (name, admin1, country_code)
    LEFT JOIN core.locations l USING (name, admin1, country_code)
)
"""


def _city_label(name: str, admin1: str) -> str:
    return f"{name}, {admin1}"


# --------------------------------------------------------------------------
# Blocking checks
# --------------------------------------------------------------------------


def check_completeness(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """24 rows per city for every completed UTC day in the window.

    A UTC day is completed when its last hour is at or before ``as_of``.
    """
    rows = _rows(
        cur,
        "WITH " + _CITIES_CTE + """,
        days AS (
            SELECT d::date AS utc_date
            FROM generate_series(
                (%(start_ts)s AT TIME ZONE 'UTC')::date,
                (%(end_ts)s AT TIME ZONE 'UTC')::date - 1,
                interval '1 day'
            ) AS d
            -- Completed: midnight after the day is at or before as_of.
            WHERE d + interval '1 day' <= %(as_of)s AT TIME ZONE 'UTC'
        ),
        counts AS (
            SELECT location_id, (observed_at AT TIME ZONE 'UTC')::date AS utc_date,
                   count(*) AS n
            FROM staging.weather_hourly
            WHERE observed_at >= %(start_ts)s AND observed_at < %(end_ts)s
            GROUP BY 1, 2
        )
        SELECT c.name, c.admin1, d.utc_date, coalesce(n.n, 0) AS hours
        FROM configured c
        CROSS JOIN days d
        LEFT JOIN counts n ON n.location_id = c.location_id AND n.utc_date = d.utc_date
        ORDER BY d.utc_date, c.name
        """,
        _params(w),
    )
    bad = [r for r in rows if r[3] != 24]
    return CheckResult(
        "completeness", BLOCKING, passed=not bad,
        observed_value=len(bad), threshold=0,
        details={
            "city_days_checked": len(rows),
            "city_days_incomplete": len(bad),
            "examples": [
                {"city": _city_label(r[0], r[1]), "utc_date": r[2].isoformat(), "hours": r[3]}
                for r in bad[:MAX_EXAMPLES]
            ],
        },
    )


def check_uniqueness(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """No repeated (location_id, observed_at).

    The primary key already prevents this; the check proves it held, and would
    catch it if the key were ever dropped.
    """
    rows = _rows(
        cur,
        """
        SELECT location_id, observed_at, count(*)
        FROM staging.weather_hourly
        WHERE observed_at >= %(start_ts)s AND observed_at < %(end_ts)s
        GROUP BY 1, 2
        HAVING count(*) > 1
        ORDER BY 2, 1
        """,
        _params(w),
    )
    return CheckResult(
        "uniqueness", BLOCKING, passed=not rows,
        observed_value=len(rows), threshold=0,
        details={
            "duplicate_keys": len(rows),
            "examples": [
                {"location_id": r[0], "observed_at": r[1].isoformat(), "rows": r[2]}
                for r in rows[:MAX_EXAMPLES]
            ],
        },
    )


def check_all_cities_present(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """Every configured city has rows in the window."""
    rows = _rows(
        cur,
        "WITH " + _CITIES_CTE + """
        SELECT c.name, c.admin1,
               EXISTS (
                   SELECT 1 FROM staging.weather_hourly h
                   WHERE h.location_id = c.location_id
                     AND h.observed_at >= %(start_ts)s AND h.observed_at < %(end_ts)s
               ) AS present
        FROM configured c
        ORDER BY c.name
        """,
        _params(w),
    )
    missing = [_city_label(r[0], r[1]) for r in rows if not r[2]]
    return CheckResult(
        "all_cities_present", BLOCKING, passed=not missing,
        observed_value=len(missing), threshold=0,
        details={"cities_configured": len(rows), "missing": missing},
    )


def check_freshness(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """Scheduled runs: every city's newest hour is within the lag of as_of.

    The observed value is the largest lag across cities, in hours. A city with
    no rows at all counts as infinitely stale.
    """
    max_lag = float(thresholds["freshness_max_lag_hours"])
    rows = _rows(
        cur,
        "WITH " + _CITIES_CTE + """
        SELECT c.name, c.admin1,
               (SELECT max(observed_at) FROM staging.weather_hourly h
                WHERE h.location_id = c.location_id AND h.observed_at <= %(as_of)s)
        FROM configured c
        ORDER BY c.name
        """,
        _params(w),
    )
    lags = {}
    for name, admin1, newest in rows:
        lag = None if newest is None else (w.as_of - newest).total_seconds() / 3600
        lags[_city_label(name, admin1)] = (newest, lag)
    stale = {c: v for c, v in lags.items() if v[1] is None or v[1] > max_lag}
    known = [v[1] for v in lags.values() if v[1] is not None]
    worst = max(known) if known else None
    return CheckResult(
        "freshness", BLOCKING, passed=not stale and bool(rows),
        observed_value=None if worst is None else round(worst, 2),
        threshold=max_lag,
        details={
            "as_of": w.as_of.isoformat(),
            "stale": {
                c: (None if newest is None else newest.isoformat())
                for c, (newest, _) in stale.items()
            },
        },
    )


def check_coverage(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """Backfill runs: every city has rows through the requested end date.

    "Through" means the last hour of ``window_end`` (23:00 UTC), or the last
    whole hour before ``as_of`` if the window reaches today.
    """
    expected_last = min(
        w.end_ts - timedelta(hours=1),
        w.as_of.replace(minute=0, second=0, microsecond=0),
    )
    rows = _rows(
        cur,
        "WITH " + _CITIES_CTE + """
        SELECT c.name, c.admin1,
               (SELECT max(observed_at) FROM staging.weather_hourly h
                WHERE h.location_id = c.location_id
                  AND h.observed_at >= %(start_ts)s AND h.observed_at < %(end_ts)s)
        FROM configured c
        ORDER BY c.name
        """,
        _params(w),
    )
    short = {
        _city_label(name, admin1): (None if newest is None else newest.isoformat())
        for name, admin1, newest in rows
        if newest is None or newest < expected_last
    }
    return CheckResult(
        "coverage", BLOCKING, passed=not short,
        observed_value=len(short), threshold=0,
        details={"expected_through": expected_last.isoformat(), "short": short},
    )


def check_reconciliation(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """mart.weather_daily.hours_present matches the staging rows, day by day.

    Covers every local date that has at least one staging hour in the window.
    Staging is read one day either side of the window so those local dates are
    counted in full. Checking each day, rather than only the two totals, also
    catches errors that would cancel out in a sum.
    """
    rows = _rows(
        cur,
        """
        WITH staged AS (
            SELECT h.location_id,
                   (h.observed_at AT TIME ZONE l.timezone)::date AS local_date,
                   count(*) AS hours,
                   bool_or(h.observed_at >= %(start_ts)s AND h.observed_at < %(end_ts)s)
                       AS in_window
            FROM staging.weather_hourly h
            JOIN core.locations l USING (location_id)
            WHERE h.observed_at >= %(start_ts)s - interval '1 day'
              AND h.observed_at <  %(end_ts)s + interval '1 day'
            GROUP BY 1, 2
        )
        SELECT s.location_id, s.local_date, s.hours, coalesce(m.hours_present, 0)
        FROM staged s
        LEFT JOIN mart.weather_daily m
               ON m.location_id = s.location_id AND m.local_date = s.local_date
        WHERE s.in_window
        ORDER BY s.local_date, s.location_id
        """,
        _params(w),
    )
    bad = [r for r in rows if r[2] != r[3]]
    return CheckResult(
        "reconciliation", BLOCKING, passed=not bad,
        observed_value=len(bad), threshold=0,
        details={
            "days_checked": len(rows),
            "staging_hours": sum(r[2] for r in rows),
            "mart_hours_present": sum(r[3] for r in rows),
            "examples": [
                {"location_id": r[0], "local_date": r[1].isoformat(),
                 "staging_hours": r[2], "hours_present": r[3]}
                for r in bad[:MAX_EXAMPLES]
            ],
        },
    )


# --------------------------------------------------------------------------
# Warnings
# --------------------------------------------------------------------------


def _window_rows(cur, w: CheckWindow) -> int:
    (n,) = _rows(
        cur,
        "SELECT count(*) FROM staging.weather_hourly "
        "WHERE observed_at >= %(start_ts)s AND observed_at < %(end_ts)s",
        _params(w),
    )[0]
    return n


def check_null_rate(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """Share of nulls per measure is under the threshold."""
    limit = float(thresholds["null_rate_max"])
    selects = ", ".join(f"count(*) - count({m})" for m in MEASURES)
    row = _rows(
        cur,
        f"SELECT count(*), {selects} FROM staging.weather_hourly "
        "WHERE observed_at >= %(start_ts)s AND observed_at < %(end_ts)s",
        _params(w),
    )[0]
    total, nulls = row[0], row[1:]
    shares = {m: (n / total if total else 0.0) for m, n in zip(MEASURES, nulls)}
    over = {m: round(s, 6) for m, s in shares.items() if s >= limit}
    return CheckResult(
        "null_rate", WARNING, passed=not over,
        observed_value=round(max(shares.values()), 6) if shares else 0.0,
        threshold=limit,
        details={
            "rows": total,
            "share_by_measure": {m: round(s, 6) for m, s in shares.items()},
            "over_threshold": over,
        },
    )


def _out_of_range(cur, w: CheckWindow, column: str, low, high) -> tuple[int, Any, Any]:
    """Rows where ``column`` is outside [low, high]; and the column's min, max."""
    conditions = []
    if low is not None:
        conditions.append(f"{column} < {float(low)!r}")
    if high is not None:
        conditions.append(f"{column} > {float(high)!r}")
    row = _rows(
        cur,
        f"SELECT count(*) FILTER (WHERE {' OR '.join(conditions)}), "
        f"min({column}), max({column}) FROM staging.weather_hourly "
        "WHERE observed_at >= %(start_ts)s AND observed_at < %(end_ts)s",
        _params(w),
    )[0]
    return row[0], row[1], row[2]


def _num(value):
    return None if value is None else float(value)


def _range_check(name: str, column: str, key: str) -> Callable:
    def check(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
        low, high = thresholds[key]
        count, lo, hi = _out_of_range(cur, w, column, low, high)
        return CheckResult(
            name, WARNING, passed=count == 0,
            observed_value=count, threshold=0,
            details={"column": column, "allowed": [low, high],
                     "min": _num(lo), "max": _num(hi)},
        )

    check.__name__ = f"check_{name}"
    check.__doc__ = f"{column} within the configured range (``quality.{key}``)."
    return check


check_temperature_range = _range_check("temperature_range", "temperature_c", "temperature_c")
check_humidity_range = _range_check("humidity_range", "relative_humidity_pct", "humidity_pct")
check_wind_direction_range = _range_check(
    "wind_direction_range", "wind_direction_deg", "wind_direction_deg"
)


def check_non_negative(cur, w: CheckWindow, thresholds: dict) -> CheckResult:
    """Precipitation, rain, snowfall, and wind speed are never negative."""
    by_column = {}
    for column in NON_NEGATIVE:
        count, lo, _ = _out_of_range(cur, w, column, 0, None)
        by_column[column] = {"negative_rows": count, "min": _num(lo)}
    total = sum(v["negative_rows"] for v in by_column.values())
    return CheckResult(
        "non_negative", WARNING, passed=total == 0,
        observed_value=total, threshold=0, details=by_column,
    )


# --------------------------------------------------------------------------
# Running and storing
# --------------------------------------------------------------------------

# (check, applies to this run?) in the order of section 9.
CHECKS: tuple[tuple[Callable, Callable[[CheckWindow], bool]], ...] = (
    (check_completeness, lambda w: True),
    (check_uniqueness, lambda w: True),
    (check_all_cities_present, lambda w: True),
    (check_freshness, lambda w: w.run_type == "scheduled"),
    (check_coverage, lambda w: w.run_type == "backfill"),
    (check_reconciliation, lambda w: True),
    (check_null_rate, lambda w: True),
    (check_temperature_range, lambda w: True),
    (check_humidity_range, lambda w: True),
    (check_wind_direction_range, lambda w: True),
    (check_non_negative, lambda w: True),
)


def thresholds_from_config(config: dict[str, Any]) -> dict[str, Any]:
    """``quality`` block of the pipeline config laid over the defaults."""
    merged = dict(DEFAULT_THRESHOLDS)
    merged.update((config or {}).get("quality") or {})
    return merged


def evaluate(conn, window: CheckWindow, thresholds: dict | None = None) -> QualityReport:
    """Run the checks that apply to this run and return their results.

    Read-only: nothing is written and nothing is committed.
    """
    thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    with conn.cursor() as cur:
        results = [check(cur, window, thresholds) for check, applies in CHECKS
                   if applies(window)]
        rows = _window_rows(cur, window)
    return QualityReport(results=results, rows_checked=rows)


def store_results(conn, run_id: str, results: Iterable[CheckResult]) -> int:
    """Write the results to ``ops.dq_results``; a retried run replaces its rows."""
    results = list(results)
    with conn.cursor() as cur:
        for r in results:
            cur.execute(
                """
                INSERT INTO ops.dq_results
                    (run_id, check_name, severity, passed, observed_value,
                     threshold, details, checked_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, now())
                ON CONFLICT (run_id, check_name) DO UPDATE SET
                    severity = EXCLUDED.severity,
                    passed = EXCLUDED.passed,
                    observed_value = EXCLUDED.observed_value,
                    threshold = EXCLUDED.threshold,
                    details = EXCLUDED.details,
                    checked_at = EXCLUDED.checked_at
                """,
                (run_id, r.check_name, r.severity, r.passed, r.observed_value,
                 r.threshold, json.dumps(r.details, default=str)),
            )
    return len(results)


def run_checks(conn, window: CheckWindow, thresholds: dict | None = None) -> QualityReport:
    """Evaluate, store every result, commit, then raise if a blocking check failed."""
    try:
        report = evaluate(conn, window, thresholds)
        store_results(conn, window.run_id, report.results)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    for r in report.warnings:
        log.warning("quality warning %s: observed %s, details %s",
                    r.check_name, r.observed_value, r.details)
    failed = report.blocking_failures
    if failed:
        summary = "; ".join(f"{r.check_name} (observed {r.observed_value})" for r in failed)
        raise QualityCheckFailed(f"blocking quality checks failed: {summary}")
    log.info("quality checks for %s: %d run, %d warnings",
             window.run_id, len(report.results), len(report.warnings))
    return report
