"""HTTP client for Open-Meteo: timeout, pacing, retry with backoff.

Open-Meteo's free tier allows 600 weighted calls per minute, and the backfill
would exceed that if sent at once. The client therefore waits at least
`min_interval_s` between requests and retries 429 and 5xx responses with
exponential backoff. Other 4xx responses mean the request itself is wrong, so
they fail immediately with the API's error message.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import requests

log = logging.getLogger(__name__)

USER_AGENT = "il-weather-pipeline (course project)"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER_S = 120.0


@dataclass(frozen=True)
class HttpConfig:
    """The `http` section of config/pipeline.yaml. Defaults are the initial
    values in section 4 of the Technical Design."""

    timeout_s: float = 30.0
    max_retries: int = 5
    backoff_s: float = 2.0
    min_interval_s: float = 2.0

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "HttpConfig":
        """Build from `load_pipeline_config()["http"]`; missing keys keep
        their defaults, unknown keys are an error."""
        data = dict(data or {})
        casts = {"timeout_s": float, "max_retries": int, "backoff_s": float, "min_interval_s": float}
        unknown = set(data) - set(casts)
        if unknown:
            raise ValueError(f"Unknown http settings: {', '.join(sorted(unknown))}")
        cfg = cls(**{k: casts[k](v) for k, v in data.items()})
        if cfg.timeout_s <= 0 or cfg.max_retries < 0 or cfg.backoff_s < 0 or cfg.min_interval_s < 0:
            raise ValueError(f"Invalid http settings: {cfg}")
        return cfg


class ApiError(RuntimeError):
    """A request failed and will not be retried, or retries ran out."""

    def __init__(self, message: str, status: int | None = None, url: str | None = None):
        super().__init__(message)
        self.status = status
        self.url = url


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ApiResponse:
    url: str  # full request URL including query string, stored in raw.api_responses
    payload: dict[str, Any]
    # When the API produced this response: now for a live request, the
    # original fetch time for a replayed sample. The provisional/final rule
    # depends on it, so a sample replayed years later behaves as it did then.
    fetched_at: datetime = field(default_factory=_utc_now)


class HttpClient:
    """Paced, retrying JSON GET client.

    One instance should be shared by everything one process fetches, so the
    pacing applies across all requests. `call_count` counts HTTP attempts,
    including retries, for the run metrics.
    """

    def __init__(
        self,
        config: HttpConfig,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._config = config
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", USER_AGENT)
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._last_request_at: float | None = None
        self.call_count = 0

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> ApiResponse:
        max_attempts = self._config.max_retries + 1
        last_error: str = ""

        for attempt in range(1, max_attempts + 1):
            self._wait_for_slot()
            self.call_count += 1
            try:
                resp = self._session.get(url, params=params, timeout=self._config.timeout_s)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                retry_after = None
            else:
                if resp.status_code == 200:
                    return ApiResponse(url=resp.url, payload=self._parse_json(resp))
                reason = _error_reason(resp)
                if resp.status_code not in RETRY_STATUSES:
                    raise ApiError(
                        f"HTTP {resp.status_code} from {resp.url}: {reason}",
                        status=resp.status_code,
                        url=resp.url,
                    )
                last_error = f"HTTP {resp.status_code}: {reason}"
                retry_after = _retry_after_seconds(resp)

            if attempt == max_attempts:
                break
            delay = self._config.backoff_s * 2 ** (attempt - 1)
            if retry_after is not None:
                delay = max(delay, retry_after)
            log.warning(
                "Request to %s failed (%s); attempt %d/%d, retrying in %.1fs",
                url, last_error, attempt, max_attempts, delay,
            )
            self._sleep(delay)

        raise ApiError(f"Giving up on {url} after {max_attempts} attempts: {last_error}", url=url)

    def _wait_for_slot(self) -> None:
        with self._lock:
            now = self._clock()
            if self._last_request_at is not None:
                wait = self._config.min_interval_s - (now - self._last_request_at)
                if wait > 0:
                    self._sleep(wait)
                    now = self._clock()
            self._last_request_at = now

    @staticmethod
    def _parse_json(resp: requests.Response) -> dict[str, Any]:
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ApiError(f"Response from {resp.url} is not JSON", url=resp.url) from exc
        if not isinstance(payload, dict):
            raise ApiError(f"Response from {resp.url} is not a JSON object", url=resp.url)
        return payload


def _error_reason(resp: requests.Response) -> str:
    """Open-Meteo errors look like {"error": true, "reason": "..."}."""
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("reason"):
            return str(body["reason"])
    except ValueError:
        pass
    return resp.text[:200]


def _retry_after_seconds(resp: requests.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return min(max(float(value), 0.0), MAX_RETRY_AFTER_S)
    except ValueError:
        return None  # HTTP-date form; fall back to exponential backoff
