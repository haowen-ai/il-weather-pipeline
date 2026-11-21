import psycopg2
import pytest

from conftest import fetch_all
from weather_pipeline import db


def test_first_run_applies_every_file_and_second_run_applies_none(empty_db, settings):
    expected = sorted(p.name for p in settings.ddl_dir.glob("*.sql"))
    assert expected, "sql/ddl/ has no files"

    assert db.apply_schema(empty_db, settings.ddl_dir) == expected
    assert db.apply_schema(empty_db, settings.ddl_dir) == []

    recorded = [r[0] for r in fetch_all(
        empty_db, "SELECT filename FROM public.schema_migrations ORDER BY filename"
    )]
    assert recorded == expected


def test_schemas_and_ops_tables_exist(weather_db):
    schemas = {r[0] for r in fetch_all(
        weather_db, "SELECT schema_name FROM information_schema.schemata"
    )}
    assert {"core", "raw", "staging", "mart", "ops"} <= schemas

    tables = {r[0] for r in fetch_all(
        weather_db,
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'ops'",
    )}
    assert {"pipeline_runs", "task_metrics", "dq_results"} <= tables


def test_an_edited_file_is_refused(empty_db, tmp_path):
    ddl = tmp_path / "ddl"
    ddl.mkdir()
    first = ddl / "001_one.sql"
    first.write_text("CREATE SCHEMA core;")
    assert db.apply_schema(empty_db, ddl) == ["001_one.sql"]

    first.write_text("CREATE SCHEMA core; -- edited")
    with pytest.raises(db.SchemaError):
        db.apply_schema(empty_db, ddl)


def test_a_failing_file_leaves_earlier_files_applied(empty_db, tmp_path):
    ddl = tmp_path / "ddl"
    ddl.mkdir()
    (ddl / "001_ok.sql").write_text("CREATE SCHEMA core;")
    (ddl / "002_bad.sql").write_text("CREATE SCHEMA raw; SELECT no_such_function();")

    with pytest.raises(psycopg2.Error):
        db.apply_schema(empty_db, ddl)

    recorded = [r[0] for r in fetch_all(
        empty_db, "SELECT filename FROM public.schema_migrations"
    )]
    assert recorded == ["001_ok.sql"]
    # The failed file was rolled back as a whole.
    schemas = {r[0] for r in fetch_all(
        empty_db, "SELECT schema_name FROM information_schema.schemata"
    )}
    assert "core" in schemas and "raw" not in schemas


def test_reader_role_can_read_but_not_write(weather_db, settings):
    reader = db.connect(settings, read_only=True)
    try:
        assert fetch_all(reader, "SELECT count(*) FROM ops.pipeline_runs") == [(0,)]
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            with reader.cursor() as cur:
                cur.execute(
                    "INSERT INTO ops.dq_results (run_id, check_name, severity, passed) "
                    "VALUES ('r', 'c', 'warning', true)"
                )
        reader.rollback()
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            with reader.cursor() as cur:
                cur.execute("CREATE TABLE raw.should_not_exist (id int)")
    finally:
        reader.close()
