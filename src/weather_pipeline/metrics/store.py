"""Reads and writes for ``ops.pipeline_runs`` and ``ops.task_metrics``.

Every write is an upsert on the table's key, so repeating one (a retried task,
a callback delivered twice) leaves a single row. Functions take an open
connection and do not commit; the caller decides where the transaction ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable

RUNNING = "running"
SUCCESS = "success"
FAILED = "failed"


@dataclass(frozen=True)
class StoredRun:
    """The fields of a run that are fixed when it first starts."""

    run_type: str
    window_start: date | None
    window_end: date | None
    started_at: datetime


@dataclass(frozen=True)
class TaskMetric:
    dag_id: str
    run_id: str
    task_id: str
    map_index: int = -1
    try_number: int | None = None
    state: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_s: float | None = None
    rows_in: int | None = None
    rows_out: int | None = None
    api_calls: int | None = None
    error: str | None = None


def open_run(
    conn,
    *,
    dag_id: str,
    run_id: str,
    run_type: str,
    window_start: date | None,
    window_end: date | None,
    logical_date: datetime | None,
    source_mode: str,
    started_at: datetime,
) -> StoredRun:
    """Record that a run has started, and return what is stored for it.

    If the row already exists it is left untouched and its values are
    returned. A retried first task therefore keeps the window chosen by the
    first attempt instead of working out a new one from a later clock.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ops.pipeline_runs
                (dag_id, run_id, run_type, window_start, window_end,
                 logical_date, source_mode, started_at, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (dag_id, run_id) DO NOTHING
            """,
            (
                dag_id,
                run_id,
                run_type,
                window_start,
                window_end,
                logical_date,
                source_mode,
                started_at,
                RUNNING,
            ),
        )
        cur.execute(
            """
            SELECT run_type, window_start, window_end, started_at
            FROM ops.pipeline_runs
            WHERE dag_id = %s AND run_id = %s
            """,
            (dag_id, run_id),
        )
        row = cur.fetchone()
    return StoredRun(*row)


def record_task_metrics(conn, metrics: Iterable[TaskMetric]) -> int:
    """Insert or replace one row per task instance; return how many."""
    rows = [
        (
            m.dag_id,
            m.run_id,
            m.task_id,
            m.map_index,
            m.try_number,
            m.state,
            m.started_at,
            m.ended_at,
            m.duration_s,
            m.rows_in,
            m.rows_out,
            m.api_calls,
            m.error,
        )
        for m in metrics
    ]
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO ops.task_metrics
                (dag_id, run_id, task_id, map_index, try_number, state,
                 started_at, ended_at, duration_s, rows_in, rows_out,
                 api_calls, error)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (dag_id, run_id, task_id, map_index) DO UPDATE SET
                try_number = EXCLUDED.try_number,
                state      = EXCLUDED.state,
                started_at = EXCLUDED.started_at,
                ended_at   = EXCLUDED.ended_at,
                duration_s = EXCLUDED.duration_s,
                rows_in    = EXCLUDED.rows_in,
                rows_out   = EXCLUDED.rows_out,
                api_calls  = EXCLUDED.api_calls,
                error      = EXCLUDED.error
            """,
            rows,
        )
    return len(rows)


def close_run(
    conn,
    *,
    dag_id: str,
    run_id: str,
    status: str,
    ended_at: datetime,
    duration_s: float | None,
) -> None:
    """Write a run's final status, end time and duration."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ops.pipeline_runs
            SET status = %s, ended_at = %s, duration_s = %s
            WHERE dag_id = %s AND run_id = %s
            """,
            (status, ended_at, duration_s, dag_id, run_id),
        )
