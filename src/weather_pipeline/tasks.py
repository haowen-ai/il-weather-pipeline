"""The pipeline's steps, as plain functions the DAG calls.

This module is the meeting point between the DAG and the code behind it. The
DAG calls nothing else, and nothing here imports Airflow, so every step can
also be run from the command line or a test.

Each function takes the run's :class:`RunContext` and returns a
:class:`StepResult` with its counts, which end up in ``ops.task_metrics``.
Raise an exception to fail the step; the DAG records the message.

The bodies below are placeholders that do no work. The owner of each area
replaces a body with a call into their own package and keeps the signature:

==========================  ================================
``resolve_clock``           ingestion (sample manifest)
``sync_locations``          ingestion
``extract_archive``         ingestion
``extract_forecast``        ingestion
``transform``               database and SQL
``run_quality_checks``      quality
==========================  ================================
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from weather_pipeline.config import Settings, get_settings

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Shared types
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RunContext:
    """What every step needs to know about the run it belongs to.

    ``as_of`` is the pipeline's "now": the real time for an API run, and the
    sample set's ``as_of`` in sample mode. Use it for the provisional/final
    rule and for freshness checks. ``started_at`` is always the real clock and
    is only for timing.
    """

    dag_id: str
    run_id: str
    run_type: str  # "scheduled" or "backfill"
    window_start: date
    window_end: date
    source_mode: str  # "api" or "sample"
    started_at: datetime
    as_of: datetime

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form, for passing between Airflow tasks."""
        return {
            "dag_id": self.dag_id,
            "run_id": self.run_id,
            "run_type": self.run_type,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "source_mode": self.source_mode,
            "started_at": self.started_at.isoformat(),
            "as_of": self.as_of.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunContext":
        return cls(
            dag_id=data["dag_id"],
            run_id=data["run_id"],
            run_type=data["run_type"],
            window_start=date.fromisoformat(data["window_start"]),
            window_end=date.fromisoformat(data["window_end"]),
            source_mode=data["source_mode"],
            started_at=datetime.fromisoformat(data["started_at"]),
            as_of=datetime.fromisoformat(data["as_of"]),
        )


@dataclass(frozen=True)
class StepResult:
    """Counts a step reports. Leave a field at 0 if it does not apply."""

    rows_in: int = 0
    rows_out: int = 0
    api_calls: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class LocationSyncResult:
    """``sync_locations`` returns the cities to fetch as well as its counts.

    Each location is a small JSON-safe dict with at least ``name``, ``admin1``
    and ``country_code``; ``location_id`` is the key in ``core.locations``.
    """

    locations: list[dict[str, Any]]
    metrics: StepResult = field(default_factory=StepResult)


@dataclass(frozen=True)
class Clock:
    """The pipeline's "now", and in sample mode the dates the sample covers."""

    as_of: datetime
    available_start: date | None = None
    available_end: date | None = None


class SampleDataMissing(RuntimeError):
    """Sample mode was requested but ``data/sample/`` has no usable manifest."""


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------

# Used only until config/locations.yaml exists. The cities are those listed in
# the Project Blueprint.
_BLUEPRINT_CITIES = (
    "Chicago",
    "Evanston",
    "Rockford",
    "Moline",
    "Peoria",
    "Bloomington",
    "Champaign",
    "Springfield",
    "Quincy",
    "Carbondale",
)


def resolve_clock(settings: Settings | None = None, now: datetime | None = None) -> Clock:
    """Return the pipeline's "now" for the current source mode.

    API mode: the real UTC time, with no limit on dates.

    Sample mode: read from ``data/sample/manifest.json``, which must provide
    ``as_of`` (an ISO timestamp) and ``window_start`` / ``window_end`` (ISO
    dates, the range the saved responses cover). Without this a replay years
    later would see every sample hour as ancient.
    """
    settings = settings or get_settings()
    if settings.source_mode == "api":
        return Clock(as_of=now or datetime.now(timezone.utc))

    manifest_path = settings.sample_dir / "manifest.json"
    if not manifest_path.exists():
        raise SampleDataMissing(
            f"WEATHER_SOURCE=sample but {manifest_path} does not exist"
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    try:
        as_of = datetime.fromisoformat(str(manifest["as_of"]).replace("Z", "+00:00"))
        start = date.fromisoformat(manifest["window_start"])
        end = date.fromisoformat(manifest["window_end"])
    except (KeyError, ValueError) as exc:
        raise SampleDataMissing(
            f"{manifest_path} needs as_of, window_start and window_end: {exc}"
        ) from exc
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    return Clock(as_of=as_of, available_start=start, available_end=end)


def _configured_locations(settings: Settings) -> list[dict[str, Any]]:
    path = settings.config_dir / "locations.yaml"
    if path.exists():
        import yaml

        entries = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(
            "locations", []
        )
    else:
        entries = [
            {"name": name, "admin1": "Illinois", "country_code": "US"}
            for name in _BLUEPRINT_CITIES
        ]
    return [
        {
            "location_id": None,
            "name": entry["name"],
            "admin1": entry["admin1"],
            "country_code": entry["country_code"],
        }
        for entry in entries
    ]


def _run_ingestion(step):
    """Run an ``ingestion.steps`` call with a client for the current source
    mode and a store on the pipeline database.

    ``step`` receives ``(client, store, config)``. The transaction is committed
    only if it returns; on an exception the connection is closed without a
    commit, so a failed step leaves nothing half-written.
    """
    from weather_pipeline import db
    from weather_pipeline.config import load_pipeline_config
    from weather_pipeline.ingestion.sample import make_client
    from weather_pipeline.ingestion.store import PgStore

    settings = get_settings()
    config = load_pipeline_config(settings)
    client = make_client(settings.source_mode, settings.sample_dir, config.get("http"))
    conn = db.connect(settings)
    try:
        result = step(client, PgStore(conn), config)
        conn.commit()
        return result
    finally:
        conn.close()


def _step_result(counts) -> StepResult:
    return StepResult(
        rows_in=counts.rows_in, rows_out=counts.rows_out, api_calls=counts.api_calls
    )


def sync_locations(ctx: RunContext) -> LocationSyncResult:
    """Geocode the configured cities that are not stored yet; return them all.

    ``rows_in`` is the number of configured cities, ``rows_out`` the number
    newly stored in ``core.locations``.
    """
    from weather_pipeline.ingestion import steps

    configured = _configured_locations(get_settings())
    locations, counts = _run_ingestion(
        lambda client, store, config: steps.sync_locations(
            client, store, configured, ctx.run_id
        )
    )
    return LocationSyncResult(locations=locations, metrics=_step_result(counts))


def extract_archive(ctx: RunContext, location: dict[str, Any]) -> StepResult:
    """Fetch one city's history for the run's window into ``raw.api_responses``.

    ``rows_in`` is the hours received, ``rows_out`` the responses stored.
    """
    from weather_pipeline.ingestion import steps

    counts = _run_ingestion(
        lambda client, store, config: steps.extract_archive(
            client,
            store,
            location,
            ctx.window_start,
            ctx.window_end,
            as_of=ctx.as_of,
            variables=config["variables"],
            model=config["archive"]["model"],
            run_id=ctx.run_id,
        )
    )
    return _step_result(counts)


def extract_forecast(ctx: RunContext, locations: list[dict[str, Any]]) -> StepResult:
    """Fetch the seven-day forecast for every city into ``raw.api_responses``.

    ``rows_in`` is the hours received, ``rows_out`` the responses stored.
    """
    from weather_pipeline.ingestion import steps

    counts = _run_ingestion(
        lambda client, store, config: steps.extract_forecast(
            client,
            store,
            locations,
            days=config["daily"]["forecast_days"],
            variables=config["variables"],
            run_id=ctx.run_id,
        )
    )
    return _step_result(counts)


def transform(ctx: RunContext) -> StepResult:
    """Load staging from this run's responses and rebuild the affected days.

    ``rows_in`` counts the hourly values read from this run's archive
    responses; ``rows_out`` the staging rows written plus the daily rows
    rebuilt.
    """
    from weather_pipeline import db
    from weather_pipeline.config import load_pipeline_config
    from weather_pipeline.transform import DEFAULT_SETTLE_HOURS, run_transform

    settings = get_settings()
    settle_hours = (
        load_pipeline_config(settings)
        .get("archive", {})
        .get("settle_hours", DEFAULT_SETTLE_HOURS)
    )
    conn = db.connect(settings)
    try:
        counts = run_transform(
            conn, ctx.run_id, settings.project_root / "sql", settle_hours
        )
    finally:
        conn.close()
    return StepResult(
        rows_in=counts.hours_read,
        rows_out=counts.hours_written + counts.days_rebuilt,
    )


def run_quality_checks(ctx: RunContext) -> StepResult:
    """Run the checks, store every result, and raise if a blocking one fails.

    ``rows_in`` is the staging rows in the run's window, ``rows_out`` the
    results written to ``ops.dq_results``. A blocking failure raises
    :class:`~weather_pipeline.quality.QualityCheckFailed` after the results
    are committed, so they are visible even though the run fails.
    """
    from weather_pipeline import db
    from weather_pipeline.config import load_pipeline_config
    from weather_pipeline.quality import CheckWindow, run_checks, thresholds_from_config

    settings = get_settings()
    cities = tuple(
        (c["name"], c["admin1"], c["country_code"])
        for c in _configured_locations(settings)
    )
    window = CheckWindow(
        run_id=ctx.run_id,
        run_type=ctx.run_type,
        window_start=ctx.window_start,
        window_end=ctx.window_end,
        as_of=ctx.as_of,
        cities=cities,
    )
    thresholds = thresholds_from_config(load_pipeline_config(settings))
    conn = db.connect(settings)
    try:
        report = run_checks(conn, window, thresholds)
    finally:
        conn.close()
    return StepResult(rows_in=report.rows_checked, rows_out=len(report.results))
