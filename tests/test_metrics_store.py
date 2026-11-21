from datetime import date, datetime, timedelta, timezone

from conftest import fetch_all
from weather_pipeline.metrics import store

T0 = datetime(2026, 11, 21, 6, 0, tzinfo=timezone.utc)


def _open(conn, **overrides):
    values = dict(
        dag_id="illinois_weather",
        run_id="run-1",
        run_type="scheduled",
        window_start=date(2026, 11, 7),
        window_end=date(2026, 11, 21),
        logical_date=T0,
        source_mode="api",
        started_at=T0,
    )
    values.update(overrides)
    return store.open_run(conn, **values)


def test_open_run_keeps_the_first_window_on_a_retry(weather_db):
    first = _open(weather_db)
    again = _open(
        weather_db,
        window_start=date(2026, 11, 8),
        window_end=date(2026, 11, 22),
        started_at=T0 + timedelta(hours=1),
    )
    assert again == first
    assert again.window_start == date(2026, 11, 7)
    assert fetch_all(weather_db, "SELECT count(*), min(status) FROM ops.pipeline_runs") == [
        (1, "running")
    ]


def test_task_metrics_are_replaced_not_duplicated(weather_db):
    _open(weather_db)
    metric = store.TaskMetric(
        dag_id="illinois_weather",
        run_id="run-1",
        task_id="extract_archive",
        map_index=3,
        try_number=1,
        state="failed",
        error="TimeoutError: slow",
    )
    assert store.record_task_metrics(weather_db, [metric]) == 1

    retried = store.TaskMetric(
        dag_id="illinois_weather",
        run_id="run-1",
        task_id="extract_archive",
        map_index=3,
        try_number=2,
        state="success",
        started_at=T0,
        ended_at=T0 + timedelta(seconds=12.5),
        duration_s=12.5,
        rows_out=336,
        api_calls=1,
    )
    store.record_task_metrics(weather_db, [retried])

    rows = fetch_all(
        weather_db,
        "SELECT map_index, try_number, state, rows_out, api_calls, error, duration_s "
        "FROM ops.task_metrics",
    )
    assert len(rows) == 1
    assert rows[0][:6] == (3, 2, "success", 336, 1, None)
    assert float(rows[0][6]) == 12.5


def test_mapped_copies_of_one_task_are_separate_rows(weather_db):
    _open(weather_db)
    store.record_task_metrics(
        weather_db,
        [
            store.TaskMetric("illinois_weather", "run-1", "extract_archive", i, state="success")
            for i in range(10)
        ],
    )
    assert fetch_all(weather_db, "SELECT count(*) FROM ops.task_metrics") == [(10,)]


def test_close_run_writes_the_final_status(weather_db):
    _open(weather_db)
    store.close_run(
        weather_db,
        dag_id="illinois_weather",
        run_id="run-1",
        status=store.FAILED,
        ended_at=T0 + timedelta(seconds=90),
        duration_s=90.0,
    )
    rows = fetch_all(
        weather_db, "SELECT status, ended_at, duration_s FROM ops.pipeline_runs"
    )
    assert rows[0][0] == "failed"
    assert rows[0][1] == T0 + timedelta(seconds=90)
    assert float(rows[0][2]) == 90.0


def test_record_task_metrics_accepts_an_empty_list(weather_db):
    assert store.record_task_metrics(weather_db, []) == 0
