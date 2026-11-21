"""Command-line entry point: ``python -m weather_pipeline.cli <command>``.

Each area adds its own commands here (ingestion, transform, quality checks), so
every pipeline step can be run and debugged without Airflow.
"""

from __future__ import annotations

import argparse
import logging
import sys

from weather_pipeline import db
from weather_pipeline.config import PIPELINE_DATABASES, get_settings


def _apply_schema(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.all:
        databases = list(PIPELINE_DATABASES)
    else:
        databases = [args.database or settings.database]

    for database in databases:
        conn = db.connect(settings, database=database)
        try:
            applied = db.apply_schema(conn, settings.ddl_dir)
        finally:
            conn.close()
        summary = ", ".join(applied) if applied else "nothing new"
        print(f"{database}: {summary}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="weather_pipeline")
    commands = parser.add_subparsers(dest="command", required=True)

    schema = commands.add_parser(
        "apply-schema", help="apply the unapplied files in sql/ddl/"
    )
    target = schema.add_mutually_exclusive_group()
    target.add_argument(
        "--all", action="store_true", help="every pipeline database (live and sample)"
    )
    target.add_argument("--database", help="one database by name")
    schema.set_defaults(func=_apply_schema)

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
