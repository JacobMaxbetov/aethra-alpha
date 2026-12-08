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
    # P1: actionable alert state is part of the scrape.
    assert data["alert_status"] in ("ok", "warning", "critical")
    assert isinstance(data["alerts"], list)


def _snap(req, err5xx, dur_ms):
    return {
        "counters": {
            "http_requests_total": req,
            "http_5xx_total": err5xx,
            "http_request_duration_ms_sum": dur_ms,
        },
        "gauges": {},
    }


def test_evaluate_alerts_thresholds(monkeypatch):
    from app.core import metrics

    monkeypatch.setenv("ALERT_MIN_REQUESTS", "10")
    monkeypatch.setenv("ALERT_HTTP_5XX_RATIO_WARN", "0.05")
    monkeypatch.setenv("ALERT_HTTP_5XX_RATIO_CRIT", "0.20")
    monkeypatch.setenv("ALERT_HTTP_AVG_MS_WARN", "500")
    monkeypatch.setenv("ALERT_HTTP_AVG_MS_CRIT", "2000")

    # Below the minimum request count nothing alerts, even at 100% errors.
    assert metrics.evaluate_alerts(_snap(5, 5, 0)) == []
    # Healthy traffic.
    assert metrics.evaluate_alerts(_snap(100, 1, 10_000)) == []
    # 5xx ratio warn / crit.
    warn = metrics.evaluate_alerts(_snap(100, 10, 10_000))
    assert [a["code"] for a in warn] == ["http_5xx_ratio"]
    assert metrics.alert_status(warn) == "warning"
    crit = metrics.evaluate_alerts(_snap(100, 30, 10_000))
    assert crit[0]["level"] == "critical"
    assert metrics.alert_status(crit) == "critical"
    # Average latency warn / crit (sum / requests).
    assert metrics.evaluate_alerts(_snap(100, 0, 100_000))[0]["level"] == "warning"
    assert metrics.evaluate_alerts(_snap(100, 0, 400_000))[0]["level"] == "critical"
    # No alerts → ok.
    assert metrics.alert_status([]) == "ok"
