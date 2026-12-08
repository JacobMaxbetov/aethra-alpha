"""Фоновый перенос vps_pending → peer и удаление staging (D2 production)."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.storage_settings import media_local_dir
from app.models.media import MediaFile
from app.services import storage_peer

log = logging.getLogger("aethra.media_transfer")
_MEDIA_DIR = Path(media_local_dir())


def _transfer_interval() -> float:
    try:
        return float(os.getenv("MEDIA_TRANSFER_INTERVAL_SEC", "60"))
    except ValueError:
        return 60.0


def _transfer_batch() -> int:
    try:
        return max(1, min(100, int(os.getenv("MEDIA_TRANSFER_BATCH", "20"))))
    except ValueError:
        return 20


async def transfer_pending_once(limit: int | None = None) -> int:
    """Вернуть число успешно перенесённых файлов."""
    if limit is None:
        limit = _transfer_batch()
    if not storage_peer.peer_configured():
        return 0
    if not await storage_peer.health():
        return 0

    moved = 0
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(MediaFile)
            .where(MediaFile.storage_location == "vps_pending")
            .limit(limit)
        )
        rows = list(res.scalars().all())
        for row in rows:
            try:
                path = _MEDIA_DIR / f"{row.id}.bin"
                if not await asyncio.to_thread(path.is_file):
                    row.storage_location = "missing"
                    continue
                checksum = row.checksum_sha256 or await storage_peer.sha256_file_async(path)
                if await storage_peer.put_file(row.id, path, checksum):
                    row.storage_location = "peer"
                    row.checksum_sha256 = checksum
                    try:
                        await asyncio.to_thread(path.unlink, missing_ok=True)
                    except OSError:
                        pass
                    moved += 1
                    log.info("offloaded media %s → peer", row.id)
            except Exception as e:
                # Один сбойный файл не должен откатывать уже перенесённые:
                # иначе staging удалён, а строка осталась vps_pending → missing.
                log.warning("media transfer %s failed: %s", row.id, e)
        await db.commit()
    return moved


async def purge_peer_local_cache(limit: int = 100) -> int:
    """Delete leftover VPS staging files whose canonical copy is already on peer.

    Covers the race where a download left a cache before the transfer loop
    ran, or older builds that never purged after offload.
    """
    if not storage_peer.peer_configured():
        return 0
    purged = 0
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(MediaFile.id)
            .where(MediaFile.storage_location == "peer")
            .limit(limit)
        )
        ids = [str(r[0]) for r in res.all()]
    for mid in ids:
        path = _MEDIA_DIR / f"{mid}.bin"
        if await asyncio.to_thread(path.is_file):
            try:
                await asyncio.to_thread(path.unlink)
                purged += 1
            except OSError as e:
                log.debug("purge peer cache %s: %s", mid, e)
        # Also drop any half-downloaded temp
        tmp = _MEDIA_DIR / f"{mid}.bin.download"
        if await asyncio.to_thread(tmp.is_file):
            try:
                await asyncio.to_thread(tmp.unlink)
            except OSError:
                pass
    if purged:
        log.info("purged %s local peer-cache files", purged)
    return purged


def _local_max_age_seconds() -> int:
    """Max age for VPS-local blobs when peer is configured (default 7d)."""
    try:
        days = float(os.getenv("MEDIA_LOCAL_MAX_AGE_DAYS", "7"))
    except ValueError:
        days = 7.0
    return max(3600, int(days * 86400))


async def purge_orphan_and_stale_local(limit: int = 200) -> int:
    """Remove VPS files with no DB row, peer leftovers, or past TTL.

    - Orphan `.bin` / `.bin.download` not in media_files
    - Files for rows with storage_location=peer
    - local/missing older than MEDIA_LOCAL_MAX_AGE_DAYS when peer configured
    - vps_pending older than 2× that age (hard-fail transfer)
    """
    from datetime import datetime, timezone

    purged = 0
    await asyncio.to_thread(_MEDIA_DIR.mkdir, parents=True, exist_ok=True)

    meta: dict[str, tuple[str, datetime | None]] = {}
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(MediaFile.id, MediaFile.storage_location, MediaFile.created_at)
        )
        for mid, loc, created in res.all():
            meta[str(mid)] = ((loc or "local").lower(), created)

    known_ids = set(meta.keys())
    max_age = _local_max_age_seconds()
    now = datetime.now(timezone.utc)
    peer_on = storage_peer.peer_configured()

    def _list_media_paths() -> list[Path]:
        return list(_MEDIA_DIR.glob("*.bin")) + list(
            _MEDIA_DIR.glob("*.bin.download*")
        )

    paths = await asyncio.to_thread(_list_media_paths)
    now_ts = time.time()
    for path in paths:
        if purged >= limit:
            break
        name = path.name
        try:
            if ".bin.download" in name:
                # In-flight download temp (unique per request). Never touch an
                # active download; only sweep leftovers older than an hour.
                if now_ts - path.stat().st_mtime > 3600:
                    await asyncio.to_thread(path.unlink, missing_ok=True)
                    purged += 1
                continue
            mid = name[: -len(".bin")]
            if mid not in known_ids:
                await asyncio.to_thread(path.unlink, missing_ok=True)
                purged += 1
                continue
            loc, created = meta[mid]
            if loc == "peer":
                await asyncio.to_thread(path.unlink, missing_ok=True)
                purged += 1
                continue
            if not peer_on or created is None:
                continue
            c = created if created.tzinfo is not None else created.replace(tzinfo=timezone.utc)
            age = (now - c).total_seconds()
            if loc in ("local", "missing") and age > max_age:
                await asyncio.to_thread(path.unlink, missing_ok=True)
                purged += 1
            elif loc == "vps_pending" and age > max_age * 2:
                await asyncio.to_thread(path.unlink, missing_ok=True)
                purged += 1
        except OSError as e:
            log.debug("orphan purge %s: %s", path, e)

    if purged:
        log.info("purged %s orphan/stale local media files", purged)
    return purged


async def transfer_loop(interval_sec: float | None = None) -> None:
    """Background: transfer pending + disk/queue alerts."""
    base_interval = interval_sec if interval_sec is not None else _transfer_interval()
    while True:
        sleep_for = base_interval
        try:
            # Monitoring alerts (rate-limited inside media_monitor)
            try:
                from app.services.media_monitor import collect_media_status

                status = await collect_media_status()
                pending = int(status.get("pending") or 0)
                # Faster drain when backlog grows
                if pending >= 100:
                    sleep_for = min(base_interval, 15.0)
                elif pending >= 20:
                    sleep_for = min(base_interval, 30.0)
            except Exception as e:
                log.debug("media status probe: %s", e)
                pending = 0

            n = await transfer_pending_once()
            if n:
                log.info("media transfer batch: %s files (pending~%s)", n, max(0, pending - n))
            # Opportunistic: drop any VPS blobs that already live on peer.
            try:
                await purge_peer_local_cache()
            except Exception as e:
                log.debug("purge peer cache: %s", e)
            try:
                await purge_orphan_and_stale_local()
            except Exception as e:
                log.debug("orphan/stale purge: %s", e)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("media transfer loop: %s", e)
        await asyncio.sleep(sleep_for)
