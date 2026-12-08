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

import threading
from typing import Any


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
