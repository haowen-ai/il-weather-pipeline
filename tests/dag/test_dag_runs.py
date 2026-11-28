"""Whole DAG runs, executed in-process with ``dag.test()``.

These use Airflow's real scheduling logic (mapping, trigger rules,
upstream_failed, DAG callbacks) but no executor, so they do not show how the
scheduler delivers callbacks or limits concurrency. That is checked against
the running stack.
"""

from datetime import date, timedelta

import pendulum
import pytest

from conftest import fetch_all
from weather_pipeline import tasks as steps

DAG_ID = "illinois_weather"
_run_counter = 0

# Kept so a test can put the real checks back after the fixture replaces them.
_real_run_quality_checks = steps.run_quality_checks


@pytest.fixture
def run_dag(airflow_db, weather_db, monkeypatch):
    """Run the DAG once and return (DagRun, connection to weather_test).

    These tests are about orchestration, and their runs load no weather data,
    so the quality checks would rightly fail every one of them. The fixture
    replaces the checks with a no-op; ``tests/test_quality.py`` covers the
    checks themselves, and the last test below runs them inside the DAG.
    """
    monkeypatch.setattr(steps, "run_quality_checks", lambda ctx: steps.StepResult())
    from airflow.models import DagBag
    from airflow.models.mappedoperator import MappedOperator

    def _run(conf=None):
        global _run_counter
        _run_counter += 1
        dagbag = DagBag(include_examples=False)
        assert dagbag.import_errors == {}
        dag = dagbag.get_dag(DAG_ID)
        for task in dag.tasks:
            # No waiting on retries in tests.
            if isinstance(task, MappedOperator):
                task.partial_kwargs["retries"] = 0
            else:
                task.retries = 0
        dag.sync_to_db()
        # A distinct logical date per call keeps the runs apart.
        logical_date = pendulum.datetime(2026, 11, 1, tz="UTC").add(hours=_run_counter)
        dag_run = dag.test(execution_date=logical_date, run_conf=conf)
        return dag_run

    return _run


def _run_row(conn, run_id):
    rows = fetch_all(
        conn,
        "SELECT run_type, window_start, window_end, status, ended_at, duration_s, "
        "source_mode FROM ops.pipeline_runs WHERE run_id = %s",
        (run_id,),
    )
    assert len(rows) == 1
    return rows[0]


def _task_states(conn, run_id):
    return {
        (task_id, map_index): state
        for task_id, map_index, state in fetch_all(
            conn,
            "SELECT task_id, map_index, state FROM ops.task_metrics WHERE run_id = %s",
            (run_id,),
        )
    }


def test_run_without_parameters_is_scheduled_over_14_days(run_dag, weather_db):
    dag_run = run_dag()
    assert str(dag_run.state) == "success"

    run_type, start, end, status, ended_at, duration_s, source_mode = _run_row(
        weather_db, dag_run.run_id
    )
    assert run_type == "scheduled"
    assert end - start == timedelta(days=14)
    assert status == "success"
    assert ended_at is not None and duration_s is not None
    assert source_mode == "api"

    states = _task_states(weather_db, dag_run.run_id)
    # Six unmapped tasks, plus one extract_archive per city.
    assert {key for key in states if key[0] == "extract_archive"} == {
        ("extract_archive", i) for i in range(10)
    }
    assert len(states) == 16
    assert set(states.values()) == {"success"}
    # finish_run's own row is added by the DAG callback.
    assert states[("finish_run", -1)] == "success"


def test_run_with_start_date_is_a_backfill_over_the_given_dates(run_dag, weather_db):
    dag_run = run_dag({"start_date": "2023-01-01", "end_date": "2023-12-31"})
    assert str(dag_run.state) == "success"

    run_type, start, end, status, *_ = _run_row(weather_db, dag_run.run_id)
    assert (run_type, start, end, status) == (
        "backfill",
        date(2023, 1, 1),
        date(2023, 12, 31),
        "success",
    )


