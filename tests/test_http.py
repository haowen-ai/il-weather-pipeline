import pytest
import requests

from weather_pipeline.ingestion.http import ApiError, HttpClient, HttpConfig

CONFIG = HttpConfig(timeout_s=5, max_retries=3, backoff_s=1, min_interval_s=2)


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, url="https://example.test/x?a=1"):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = headers or {}
        self.url = url
        self.text = str(self._body)

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    """Returns (or raises) the queued items in order and records each call."""

    def __init__(self, items):
        self.items = list(items)
        self.calls = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeTime:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(items, config=CONFIG):
    session = FakeSession(items)
    t = FakeTime()
    return HttpClient(config, session=session, sleep=t.sleep, clock=t.clock), session, t


def test_config_from_dict_keeps_defaults_for_missing_keys():
    cfg = HttpConfig.from_dict({"timeout_s": "10", "max_retries": 2})
    assert cfg == HttpConfig(timeout_s=10.0, max_retries=2, backoff_s=2.0, min_interval_s=2.0)
    assert HttpConfig.from_dict(None) == HttpConfig()


def test_config_from_dict_rejects_unknown_and_invalid():
    with pytest.raises(ValueError, match="timeout"):
        HttpConfig.from_dict({"timeout": 30})
    with pytest.raises(ValueError, match="Invalid"):
        HttpConfig.from_dict({"timeout_s": 0})


def test_repository_config_has_http_section():
    from weather_pipeline.config import load_pipeline_config

    cfg = HttpConfig.from_dict(load_pipeline_config()["http"])
    assert cfg.min_interval_s == 2


def test_success_returns_payload_and_url():
    client, session, t = make_client([FakeResponse(body={"ok": 1})])
    resp = client.get_json("https://example.test/x", params={"a": 1})
    assert resp.payload == {"ok": 1}
    assert resp.url == "https://example.test/x?a=1"
    assert session.calls[0]["timeout"] == 5
    assert client.call_count == 1
    assert t.sleeps == []


def test_requests_are_paced():
    client, _, t = make_client([FakeResponse(), FakeResponse()])
    client.get_json("https://example.test/x")
    t.now += 0.5  # half a second passes before the next request
    client.get_json("https://example.test/x")
    assert t.sleeps == [pytest.approx(1.5)]


def test_no_wait_when_interval_already_passed():
    client, _, t = make_client([FakeResponse(), FakeResponse()])
    client.get_json("https://example.test/x")
    t.now += 10
    client.get_json("https://example.test/x")
    assert t.sleeps == []


def test_retries_429_and_5xx_with_exponential_backoff():
    no_pacing = HttpConfig(timeout_s=5, max_retries=3, backoff_s=1, min_interval_s=0)
    client, session, t = make_client([
        FakeResponse(status=429, body={"error": True, "reason": "Too many"}),
        FakeResponse(status=503),
        FakeResponse(body={"ok": 1}),
    ], config=no_pacing)
    resp = client.get_json("https://example.test/x")
    assert resp.payload == {"ok": 1}
    assert len(session.calls) == 3
    assert client.call_count == 3
    assert t.sleeps == [1, 2]


def test_retry_after_header_is_respected():
    client, _, t = make_client([
        FakeResponse(status=429, headers={"Retry-After": "30"}),
        FakeResponse(),
    ])
    client.get_json("https://example.test/x")
    assert t.sleeps[0] == 30


def test_connection_error_is_retried():
    client, session, _ = make_client([requests.ConnectionError("boom"), FakeResponse(body={"ok": 1})])
    assert client.get_json("https://example.test/x").payload == {"ok": 1}
    assert len(session.calls) == 2


def test_gives_up_after_max_retries():
    client, session, _ = make_client([FakeResponse(status=500)] * 4)
    with pytest.raises(ApiError, match="after 4 attempts"):
        client.get_json("https://example.test/x")
    assert len(session.calls) == 4


def test_400_fails_immediately_with_api_reason():
    client, session, _ = make_client([
        FakeResponse(status=400, body={"error": True, "reason": "Cannot initialize WeatherVariable"}),
    ])
    with pytest.raises(ApiError, match="Cannot initialize WeatherVariable") as excinfo:
        client.get_json("https://example.test/x")
    assert excinfo.value.status == 400
    assert len(session.calls) == 1


def test_non_json_body_raises():
    client, _, _ = make_client([FakeResponse(body=ValueError("not json"))])
    with pytest.raises(ApiError, match="not JSON"):
        client.get_json("https://example.test/x")
