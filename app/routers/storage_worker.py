"""
Минимальный storage API для WORKER_TYPE=storage (RPi).

Auth: Bearer STORAGE_PEER_TOKEN (shared secret, только внутри Tailscale).
Клиенты мессенджера сюда не ходят — только app-нода.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
from pathlib import Path

from anyio import open_file
from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse

from app.core.storage_settings import storage_data_dir, storage_peer_token
from app.core.crypto_util import hmac_equal

router = APIRouter(prefix="/storage", tags=["storage-worker"])

_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_CHUNK = 64 * 1024
MAX_OBJECT_BYTES = 25 * 1024 * 1024


def _auth(authorization: str | None) -> None:
    token = storage_peer_token()
    if not token:
        raise HTTPException(503, "STORAGE_PEER_TOKEN not set")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Bearer required")
    if not hmac_equal(authorization[7:], token):
        raise HTTPException(403, "invalid token")


def _path(media_id: str) -> Path:
    if not _ID_RE.match(media_id):
        raise HTTPException(400, "invalid media_id")
    root = Path(storage_data_dir()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    p = (root / f"{media_id}.bin").resolve()
    if not str(p).startswith(str(root)):
        raise HTTPException(400, "path traversal")
    return p


@router.get("/health")
async def storage_health(authorization: str | None = Header(default=None)):
    _auth(authorization)
    root = Path(storage_data_dir())
    root.mkdir(parents=True, exist_ok=True)
    usage = None
    try:
        st = os.statvfs(root)
        usage = {
            "total_bytes": st.f_frsize * st.f_blocks,
            "free_bytes": st.f_frsize * st.f_bavail,
        }
    except OSError:
        pass
    return {"status": "ok", "role": "storage", "disk": usage}


@router.put("/objects/{media_id}")
async def storage_put(
    media_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_checksum_sha256: str | None = Header(default=None),
):
    _auth(authorization)
    dest = _path(media_id)
    tmp = dest.with_suffix(".bin.part")
    h = hashlib.sha256()
    size = 0
    try:
        # anyio.open_file writes in a worker thread; request.stream() stays async.
        async with await open_file(tmp, "wb") as out:
            async for chunk in request.stream():
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_OBJECT_BYTES:
                    await out.aclose()
                    await asyncio.to_thread(tmp.unlink, missing_ok=True)
                    raise HTTPException(413, f"object too large (max {MAX_OBJECT_BYTES} bytes)")
                h.update(chunk)
                await out.write(chunk)
        digest = h.hexdigest()
        if x_checksum_sha256 and x_checksum_sha256.lower() != digest:
            await asyncio.to_thread(tmp.unlink, missing_ok=True)
            raise HTTPException(400, "checksum mismatch")
        if await asyncio.to_thread(dest.is_file):
            existing_h = hashlib.sha256()

            def _hash_existing() -> str:
                with dest.open("rb") as existing:
                    for chunk in iter(lambda: existing.read(65536), b""):
                        existing_h.update(chunk)
                return existing_h.hexdigest()

            if await asyncio.to_thread(_hash_existing) == digest:
                await asyncio.to_thread(tmp.unlink, missing_ok=True)
                return {"id": media_id, "size": size, "checksum": digest, "dedup": True}
        await asyncio.to_thread(tmp.replace, dest)
        return {"id": media_id, "size": size, "checksum": digest}
    except HTTPException:
        raise
    except Exception as e:
        await asyncio.to_thread(tmp.unlink, missing_ok=True)
        raise HTTPException(500, f"write failed: {e}")


@router.get("/objects/{media_id}")
async def storage_get(
    media_id: str,
    authorization: str | None = Header(default=None),
):
    _auth(authorization)
    path = _path(media_id)
    if not await asyncio.to_thread(path.is_file):
        raise HTTPException(404, "not found")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=f"{media_id}.bin",
    )


@router.delete("/objects/{media_id}")
async def storage_delete(
    media_id: str,
    authorization: str | None = Header(default=None),
):
    _auth(authorization)
    path = _path(media_id)
    await asyncio.to_thread(path.unlink, missing_ok=True)
    return Response(status_code=204)
