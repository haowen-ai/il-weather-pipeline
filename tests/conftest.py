"""Shared test setup.

The tests run inside the Airflow image (``make test``) and use two databases:

* ``weather_test`` on the Compose PostgreSQL server, for the pipeline tables.
  It is emptied before each test that asks for the ``weather_db`` fixture.
* a throwaway SQLite file for Airflow's own metadata, so a test run never
  touches the metadata of the real stack.

The environment is set here, before anything imports Airflow.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_AIRFLOW_HOME = Path(tempfile.mkdtemp(prefix="airflow-test-"))
_PROJECT_ROOT = Path(__file__).resolve().parents[1]

os.environ["AIRFLOW_HOME"] = str(_AIRFLOW_HOME)
os.environ["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] = f"sqlite:///{_AIRFLOW_HOME}/airflow.db"
os.environ["AIRFLOW__CORE__EXECUTOR"] = "SequentialExecutor"
os.environ["AIRFLOW__CORE__LOAD_EXAMPLES"] = "false"
os.environ["AIRFLOW__CORE__DAGS_FOLDER"] = str(_PROJECT_ROOT / "dags")
os.environ["AIRFLOW__LOGGING__BASE_LOG_FOLDER"] = str(_AIRFLOW_HOME / "logs")
os.environ["WEATHER_DB_NAME"] = "weather_test"
os.environ["WEATHER_SOURCE"] = "api"
os.environ["WEATHER_PROJECT_ROOT"] = str(_PROJECT_ROOT)

import pytest  # noqa: E402

from weather_pipeline import db  # noqa: E402
from weather_pipeline.config import get_settings  # noqa: E402

PIPELINE_SCHEMAS = ("core", "raw", "staging", "mart", "ops")


def reset_database(conn) -> None:
    """Drop everything the schema files create."""
    with conn.cursor() as cur:
        for schema in PIPELINE_SCHEMAS:
            cur.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        cur.execute("DROP TABLE IF EXISTS public.schema_migrations")
    conn.commit()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def empty_db(settings):
    """A connection to ``weather_test`` with no pipeline schemas."""
    assert settings.database == "weather_test", "tests must not touch live data"
    conn = db.connect(settings)
    reset_database(conn)
    yield conn
    conn.rollback()
    conn.close()


@pytest.fixture
def weather_db(empty_db, settings):
    """A connection to ``weather_test`` with the schema freshly applied."""
    db.apply_schema(empty_db, settings.ddl_dir)
    return empty_db


@pytest.fixture(scope="session")
def airflow_db():
    """Create Airflow's metadata tables in the throwaway SQLite file."""
    from airflow import settings as airflow_settings
    from airflow.utils import db as airflow_db_utils

    url = str(airflow_settings.engine.url)
    assert url.startswith("sqlite"), f"refusing to reset a non-test database: {url}"
    airflow_db_utils.resetdb()


def fetch_all(conn, sql: str, params: tuple = ()) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()
