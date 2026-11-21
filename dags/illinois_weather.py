"""The pipeline's one DAG: daily load and historical backfill.

A scheduled run re-reads the last 14 days. A run triggered by hand with
``start_date`` (and optionally ``end_date``) is a backfill over those dates:

    airflow dags trigger illinois_weather --conf '{"start_date": "2021-01-01"}'

The work is done by ``weather_pipeline.tasks``; this file only decides order,
retries and concurrency. See section 7 of docs/TECHNICAL_DESIGN.md.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.models.param import Param
from airflow.operators.python import get_current_context
from airflow.utils.trigger_rule import TriggerRule

from weather_pipeline import tasks as steps
from weather_pipeline.metrics import airflow_adapter as metrics

DAG_ID = "illinois_weather"


@dag(
    dag_id=DAG_ID,
    description="Hourly weather for ten Illinois cities: Open-Meteo to PostgreSQL.",
    schedule="@daily",
    # When scheduling begins. Not the start of the data: history is loaded by a
    # backfill run, and catchup is off so no past runs are created.
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    # One run at a time: a backfill triggered during the daily run waits.
    max_active_runs=1,
    is_paused_upon_creation=False,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
    params={
        "start_date": Param(
            None,
            type=["null", "string"],
            format="date",
            description="First day to load (YYYY-MM-DD). Leave empty for an "
            "ordinary run over the last 14 days.",
        ),
        "end_date": Param(
            None,
            type=["null", "string"],
            format="date",
            description="Last day to load (YYYY-MM-DD). Defaults to today. "
            "Only used together with start_date.",
        ),
    },
    on_success_callback=metrics.on_dag_run_complete,
    on_failure_callback=metrics.on_dag_run_complete,
    tags=["weather"],
)
def illinois_weather():
    @task
    def start_run() -> dict:
        return metrics.start_run(get_current_context())

    @task
    def sync_locations(run: dict) -> list[dict]:
        result = metrics.call_step(
            get_current_context(),
            steps.sync_locations,
            steps.RunContext.from_dict(run),
        )
        # The return value is what extract_archive is mapped over.
        return result.locations

    # One copy per city, at most two running at a time (request pacing).
    @task(max_active_tis_per_dagrun=2)
    def extract_archive(run: dict, location: dict) -> None:
        metrics.call_step(
            get_current_context(),
            steps.extract_archive,
            steps.RunContext.from_dict(run),
            location,
        )

    @task
    def extract_forecast(run: dict, locations: list[dict]) -> None:
        metrics.call_step(
            get_current_context(),
            steps.extract_forecast,
            steps.RunContext.from_dict(run),
            locations,
        )

    @task
    def transform(run: dict) -> None:
        metrics.call_step(
            get_current_context(), steps.transform, steps.RunContext.from_dict(run)
        )

    @task
    def run_quality_checks(run: dict) -> None:
        metrics.call_step(
            get_current_context(),
            steps.run_quality_checks,
            steps.RunContext.from_dict(run),
        )

    # Runs whatever happened upstream, and is not retried: it only reports.
    @task(trigger_rule=TriggerRule.ALL_DONE, retries=0)
    def finish_run() -> None:
        metrics.finish_run(get_current_context())

    run = start_run()
    locations = sync_locations(run)
    archive = extract_archive.partial(run=run).expand(location=locations)
    forecast = extract_forecast(run, locations)
    transformed = transform(run)
    checked = run_quality_checks(run)
    done = finish_run()

    archive >> forecast >> transformed >> checked

    # finish_run is directly downstream of every task. all_done only looks at
    # direct upstream tasks, so without these edges it could start while some
    # cities were still being fetched.
    [run, locations, archive, forecast, transformed, checked] >> done


illinois_weather()
