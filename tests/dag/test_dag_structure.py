"""The DAG parses, and its tasks are wired as section 7 of the design says."""

import pytest

DAG_ID = "illinois_weather"
STEP_TASKS = [
    "start_run",
    "sync_locations",
    "extract_archive",
    "extract_forecast",
    "transform",
    "run_quality_checks",
]


@pytest.fixture(scope="module")
def dag(airflow_db):
    from airflow.models import DagBag

    dagbag = DagBag(include_examples=False)
    assert dagbag.import_errors == {}
    return dagbag.get_dag(DAG_ID)


def test_dag_is_found_with_the_expected_tasks(dag):
    assert dag is not None
    assert sorted(dag.task_ids) == sorted(STEP_TASKS + ["finish_run"])


def test_run_settings(dag):
    assert dag.catchup is False
    assert dag.max_active_runs == 1
    assert dag.is_paused_upon_creation is False
    assert dag.has_on_success_callback and dag.has_on_failure_callback


def test_steps_run_in_the_designed_order(dag):
    order = ["sync_locations", "extract_archive", "extract_forecast",
             "transform", "run_quality_checks"]
    for upstream, downstream in zip(order, order[1:]):
        assert upstream in dag.get_task(downstream).upstream_task_ids
    assert "start_run" in dag.get_task("sync_locations").upstream_task_ids


def test_finish_run_is_directly_downstream_of_every_task(dag):
    finish = dag.get_task("finish_run")
    assert finish.upstream_task_ids == set(STEP_TASKS)
    assert str(finish.trigger_rule) == "all_done"
    assert finish.retries == 0
    assert finish.downstream_task_ids == set()


def _is_mapped(task) -> bool:
    from airflow.models.mappedoperator import MappedOperator

    return isinstance(task, MappedOperator)


def test_archive_extraction_is_mapped_and_limited_to_two_at_a_time(dag):
    archive = dag.get_task("extract_archive")
    assert _is_mapped(archive)
    assert archive.partial_kwargs["max_active_tis_per_dagrun"] == 2


def test_step_tasks_are_retried_twice(dag):
    for task_id in STEP_TASKS:
        task = dag.get_task(task_id)
        retries = task.partial_kwargs["retries"] if _is_mapped(task) else task.retries
        assert retries == 2, task_id
