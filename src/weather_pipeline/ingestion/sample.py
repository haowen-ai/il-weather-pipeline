"""Sample mode: replay saved API responses instead of calling Open-Meteo.

`data/sample/` holds one geocoding, one archive, and one forecast response per
city, plus `manifest.json`, which lists them and states:

- `as_of`: when the sample was taken. `tasks.resolve_clock` uses it as "now".
- `window_start`, `window_end`: the archive dates the sample covers. A run's
  window is cut down to these dates (`run_window.resolve_window`).

`SampleClient` has the same `get_json(url, params)` as `HttpClient`, so
geocoding, archive, and forecast code runs unchanged in both modes. An archive
request for part of the sample window gets just those days, as the API would
return them. Each response carries its original `fetched_at`, so the
provisional/final rule treats a sample replayed years later as it did when the
sample was taken.

Rebuild the sample (needs network; overwrites data/sample/):

    python -m weather_pipeline.ingestion.sample --start 2026-10-26
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import requests

from weather_pipeline.ingestion import archive, forecast, geocoding
from weather_pipeline.ingestion.http import ApiResponse, HttpClient, HttpConfig

log = logging.getLogger(__name__)

MANIFEST = "manifest.json"
COORD_TOLERANCE = 1e-6


class SampleError(RuntimeError):
    """A request has no matching saved response, or the sample is malformed."""


def _slug(location: dict[str, Any]) -> str:
    return re.sub(r"[^a-z0-9]+", "_", geocoding.location_key(location).lower()).strip("_")


def _parse_ts(value: str) -> datetime:
    ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _request_url(url: str, params: dict[str, Any] | None) -> str:
    return requests.Request("GET", url, params=params).prepare().url


# --------------------------------------------------------------------------
# Replay
# --------------------------------------------------------------------------


class SampleClient:
    """Answers geocoding, archive, and forecast requests from `data/sample/`."""

    def __init__(self, sample_dir: Path):
        self._dir = Path(sample_dir)
        path = self._dir / MANIFEST
        if not path.exists():
            raise SampleError(f"No sample manifest at {path}")
        self.manifest = json.loads(path.read_text(encoding="utf-8"))
        self._entries: list[dict[str, Any]] = self.manifest.get("responses", [])
        self.call_count = 0  # no network calls are ever made

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> ApiResponse:
        params = params or {}
        if url == geocoding.GEOCODING_URL:
            entry = self._find_geocoding(params)
            payload = self._load(entry)
        elif url == archive.ARCHIVE_URL:
            entry = self._find_by_coords("archive", params)
            payload = _slice_archive(self._load(entry), entry, params)
        elif url == forecast.FORECAST_URL:
            entry = self._find_by_coords("forecast", params)
            payload = self._load(entry)
        else:
            raise SampleError(f"Sample mode has no responses for {url}")
        return ApiResponse(
            url=_request_url(url, params),
            payload=payload,
            fetched_at=_parse_ts(entry["fetched_at"]),
        )

    def _find_geocoding(self, params: dict[str, Any]) -> dict[str, Any]:
        name = str(params.get("name", "")).strip().casefold()
        for entry in self._entries:
            if entry["source"] == "geocoding" and entry["name"].casefold() == name:
                return entry
        raise SampleError(f"No saved geocoding response for {params.get('name')!r}")

    def _find_by_coords(self, source: str, params: dict[str, Any]) -> dict[str, Any]:
        lat, lon = float(params["latitude"]), float(params["longitude"])
        for entry in self._entries:
            if (
                entry["source"] == source
                and abs(entry["latitude"] - lat) < COORD_TOLERANCE
                and abs(entry["longitude"] - lon) < COORD_TOLERANCE
            ):
                return entry
        raise SampleError(f"No saved {source} response for latitude {lat}, longitude {lon}")

    def _load(self, entry: dict[str, Any]) -> dict[str, Any]:
        return json.loads((self._dir / entry["file"]).read_text(encoding="utf-8"))


def _slice_archive(
    payload: dict[str, Any], entry: dict[str, Any], params: dict[str, Any]
) -> dict[str, Any]:
    """Return the requested dates and variables of a saved archive response."""
    start = date.fromisoformat(params["start_date"])
    end = date.fromisoformat(params["end_date"])
    saved_start = date.fromisoformat(entry["start_date"])
    saved_end = date.fromisoformat(entry["end_date"])
    if start < saved_start or end > saved_end:
        raise SampleError(
            f"Archive request {start} to {end} is outside the sample, "
            f"which covers {saved_start} to {saved_end}"
        )

    hourly = payload["hourly"]
    variables = [v for v in str(params.get("hourly", "")).split(",") if v]
    missing = [v for v in variables if v not in hourly]
    if missing:
        raise SampleError(f"Sample archive response lacks variables: {', '.join(missing)}")

    keep = [i for i, t in enumerate(hourly["time"]) if start <= date.fromisoformat(t[:10]) <= end]
    sliced = {"time": [hourly["time"][i] for i in keep]}
    for v in variables:
        sliced[v] = [hourly[v][i] for i in keep]

    out = dict(payload)
    out["hourly"] = sliced
    if "hourly_units" in payload:
        out["hourly_units"] = {
            k: u for k, u in payload["hourly_units"].items() if k == "time" or k in variables
        }
    return out


# --------------------------------------------------------------------------
# Choosing a client
# --------------------------------------------------------------------------


def make_client(source_mode: str, sample_dir: Path, http_config: dict[str, Any] | None):
    """`HttpClient` for `api` mode, `SampleClient` for `sample` mode."""
    if source_mode == "sample":
        return SampleClient(sample_dir)
    if source_mode == "api":
        return HttpClient(HttpConfig.from_dict(http_config))
    raise ValueError(f"Unknown source mode {source_mode!r}")


# --------------------------------------------------------------------------
# Building the sample
# --------------------------------------------------------------------------


def build_sample(
    client: HttpClient,
    sample_dir: Path,
    locations: Sequence[dict[str, Any]],
    *,
    start: date,
    variables: Sequence[str],
    model: str,
    forecast_days: int,
) -> dict[str, Any]:
    """Fetch every city's responses from `start` to today and write the sample."""
    sample_dir = Path(sample_dir)
    entries: list[dict[str, Any]] = []
    archive_fetch_times: list[datetime] = []
    end = datetime.now(timezone.utc).date()

    def save(source: str, location: dict[str, Any], resp: ApiResponse, **extra: Any) -> None:
        rel = f"{source}/{_slug(location)}.json"
        path = sample_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(resp.payload), encoding="utf-8")
        entries.append({
            "source": source,
            "location": geocoding.location_key(location),
            "file": rel,
            "request_url": resp.url,
            "fetched_at": _iso(resp.fetched_at),
            **extra,
        })

    for location in locations:
        geo, geo_resp = geocoding.geocode(client, location)
        save("geocoding", location, geo_resp, name=location["name"])
        coords = {"latitude": geo.latitude, "longitude": geo.longitude}
        located = {**location, **coords}

        params = archive.build_params(located, start, end, variables, model)
        arc_resp = client.get_json(archive.ARCHIVE_URL, params=params)
        archive.validate_payload(arc_resp.payload, variables, start, end)
        save("archive", location, arc_resp, **coords,
             start_date=start.isoformat(), end_date=end.isoformat())
        archive_fetch_times.append(arc_resp.fetched_at)

        fc = forecast.fetch_forecast(client, located, days=forecast_days, variables=variables)
        save("forecast", location, fc.response, **coords,
             start_date=fc.start_date.isoformat(), end_date=fc.end_date.isoformat())
        log.info("Saved sample for %s", location["name"])

    manifest = {
        "description": (
            "Saved Open-Meteo responses for sample mode. Rebuild with "
            "`python -m weather_pipeline.ingestion.sample`. Data by Open-Meteo.com, CC BY 4.0."
        ),
        "as_of": _iso(max(archive_fetch_times)),
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "responses": entries,
    }
    (sample_dir / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _main() -> None:
    import yaml

    from weather_pipeline.config import get_settings, load_pipeline_config

    parser = argparse.ArgumentParser(description="Rebuild data/sample/ from the live API.")
    parser.add_argument("--start", required=True, type=date.fromisoformat,
                        help="first archive date, e.g. 2026-10-26")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    cfg = load_pipeline_config(settings)
    path = settings.config_dir / "locations.yaml"
    locations = yaml.safe_load(path.read_text(encoding="utf-8"))["locations"]
    client = HttpClient(HttpConfig.from_dict(cfg.get("http")))
    manifest = build_sample(
        client, settings.sample_dir, locations,
        start=args.start,
        variables=cfg["variables"],
        model=cfg["archive"]["model"],
        forecast_days=cfg["daily"]["forecast_days"],
    )
    print(f"Wrote {len(manifest['responses'])} responses to {settings.sample_dir}, "
          f"as_of {manifest['as_of']}, {client.call_count} HTTP calls")


if __name__ == "__main__":
    _main()
