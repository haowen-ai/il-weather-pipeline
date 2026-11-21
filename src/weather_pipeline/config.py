"""Settings that differ between machines, and the YAML pipeline configuration.

Environment variables (set by Docker Compose from ``.env``):

``WEATHER_SOURCE``            ``api`` or ``sample``
``WEATHER_DB_HOST``/``_PORT`` where PostgreSQL listens
``WEATHER_APP_PASSWORD``      password of the ``weather_app`` role
``WEATHER_READER_PASSWORD``   password of the ``weather_reader`` role
``WEATHER_PROJECT_ROOT``      repository root (``sql/``, ``config/``, ``data/``)
``WEATHER_DB_NAME``           optional; overrides the database chosen by
                              ``WEATHER_SOURCE`` (the tests use it)
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SOURCE_MODES = ("api", "sample")

# One database per source mode, so a sample run can never overwrite live data.
DATABASE_BY_SOURCE = {"api": "weather", "sample": "weather_sample"}
PIPELINE_DATABASES = tuple(DATABASE_BY_SOURCE.values())

APP_ROLE = "weather_app"
READER_ROLE = "weather_reader"

# Initial values from section 4 of the Technical Design. config/pipeline.yaml
# overrides them; they apply on their own until that file exists.
DEFAULT_PIPELINE_CONFIG: dict[str, Any] = {
    "backfill": {"start_date": "2021-01-01"},
    "daily": {"archive_refresh_days": 14, "forecast_days": 7},
}


@dataclass(frozen=True)
class Settings:
    source_mode: str
    db_host: str
    db_port: int
    app_password: str
    reader_password: str
    project_root: Path
    db_name_override: str | None = None

    @property
    def database(self) -> str:
        """The pipeline database for the current source mode."""
        return self.db_name_override or DATABASE_BY_SOURCE[self.source_mode]

    @property
    def ddl_dir(self) -> Path:
        return self.project_root / "sql" / "ddl"

    @property
    def config_dir(self) -> Path:
        return self.project_root / "config"

    @property
    def sample_dir(self) -> Path:
        return self.project_root / "data" / "sample"


def get_settings() -> Settings:
    """Read the settings from the environment. Called at run time, not import."""
    source_mode = os.environ.get("WEATHER_SOURCE", "api").strip().lower()
    if source_mode not in SOURCE_MODES:
        raise ValueError(
            f"WEATHER_SOURCE must be one of {SOURCE_MODES}, got {source_mode!r}"
        )
    default_root = Path(__file__).resolve().parents[2]
    return Settings(
        source_mode=source_mode,
        db_host=os.environ.get("WEATHER_DB_HOST", "localhost"),
        db_port=int(os.environ.get("WEATHER_DB_PORT", "5432")),
        app_password=os.environ.get("WEATHER_APP_PASSWORD", ""),
        reader_password=os.environ.get("WEATHER_READER_PASSWORD", ""),
        project_root=Path(os.environ.get("WEATHER_PROJECT_ROOT", default_root)),
        db_name_override=os.environ.get("WEATHER_DB_NAME") or None,
    )


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load_pipeline_config(settings: Settings | None = None) -> dict[str, Any]:
    """Return ``config/pipeline.yaml`` laid over the documented defaults."""
    settings = settings or get_settings()
    config = copy.deepcopy(DEFAULT_PIPELINE_CONFIG)
    path = settings.config_dir / "pipeline.yaml"
    if path.exists():
        import yaml

        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{path} must contain a mapping at the top level")
        _merge(config, loaded)
    return config
