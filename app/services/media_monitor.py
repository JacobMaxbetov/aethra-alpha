"""Media offload monitoring: disk, pending queue, peer health (Sprint D2 prod)."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.core.storage_settings import media_local_dir, storage_peer_url, worker_type
from app.models.media import MediaFile
from app.services import storage_peer

log = logging.getLogger("aethra.media_monitor")

# Thresholds (env-overridable)
def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


DISK_WARN_FREE_RATIO = _float_env("MEDIA_DISK_WARN_FREE_RATIO", 0.15)  # warn if free < 15%
DISK_CRIT_FREE_RATIO = _float_env("MEDIA_DISK_CRIT_FREE_RATIO", 0.05)  # critical if free < 5%
PENDING_WARN_COUNT = _int_env("MEDIA_PENDING_WARN_COUNT", 50)
PENDING_CRIT_COUNT = _int_env("MEDIA_PENDING_CRIT_COUNT", 200)

_last_warn_at: dict[str, float] = {}
_WARN_COOLDOWN_SEC = 300.0  # don't spam logs more than once per 5 min per key


def local_disk_usage(path: str | None = None) -> dict[str, Any] | None:
    """statvfs for media staging directory."""
    root = Path(path or media_local_dir())
    try:
        root.mkdir(parents=True, exist_ok=True)
        st = os.statvfs(str(root))
        total = st.f_frsize * st.f_blocks
        free = st.f_frsize * st.f_bavail
        used = total - free
        ratio_free = (free / total) if total else 1.0
        return {
            "path": str(root.resolve()),
            "total_bytes": total,
            "free_bytes": free,
            "used_bytes": used,
            "free_ratio": round(ratio_free, 4),
        }
    except OSError as e:
        log.warning("disk stat failed for %s: %s", root, e)
        return None


def _level_for_disk(free_ratio: float | None) -> str:
    if free_ratio is None:
        return "unknown"
    if free_ratio < DISK_CRIT_FREE_RATIO:
        return "critical"
    if free_ratio < DISK_WARN_FREE_RATIO:
        return "warning"
    return "ok"


def _level_for_pending(n: int) -> str:
    if n >= PENDING_CRIT_COUNT:
        return "critical"
    if n >= PENDING_WARN_COUNT:
        return "warning"
    return "ok"


def _maybe_log_alert(key: str, level: str, message: str) -> None:
    if level not in ("warning", "critical"):
        return
    now = time.monotonic()
    prev = _last_warn_at.get(key, 0.0)
    if now - prev < _WARN_COOLDOWN_SEC:
        return
    _last_warn_at[key] = now
    if level == "critical":
        log.error("MEDIA ALERT [%s]: %s", key, message)
    else:
        log.warning("MEDIA ALERT [%s]: %s", key, message)


async def count_by_location() -> dict[str, int]:
    counts = {"local": 0, "vps_pending": 0, "peer": 0, "missing": 0, "other": 0}
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(MediaFile.storage_location, func.count())
            .group_by(MediaFile.storage_location)
        )
        for loc, n in res.all():
            key = (loc or "other").lower()
            if key in counts:
                counts[key] = int(n)
            else:
                counts["other"] += int(n)
    return counts


async def collect_media_status() -> dict[str, Any]:
    """Full status snapshot for ops endpoint and transfer loop."""
    wt = worker_type()
    disk = await asyncio.to_thread(local_disk_usage)
    disk_level = _level_for_disk(disk["free_ratio"] if disk else None)

    peer_url = storage_peer_url()
    peer_configured = storage_peer.peer_configured()
    peer_ok = False
    peer_disk = None
    if peer_configured:
        try:
            peer_ok = await storage_peer.health()
        except Exception:
            peer_ok = False
        if peer_ok:
            try:
                peer_disk = await storage_peer.health_detail()
            except Exception:
                peer_disk = None

    counts = await count_by_location()
    pending = counts.get("vps_pending", 0)
    pending_level = _level_for_pending(pending)

    alerts: list[dict[str, str]] = []
    if disk_level in ("warning", "critical"):
        msg = (
            f"VPS media disk free_ratio={disk['free_ratio'] if disk else None} "
            f"(free={disk['free_bytes'] if disk else '?'})"
        )
        alerts.append({"level": disk_level, "code": "vps_disk", "message": msg})
        _maybe_log_alert("vps_disk", disk_level, msg)

    if pending_level in ("warning", "critical"):
        msg = f"vps_pending count={pending} (peer_ok={peer_ok})"
        alerts.append({"level": pending_level, "code": "pending_queue", "message": msg})
        _maybe_log_alert("pending_queue", pending_level, msg)

    if peer_configured and not peer_ok:
        msg = f"storage peer unreachable: {peer_url}"
        alerts.append({"level": "warning", "code": "peer_down", "message": msg})
        _maybe_log_alert("peer_down", "warning", msg)

    if peer_disk and isinstance(peer_disk, dict):
        pdisk = peer_disk.get("disk") or peer_disk
        if isinstance(pdisk, dict) and pdisk.get("total_bytes"):
            free_r = pdisk["free_bytes"] / pdisk["total_bytes"] if pdisk["total_bytes"] else 1.0
            plvl = _level_for_disk(free_r)
            if plvl in ("warning", "critical"):
                msg = f"RPi storage disk free_ratio={round(free_r, 4)}"
                alerts.append({"level": plvl, "code": "peer_disk", "message": msg})
                _maybe_log_alert("peer_disk", plvl, msg)

    overall = "ok"
    for a in alerts:
        if a["level"] == "critical":
            overall = "critical"
            break
        if a["level"] == "warning":
            overall = "warning"

    return {
        "status": overall,
        "worker_type": wt,
        "peer": {
            "configured": peer_configured,
            "url": peer_url or None,
            "healthy": peer_ok if peer_configured else None,
            "disk": peer_disk.get("disk") if isinstance(peer_disk, dict) else peer_disk,
        },
        "local_disk": disk,
        "local_disk_level": disk_level,
        "counts": counts,
        "pending": pending,
        "pending_level": pending_level,
        "thresholds": {
            "disk_warn_free_ratio": DISK_WARN_FREE_RATIO,
            "disk_crit_free_ratio": DISK_CRIT_FREE_RATIO,
            "pending_warn": PENDING_WARN_COUNT,
            "pending_crit": PENDING_CRIT_COUNT,
        },
        "alerts": alerts,
    }
