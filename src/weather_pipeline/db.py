"""Database connections and the schema runner.

The runner applies the numbered files in ``sql/ddl/`` in name order and records
each one in ``public.schema_migrations``. A file that has been applied is
skipped on later runs, so starting the stack against an existing database does
nothing. An applied file must never be edited: add a new numbered file instead.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from weather_pipeline.config import APP_ROLE, READER_ROLE, Settings, get_settings

log = logging.getLogger(__name__)

_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    filename   text        PRIMARY KEY,
    checksum   text        NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""

# Any constant works; it only has to be the same for every schema runner.
_SCHEMA_LOCK_KEY = 4_020_260_101


class SchemaError(RuntimeError):
    """An applied schema file no longer matches what is on disk."""


def connect(
    settings: Settings | None = None,
    *,
    database: str | None = None,
    read_only: bool = False,
):
    """Open a psycopg2 connection to a pipeline database.

    ``read_only=True`` connects as ``weather_reader``; otherwise as
    ``weather_app``. The caller commits and closes.
    """
    import psycopg2

    settings = settings or get_settings()
    return psycopg2.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=database or settings.database,
        user=READER_ROLE if read_only else APP_ROLE,
        password=settings.reader_password if read_only else settings.app_password,
        connect_timeout=10,
        application_name="weather_pipeline",
    )


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def apply_schema(conn, ddl_dir: Path) -> list[str]:
    """Apply every unapplied ``*.sql`` file in ``ddl_dir``; return their names.

    Each file and its bookkeeping row are committed together, so a failure
    leaves the database at the last file that fully succeeded.
    """
    files = sorted(Path(ddl_dir).glob("*.sql"))
    applied_now: list[str] = []

    with conn.cursor() as cur:
        # Held until this connection closes: two runners never interleave.
        cur.execute("SELECT pg_advisory_lock(%s)", (_SCHEMA_LOCK_KEY,))
        cur.execute(_MIGRATIONS_TABLE)
    conn.commit()

    try:
        for path in files:
            sql = path.read_text(encoding="utf-8")
            checksum = _checksum(sql)
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT checksum FROM public.schema_migrations WHERE filename = %s",
                    (path.name,),
                )
                row = cur.fetchone()
                if row is not None:
                    if row[0] != checksum:
                        raise SchemaError(
                            f"{path.name} was already applied and has since been "
                            "edited. Restore it and put the change in a new "
                            "numbered file."
                        )
                    continue
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO public.schema_migrations (filename, checksum) "
                    "VALUES (%s, %s)",
                    (path.name, checksum),
                )
            conn.commit()
            applied_now.append(path.name)
            log.info("applied %s", path.name)
    except Exception:
        conn.rollback()
        raise
    finally:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_unlock(%s)", (_SCHEMA_LOCK_KEY,))
        conn.commit()

    return applied_now
