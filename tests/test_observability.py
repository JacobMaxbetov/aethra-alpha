"""Request IDs, structured logging and in-process metrics (M-6)."""

import logging

from app.core.observability import (
    JsonFormatter,
    request_id_ctx,
    sanitize_request_id,
)


def test_sanitize_request_id():
    assert sanitize_request_id("abc-123_X.y") == "abc-123_X.y"
    assert sanitize_request_id("x" * 100) == "x" * 64
    # CR/LF/space or other unsafe chars are rejected (no log injection).
    assert sanitize_request_id("bad\r\nvalue") is None
    assert sanitize_request_id("bad id") is None
    assert sanitize_request_id("  ") is None
    assert sanitize_request_id(None) is None


def test_json_formatter_includes_request_id():
    token = request_id_ctx.set("rid-test-1")
    try:
        rec = logging.LogRecord(
            "aethra.test", logging.INFO, __file__, 1, "hello %s", ("world",), None
        )
        out = JsonFormatter().format(rec)
        assert '"request_id": "rid-test-1"' in out
        assert '"msg": "hello world"' in out
        assert '"level": "INFO"' in out
    finally:
        request_id_ctx.reset(token)


async def test_request_id_header_generated_and_echoed(client):
    r = await client.get("/health")
    assert r.status_code == 200
    rid = r.headers.get("X-Request-ID")
    assert rid and len(rid) >= 16

    echoed = await client.get("/health", headers={"X-Request-ID": "client-rid-123"})
    assert echoed.headers["X-Request-ID"] == "client-rid-123"

    # Unsafe ids are not reflected back.
    bad = await client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert bad.headers["X-Request-ID"] != "bad id with spaces"
    assert bad.headers["X-Request-ID"].strip() == bad.headers["X-Request-ID"]


async def test_ops_metrics_requires_token(client, monkeypatch):
    monkeypatch.delenv("OPS_TOKEN", raising=False)
    no_token = await client.get("/api/ops/metrics")
    assert no_token.status_code == 503

    monkeypatch.setenv("OPS_TOKEN", "ops-secret")
    wrong = await client.get("/api/ops/metrics")
    assert wrong.status_code == 403

    ok = await client.get("/api/ops/metrics", headers={"X-Ops-Token": "ops-secret"})
    assert ok.status_code == 200, ok.text
    data = ok.json()
    assert "counters" in data and "gauges" in data
    # Earlier requests in this test were counted by the request middleware.
    assert data["counters"].get("http_requests_total", 0) >= 2
    assert "http_request_duration_ms_sum" in data["counters"]
