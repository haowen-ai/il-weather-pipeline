"""Which dates a run covers.

A run started on schedule, or by hand with no dates, is a ``scheduled`` run and
re-reads the most recent days. A run started by hand with ``start_date`` is a
``backfill`` over the dates given. See section 7 of the Technical Design.
"""

from __future__ import annotations

from datetime import date, timedelta, timezone
from typing import Any, Mapping

from weather_pipeline.tasks import Clock

SCHEDULED = "scheduled"
BACKFILL = "backfill"


class InvalidWindow(ValueError):
    """The trigger parameters do not describe a usable date range."""


def _parse(name: str, value: Any) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InvalidWindow(f"{name} must be a date like 2021-01-01, got {value!r}") from exc


def run_type_for(params: Mapping[str, Any] | None) -> str:
    """``backfill`` if the trigger supplied ``start_date``, else ``scheduled``."""
    return BACKFILL if (params or {}).get("start_date") else SCHEDULED


def resolve_window(
    params: Mapping[str, Any] | None,
    clock: Clock,
    refresh_days: int,
) -> tuple[str, date, date]:
    """Return ``(run_type, window_start, window_end)``; both dates inclusive.

    ``clock.as_of`` supplies "today" (in UTC), so a sample-mode run is dated by
    its sample set and not by the wall clock. When the clock carries the dates
    the sample covers, the window is cut down to them.
    """
    params = params or {}
    today = clock.as_of.astimezone(timezone.utc).date()
    start_raw = params.get("start_date")
    end_raw = params.get("end_date")

    if not start_raw:
        if end_raw:
            raise InvalidWindow("end_date was given without start_date")
        run_type = SCHEDULED
        start, end = today - timedelta(days=refresh_days), today
    else:
        run_type = BACKFILL
        start = _parse("start_date", start_raw)
        end = _parse("end_date", end_raw) if end_raw else today
        if start > today:
            raise InvalidWindow(f"start_date {start} is after today ({today})")
        if end > today:
            raise InvalidWindow(f"end_date {end} is after today ({today})")
        if end < start:
            raise InvalidWindow(f"end_date {end} is before start_date {start}")

    if clock.available_start is not None and clock.available_end is not None:
        start = max(start, clock.available_start)
        end = min(end, clock.available_end)
        if end < start:
            raise InvalidWindow(
                "the requested dates fall outside the sample data, which covers "
                f"{clock.available_start} to {clock.available_end}"
            )

    return run_type, start, end
