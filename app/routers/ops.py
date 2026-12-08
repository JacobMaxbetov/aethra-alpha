"""Ops / monitoring endpoints (Sprint D2 production).

Auth: X-Ops-Token or Authorization: Bearer <OPS_TOKEN>.
If OPS_TOKEN is unset, endpoint returns 503 (fail-closed — no anonymous metrics).
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Header, HTTPException

from app.core.crypto_util import hmac_equal
from app.core import metrics
from app.services.media_monitor import collect_media_status
from app.services.media_transfer import transfer_pending_once

router = APIRouter(prefix="/ops", tags=["ops"])


def _ops_token() -> str:
    return (os.getenv("OPS_TOKEN") or "").strip()


def _require_ops(
    authorization: str | None,
    x_ops_token: str | None,
) -> None:
    expected = _ops_token()
    if not expected:
        raise HTTPException(
            503,
            "OPS_TOKEN not configured — media ops endpoint disabled",
        )
    provided = None
    if x_ops_token:
        provided = x_ops_token.strip()
    elif authorization and authorization.startswith("Bearer "):
        provided = authorization[7:].strip()
    if not provided or not hmac_equal(provided, expected):
        raise HTTPException(403, "invalid ops token")


@router.get("/media-status")
async def media_status(
    authorization: str | None = Header(default=None),
    x_ops_token: str | None = Header(default=None),
):
    """Disk, peer health, pending queue, alerts — for Prometheus/scripts/Tailscale cron."""
    _require_ops(authorization, x_ops_token)
    return await collect_media_status()


@router.get("/metrics")
async def process_metrics(
    authorization: str | None = Header(default=None),
    x_ops_token: str | None = Header(default=None),
):
    """In-process counters/gauges for this worker (request IDs, WS, relay, HTTP).

    Per-worker snapshot: scrape every replica for the full picture. Same auth
    as media-status (OPS_TOKEN, fail-closed).
    """
    _require_ops(authorization, x_ops_token)
    snap = metrics.snapshot()
    try:
        snap["media_pending"] = (await collect_media_status()).get("pending", 0)
    except Exception:
        # Metrics must stay available even if the media DB/peer is unhealthy.
        snap["media_pending"] = None
    alerts = metrics.evaluate_alerts(snap)
    metrics.log_alerts(alerts)
    snap["alerts"] = alerts
    snap["alert_status"] = metrics.alert_status(alerts)
    return snap


@router.post("/media-transfer-once")
async def media_transfer_once(
    authorization: str | None = Header(default=None),
    x_ops_token: str | None = Header(default=None),
    limit: int = 50,
):
    """Manual kick of pending → peer batch (ops only)."""
    _require_ops(authorization, x_ops_token)
    if limit < 1 or limit > 200:
        limit = 50
    n = await transfer_pending_once(limit=limit)
    status = await collect_media_status()
    return {"moved": n, "status": status}