def test_failed_step_fails_the_run_and_is_recorded(run_dag, weather_db, monkeypatch):
    def broken(ctx):
        raise RuntimeError("staging load failed")

    monkeypatch.setattr(steps, "transform", broken)
    dag_run = run_dag()
    assert str(dag_run.state) == "failed"

    states = _task_states(weather_db, dag_run.run_id)
    assert states[("transform", -1)] == "failed"
    assert states[("run_quality_checks", -1)] == "upstream_failed"
    assert states[("extract_forecast", -1)] == "success"
    # finish_run still ran, wrote the rows above, then failed the run.
    assert states[("finish_run", -1)] == "failed"

    error = fetch_all(
        weather_db,
        "SELECT error FROM ops.task_metrics WHERE run_id = %s AND task_id = 'transform'",
        (dag_run.run_id,),
    )[0][0]
    assert error == "RuntimeError: staging load failed"
    assert _run_row(weather_db, dag_run.run_id)[3] == "failed"


def test_failure_before_mapping_records_the_unexpanded_task(
    run_dag, weather_db, monkeypatch
):
    def broken(ctx):
        raise RuntimeError("geocoding failed")

    monkeypatch.setattr(steps, "sync_locations", broken)
    dag_run = run_dag()
    assert str(dag_run.state) == "failed"

    states = _task_states(weather_db, dag_run.run_id)
    assert states[("sync_locations", -1)] == "failed"
    # Never expanded into cities: one row, not ten.
    assert states[("extract_archive", -1)] == "upstream_failed"
    assert not any(key[0] == "extract_archive" and key[1] >= 0 for key in states)
    assert _run_row(weather_db, dag_run.run_id)[3] == "failed"


def test_unusable_dates_fail_the_first_task_and_the_run_is_still_recorded(
    run_dag, weather_db
):
    dag_run = run_dag({"start_date": "2023-12-31", "end_date": "2023-01-01"})
    assert str(dag_run.state) == "failed"

    run_type, start, end, status, *_ = _run_row(weather_db, dag_run.run_id)
    assert (run_type, start, end, status) == ("backfill", None, None, "failed")

    states = _task_states(weather_db, dag_run.run_id)
    assert states[("start_run", -1)] == "failed"
    error = fetch_all(
        weather_db,
        "SELECT error FROM ops.task_metrics WHERE run_id = %s AND task_id = 'start_run'",
        (dag_run.run_id,),
    )[0][0]
    assert error.startswith("InvalidWindow")


def test_blocking_quality_failure_fails_the_run_and_keeps_the_results(
    run_dag, weather_db, monkeypatch
):
    # The real checks, with ingestion stubbed so nothing is loaded: every
    # configured city is then missing from the window.
    monkeypatch.setattr(steps, "run_quality_checks", _real_run_quality_checks)
    monkeypatch.setattr(
        steps,
        "sync_locations",
        lambda ctx: steps.LocationSyncResult(
            locations=[{"location_id": None, "name": "Chicago",
                        "admin1": "Illinois", "country_code": "US"}]
        ),
    )
    monkeypatch.setattr(steps, "extract_archive", lambda ctx, location: steps.StepResult())
    monkeypatch.setattr(steps, "extract_forecast", lambda ctx, locations: steps.StepResult())

    dag_run = run_dag()
    assert str(dag_run.state) == "failed"

    states = _task_states(weather_db, dag_run.run_id)
    assert states[("transform", -1)] == "success"
    assert states[("run_quality_checks", -1)] == "failed"
    assert states[("finish_run", -1)] == "failed"
    assert _run_row(weather_db, dag_run.run_id)[3] == "failed"

    # The results were committed before the step raised.
    results = dict(fetch_all(
        weather_db,
        "SELECT check_name, passed FROM ops.dq_results WHERE run_id = %s",
        (dag_run.run_id,),
    ))
    assert results["all_cities_present"] is False
    error = fetch_all(
        weather_db,
        "SELECT error FROM ops.task_metrics "
        "WHERE run_id = %s AND task_id = 'run_quality_checks'",
        (dag_run.run_id,),
    )[0][0]
    assert error.startswith("QualityCheckFailed")
