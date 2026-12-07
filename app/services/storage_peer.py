"""HTTP-клиент к storage-узлу (RPi). Идемпотентный put по media_id + checksum."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path

import httpx

from app.core.storage_settings import storage_peer_token, storage_peer_url

log = logging.getLogger("aethra.storage_peer")

_TIMEOUT = httpx.Timeout(30.0, connect=5.0)


def peer_configured() -> bool:
    return bool(storage_peer_url() and storage_peer_token())


def _headers() -> dict:
    return {"Authorization": f"Bearer {storage_peer_token()}"}


async def health() -> bool:
    base = storage_peer_url()
    if not base:
        return False
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(f"{base}/storage/health", headers=_headers())
            return r.status_code == 200
    except Exception as e:
        log.debug("storage health failed: %s", e)
        return False


async def health_detail() -> dict | None:
    """Full /storage/health JSON (includes disk usage on peer)."""
    base = storage_peer_url()
    if not base:
        return None
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(f"{base}/storage/health", headers=_headers())
            if r.status_code != 200:
                return None
            return r.json()
    except Exception as e:
        log.debug("storage health_detail failed: %s", e)
        return None


async def put_file(media_id: str, path: Path, checksum_sha256: str) -> bool:
    """Загрузить blob на peer. True при 200/201."""
    base = storage_peer_url()
    if not base or not await asyncio.to_thread(path.is_file):
        return False
    try:
        # Read in a worker thread; a sync file object inside the async HTTP
        # client would block the event loop while the body is consumed.
        body = await asyncio.to_thread(path.read_bytes)
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.put(
                f"{base}/storage/objects/{media_id}",
                headers={
                    **_headers(),
                    "X-Checksum-SHA256": checksum_sha256,
                    "Content-Type": "application/octet-stream",
                },
                content=body,
            )
            if r.status_code in (200, 201):
                return True
            log.warning("storage put %s → %s %s", media_id, r.status_code, r.text[:200])
            return False
    except Exception as e:
        log.warning("storage put %s failed: %s", media_id, e)
        return False


async def get_file_to_path(media_id: str, dest: Path) -> bool:
    base = storage_peer_url()
    if not base:
        return False
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.get(
                f"{base}/storage/objects/{media_id}",
                headers=_headers(),
            )
            if r.status_code != 200:
                return False
            await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(dest.write_bytes, r.content)
            return True
    except Exception as e:
        log.warning("storage get %s failed: %s", media_id, e)
        return False


async def delete_file(media_id: str) -> bool:
    base = storage_peer_url()
    if not base:
        return False
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.delete(
                f"{base}/storage/objects/{media_id}",
                headers=_headers(),
            )
            return r.status_code in (200, 204, 404)
    except Exception as e:
        log.warning("storage delete %s failed: %s", media_id, e)
        return False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


async def sha256_file_async(path: Path) -> str:
    """Non-blocking checksum for async request handlers."""
    return await asyncio.to_thread(sha256_file, path)
