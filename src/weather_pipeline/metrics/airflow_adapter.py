"""The parts of run measurement that read Airflow's own records.

Airflow already knows the state, start, end and attempt number of every task
instance. Each task adds its own counts as an XCom. ``finish_run`` joins the
two and writes ``ops.task_metrics``; the DAG-level callbacks add the row for
``finish_run`` itself and closes the run. See section 7 of the Technical
Design, "How the run is measured".

Airflow is imported inside the functions that need it, so the rest of the
package still imports without it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from weather_pipeline import db, run_window, tasks
from weather_pipeline.config import get_settings, load_pipeline_config
from weather_pipeline.metrics import store

log = logging.getLogger(__name__)

START_TASK_ID = "start_run"
FINISH_TASK_ID = "finish_run"
METRICS_KEY = "metrics"
ERROR_KEY = "error"
_ERROR_MAX_CHARS = 2000
_FAILED_STATES = {"failed", "upstream_failed"}


# --------------------------------------------------------------------------
# Used by every step task
# --------------------------------------------------------------------------


def call_step(context: Mapping[str, Any], fn: Callable[..., Any], *args: Any) -> Any:
    """Run one pipeline step and publish its counts for ``finish_run``.

    The counts go to the ``metrics`` XCom. If the step raises, the message goes
    to the ``error`` XCom and the exception continues, so Airflow marks the
    task failed and retries it as usual.
    """
    ti = context["ti"]
    try:
        result = fn(*args)
    except Exception as exc:
        ti.xcom_push(key=ERROR_KEY, value=_describe(exc))
        raise
    step_metrics = getattr(result, "metrics", result)
    if isinstance(step_metrics, tasks.StepResult):
        ti.xcom_push(key=METRICS_KEY, value=step_metrics.to_dict())
    return result


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:_ERROR_MAX_CHARS]


# --------------------------------------------------------------------------
# start_run
# --------------------------------------------------------------------------


def start_run(context: Mapping[str, Any]) -> dict[str, Any]:
    """Work out the run's dates, record the run, and return its context.

    Runs once per DAG run. The dates are saved with the run, and a retry reads
    them back, so every task in the run works on the same window.
    """
    ti = context["ti"]
    try:
        return _start_run(context).to_dict()
    except Exception as exc:
        ti.xcom_push(key=ERROR_KEY, value=_describe(exc))
        raise


def _start_run(context: Mapping[str, Any]) -> tasks.RunContext:
    dag_run = context["dag_run"]
    settings = get_settings()
    config = load_pipeline_config(settings)

    clock = tasks.resolve_clock(settings)
    run_type, window_start, window_end = run_window.resolve_window(
        context.get("params"), clock, int(config["daily"]["archive_refresh_days"])
    )
    started_at = dag_run.start_date or datetime.now(timezone.utc)

    conn = db.connect(settings)
    try:
        stored = store.open_run(
            conn,
            dag_id=dag_run.dag_id,
            run_id=dag_run.run_id,
            run_type=run_type,
            window_start=window_start,
            window_end=window_end,
            logical_date=_logical_date(dag_run),
            source_mode=settings.source_mode,
            started_at=started_at,
        )
        conn.commit()
    finally:
        conn.close()

    # In API mode "now" is frozen at the moment the run started, so a retried
    # task applies the provisional/final rule against the same instant.
    as_of = clock.as_of if settings.source_mode == "sample" else stored.started_at
    return tasks.RunContext(
        dag_id=dag_run.dag_id,
        run_id=dag_run.run_id,
        run_type=stored.run_type,
        window_start=stored.window_start or window_start,
        window_end=stored.window_end or window_end,
        source_mode=settings.source_mode,
        started_at=stored.started_at,
        as_of=as_of,
    )


def _logical_date(dag_run) -> datetime | None:
    return getattr(dag_run, "logical_date", None) or getattr(
        dag_run, "execution_date", None
    )


# --------------------------------------------------------------------------
# finish_run
# --------------------------------------------------------------------------


def finish_run(context: Mapping[str, Any]) -> None:
    """Write one ``ops.task_metrics`` row per task instance, then fail the run
    if any other task failed.

    The rows are committed before the check. Without the check Airflow would
    judge the run by this task alone and report a broken run as successful.
    """
    from airflow.exceptions import AirflowException

    dag_run = context["dag_run"]
    this_ti = context["ti"]
    others = [
        ti for ti in dag_run.get_task_instances() if ti.task_id != this_ti.task_id
    ]
    metrics = [_metric_for(ti, reader=this_ti) for ti in others]

    settings = get_settings()
    conn = db.connect(settings)
    try:
        _ensure_run_row(conn, dag_run, context.get("params"), settings.source_mode)
        store.record_task_metrics(conn, metrics)
        conn.commit()
    finally:
        conn.close()

    failed = sorted(
        ti.task_id if ti.map_index < 0 else f"{ti.task_id}[{ti.map_index}]"
        for ti in others
        if ti.state in _FAILED_STATES
    )
    if failed:
        raise AirflowException("the run has failed tasks: " + ", ".join(failed))


def _metric_for(ti, *, reader) -> store.TaskMetric:
    """Join Airflow's record of a task instance with the counts it published."""
    counts = _pull(reader, ti, METRICS_KEY) or {}
    return store.TaskMetric(
        dag_id=ti.dag_id,
        run_id=ti.run_id,
        task_id=ti.task_id,
        map_index=ti.map_index,
        try_number=ti.try_number,
        state=str(ti.state) if ti.state is not None else None,
        started_at=ti.start_date,
        ended_at=ti.end_date,
        duration_s=_duration(ti.start_date, ti.end_date),
        rows_in=counts.get("rows_in"),
        rows_out=counts.get("rows_out"),
        api_calls=counts.get("api_calls"),
        error=_pull(reader, ti, ERROR_KEY),
    )


