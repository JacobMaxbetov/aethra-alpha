"""In-process counters/gauges for basic observability (M-6).

Deliberately tiny: no external dependency, thread-safe (media work runs in
threads), and reset-friendly for tests. Each worker process has its own
snapshot; multi-worker deployments scrape every worker (or read the ops
endpoint per replica).

Exposed via ``GET /api/ops/metrics`` (OPS_TOKEN, fail-closed).

Naming convention: ``<subsystem>_<name>_<unit>``, e.g. ``ws_connections_active``
(gauge), ``relay_messages_total`` (counter), ``http_request_duration_ms_sum``.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

log = logging.getLogger("aethra.metrics")

_lock = threading.Lock()
_counters: dict[str, float] = {}
_gauges: dict[str, float] = {}


def incr(name: str, by: float = 1) -> None:
    with _lock:
        _counters[name] = _counters.get(name, 0) + by


def gauge_set(name: str, value: float) -> None:
    with _lock:
        _gauges[name] = float(value)


def gauge_add(name: str, delta: float) -> None:
    with _lock:
        _gauges[name] = _gauges.get(name, 0) + delta


def get_counter(name: str) -> float:
    with _lock:
        return _counters.get(name, 0)


def get_gauge(name: str) -> float | None:
    with _lock:
        return _gauges.get(name)


def snapshot() -> dict[str, Any]:
    with _lock:
        return {
            "counters": dict(_counters),
            "gauges": dict(_gauges),
        }


def reset() -> None:
    """Test helper: clear all metrics."""
    with _lock:
        _counters.clear()
        _gauges.clear()


# ---------------------------------------------------------------------------
# Threshold alerts (P1 observability): derived from the same counters, so the
# ops endpoint can return actionable state instead of raw numbers only.
# Thresholds are env-configurable; a scrape only logs an alert once per
# cooldown window to avoid log spam.
# ---------------------------------------------------------------------------

_alert_last_logged: dict[str, float] = {}
_ALERT_COOLDOWN_SEC = 300.0


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def evaluate_alerts(snap: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Return alert dicts ({level, code, message}) for the current snapshot."""
    s = snap if snap is not None else snapshot()
    counters = s.get("counters", {}) or {}
    req = float(counters.get("http_requests_total", 0) or 0)
    err5xx = float(counters.get("http_5xx_total", 0) or 0)
    dur = float(counters.get("http_request_duration_ms_sum", 0) or 0)

    alerts: list[dict[str, str]] = []
    # A couple of failures on a fresh worker are not a signal.
    if req < _env_float("ALERT_MIN_REQUESTS", 50.0):
        return alerts

    ratio = err5xx / req if req else 0.0
    warn = _env_float("ALERT_HTTP_5XX_RATIO_WARN", 0.05)
    crit = _env_float("ALERT_HTTP_5XX_RATIO_CRIT", 0.20)
    if ratio >= crit:
        alerts.append({
            "level": "critical",
            "code": "http_5xx_ratio",
            "message": f"HTTP 5xx ratio {ratio:.1%} ({int(err5xx)}/{int(req)})",
        })
    elif ratio >= warn:
        alerts.append({
            "level": "warning",
            "code": "http_5xx_ratio",
            "message": f"HTTP 5xx ratio {ratio:.1%} ({int(err5xx)}/{int(req)})",
        })

    avg_ms = dur / req if req else 0.0
    lat_warn = _env_float("ALERT_HTTP_AVG_MS_WARN", 1000.0)
    lat_crit = _env_float("ALERT_HTTP_AVG_MS_CRIT", 3000.0)
    if avg_ms >= lat_crit:
        alerts.append({
            "level": "critical",
            "code": "http_avg_latency",
            "message": f"average HTTP latency {avg_ms:.0f} ms",
        })
    elif avg_ms >= lat_warn:
        alerts.append({
            "level": "warning",
            "code": "http_avg_latency",
            "message": f"average HTTP latency {avg_ms:.0f} ms",
        })

    return alerts


def alert_status(alerts: list[dict[str, str]]) -> str:
    """ok | warning | critical for the given alert list."""
    if any(a.get("level") == "critical" for a in alerts):
        return "critical"
    return "warning" if alerts else "ok"


def log_alerts(alerts: list[dict[str, str]]) -> None:
    """Log alerts with a per-code cooldown (scrapes must not spam)."""
    now = time.monotonic()
    for a in alerts:
        key = f"{a.get('code')}:{a.get('level')}"
        if now - _alert_last_logged.get(key, 0.0) < _ALERT_COOLDOWN_SEC:
            continue
        _alert_last_logged[key] = now
        emit = log.error if a.get("level") == "critical" else log.warning
        emit("METRIC ALERT [%s]: %s", a.get("code"), a.get("message"))
