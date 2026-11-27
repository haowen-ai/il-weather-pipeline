"""raw -> staging -> mart, as one transaction (Technical Design, sections 6 and 8).

The SQL lives in ``sql/staging/`` and ``sql/marts/``; this module only runs it
in order and collects the counts:

1. ``staging/load_hourly.sql``   upsert this run's archive hours into staging
2. ``staging/load_forecast.sql`` replace the forecast table if every city is in
3. ``marts/rebuild_daily.sql``   recompute every local date step 1 touched

Everything is committed together or not at all, so a failed transform leaves
staging and the marts as they were and the run can simply be retried.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

STEPS = (
    "staging/load_hourly.sql",
    "staging/load_forecast.sql",
    "marts/rebuild_daily.sql",
)

DEFAULT_SETTLE_HOURS = 48


@dataclass(frozen=True)
class TransformCounts:
    hours_read: int          # hourly values found in this run's archive responses
    hours_kept: int          # after dropping future and all-null hours, one per city-hour
    hours_written: int       # staging rows inserted or replaced
    forecast_cities: int     # cities with a forecast in this run
    forecast_replaced: bool  # whether the forecast table was replaced
    forecast_rows: int       # rows in the forecast table afterwards
    days_rebuilt: int        # (city, local date) rows recomputed in mart.weather_daily


def _run_file(cur, path: Path, params: dict) -> tuple:
    """Execute every statement in ``path``; return the last statement's row."""
    cur.execute(path.read_text(encoding="utf-8"), params)
    return cur.fetchone()


def run_transform(
    conn,
    run_id: str,
    sql_dir: Path,
    settle_hours: int = DEFAULT_SETTLE_HOURS,
) -> TransformCounts:
    """Transform this run's responses and commit; roll back on any error."""
    params = {"run_id": run_id, "settle_hours": int(settle_hours)}
    sql_dir = Path(sql_dir)
    try:
        with conn.cursor() as cur:
            hours_read, hours_kept, hours_written = _run_file(
                cur, sql_dir / STEPS[0], params
            )
            forecast_cities, forecast_replaced, forecast_rows = _run_file(
                cur, sql_dir / STEPS[1], params
            )
            (days_rebuilt,) = _run_file(cur, sql_dir / STEPS[2], params)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    counts = TransformCounts(
        hours_read=hours_read,
        hours_kept=hours_kept,
        hours_written=hours_written,
        forecast_cities=forecast_cities,
        forecast_replaced=bool(forecast_replaced),
        forecast_rows=forecast_rows,
        days_rebuilt=days_rebuilt,
    )
    log.info("transform %s: %s", run_id, counts)
    if forecast_cities and not forecast_replaced:
        log.warning(
            "run %s fetched forecasts for %d cities, not all; forecast table kept",
            run_id, forecast_cities,
        )
    return counts