def _pull(reader, ti, key: str) -> Any:
    # A scalar map_indexes returns that one task instance's value. Leaving it
    # out for a mapped task would return a list across all of its copies.
    return reader.xcom_pull(task_ids=ti.task_id, key=key, map_indexes=ti.map_index)


def _duration(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds(), 3)


def _ensure_run_row(conn, dag_run, params, source_mode: str) -> None:
    """Make sure the run has a row, even if ``start_run`` never wrote one.

    That happens when ``start_run`` itself fails, for example on dates that do
    not make sense. The row is then created without a window.
    """
    store.open_run(
        conn,
        dag_id=dag_run.dag_id,
        run_id=dag_run.run_id,
        run_type=run_window.run_type_for(params),
        window_start=None,
        window_end=None,
        logical_date=_logical_date(dag_run),
        source_mode=source_mode,
        started_at=dag_run.start_date or datetime.now(timezone.utc),
    )


# --------------------------------------------------------------------------
# DAG-level callback
# --------------------------------------------------------------------------


def on_dag_run_success(context: Mapping[str, Any]) -> None:
    """DAG-level success callback."""
    _close_run(context, store.SUCCESS)


def on_dag_run_failure(context: Mapping[str, Any]) -> None:
    """DAG-level failure callback."""
    _close_run(context, store.FAILED)


def _close_run(context: Mapping[str, Any], status: str) -> None:
    """Close the run: add the row for ``finish_run`` and the final status.

    ``finish_run`` cannot record its own end time while it is still running,
    and a task cannot know the state Airflow finally gives the run.

    The status comes from which callback Airflow fired, not from the DagRun
    object in the context: that object can be read before the new state is
    saved and still say "running".

    Airflow logs an exception raised here but does not act on it, so the tests
    check the rows this writes rather than relying on the callback to fail
    loudly.
    """
    dag_run = context["dag_run"]
    settings = get_settings()
    params = context.get("params") or getattr(dag_run, "conf", None)

    finish_ti = dag_run.get_task_instance(FINISH_TASK_ID, map_index=-1)
    ended_at = dag_run.end_date or datetime.now(timezone.utc)

    conn = db.connect(settings)
    try:
        _ensure_run_row(conn, dag_run, params, settings.source_mode)
        if finish_ti is not None:
            store.record_task_metrics(conn, [_metric_for(finish_ti, reader=finish_ti)])
        store.close_run(
            conn,
            dag_id=dag_run.dag_id,
            run_id=dag_run.run_id,
            status=status,
            ended_at=ended_at,
            duration_s=_duration(dag_run.start_date, ended_at),
        )
        conn.commit()
    finally:
        conn.close()
    log.info("run %s closed as %s", dag_run.run_id, status)
