"""Загрузка/скачивание E2EE-медиа + offload на storage peer (Sprint D2).

Клиент шифрует AES-GCM до отправки. Сервер хранит ciphertext.
При STORAGE_PEER_URL: пытаемся сразу put на peer; иначе local / vps_pending.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from anyio import open_file
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.core.storage_settings import media_local_dir
from app.models.user import User
from app.models.media import MediaFile
from app.models.chat import chat_participants
from app.services import storage_peer

router = APIRouter(prefix="/media", tags=["media"])
log = logging.getLogger("aethra.media")

MEDIA_DIR = Path(media_local_dir())
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_CHUNK = 64 * 1024
UPLOAD_RATE_LIMIT = 40
UPLOAD_RATE_WINDOW = 60 * 60


async def _require_chat_member(db: AsyncSession, chat_id: int, user_id: int) -> None:
    result = await db.execute(
        select(chat_participants).where(
            chat_participants.c.chat_id == chat_id,
            chat_participants.c.user_id == user_id,
        )
    )
    if not result.first():
        raise HTTPException(403, "Вы не участник этого чата")


def _local_path(media_id: str) -> Path:
    root = MEDIA_DIR.resolve()
    p = (MEDIA_DIR / f"{media_id}.bin").resolve()
    # Prefer Path.is_relative_to (3.9+); fall back to prefix check.
    try:
        if not p.is_relative_to(root):
            raise HTTPException(400, "path traversal")
    except AttributeError:
        if not str(p).startswith(str(root)):
            raise HTTPException(400, "path traversal")
    return p


def _file_response(path: Path, media_id: str) -> FileResponse:
    # Never delete the file from a response background task: concurrent GETs
    # for the same id share the local cache file, and one response finishing
    # would delete it while another is still being sent (500 from FileResponse).
    # Cache cleanup is owned by the transfer loop (purge_peer_local_cache /
    # purge_orphan_and_stale_local), which runs on an interval.
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=f"{media_id}.bin",
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/upload")
async def upload_media(
    chat_id: int = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Стрим на локальный диск → optional offload на peer."""
    allowed = await check_rate_limit(
        f"media_upload:{current_user.id}", UPLOAD_RATE_LIMIT, UPLOAD_RATE_WINDOW
    )
    if not allowed:
        raise HTTPException(429, "Слишком много загрузок медиа")

    await _require_chat_member(db, chat_id, current_user.id)

    media_id = str(uuid.uuid4())
    dest = MEDIA_DIR / f"{media_id}.bin"
    size = 0
    try:
        # anyio.open_file keeps the blocking write in a worker thread instead
        # of stalling the event loop for up to 25 MiB.
        async with await open_file(dest, "wb") as out:
            while True:
                chunk = await file.read(_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    await out.aclose()
                    await asyncio.to_thread(dest.unlink, missing_ok=True)
                    raise HTTPException(
                        413,
                        f"Файл слишком большой (макс. {MAX_UPLOAD_BYTES // (1024 * 1024)} МБ)",
                    )
                await out.write(chunk)
    except HTTPException:
        raise
    except Exception as e:
        await asyncio.to_thread(dest.unlink, missing_ok=True)
        raise HTTPException(500, f"Ошибка записи: {e}")

    if size == 0:
        await asyncio.to_thread(dest.unlink, missing_ok=True)
        raise HTTPException(400, "Пустой файл")

    checksum = await storage_peer.sha256_file_async(dest)
    location = "local"

    if storage_peer.peer_configured():
        if await storage_peer.health():
            if await storage_peer.put_file(media_id, dest, checksum):
                location = "peer"
                try:
                    await asyncio.to_thread(dest.unlink, missing_ok=True)
                except OSError:
                    pass
            else:
                location = "vps_pending"
        else:
            location = "vps_pending"
            log.info("storage peer offline → vps_pending %s", media_id)

    row = MediaFile(
        id=media_id,
        chat_id=chat_id,
        uploader_id=current_user.id,
        size_bytes=size,
        storage_location=location,
        checksum_sha256=checksum,
    )
    db.add(row)
    await db.commit()

    return {"id": media_id, "size": size, "storage_location": location}


@router.get("/{media_id}")
async def download_media(
    media_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        uuid.UUID(media_id)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Некорректный media_id")

    result = await db.execute(select(MediaFile).where(MediaFile.id == media_id))
    row = result.scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Файл не найден")

    await _require_chat_member(db, row.chat_id, current_user.id)

    path = _local_path(media_id)
    loc = getattr(row, "storage_location", "local") or "local"

    if await asyncio.to_thread(path.is_file):
        return _file_response(path, media_id)

    if loc in ("peer", "vps_pending", "missing") and storage_peer.peer_configured():
        # Unique temp per request: concurrent GETs for the same id must not
        # interleave writes into one shared ".bin.download" file.
        tmp = MEDIA_DIR / f"{media_id}.bin.download.{uuid.uuid4().hex}"
        ok = await storage_peer.get_file_to_path(media_id, tmp)
        if ok:
            try:
                await asyncio.to_thread(tmp.replace, path)
            except OSError:
                path = tmp
            if await asyncio.to_thread(path.is_file):
                return _file_response(path, media_id)

    raise HTTPException(404, "Файл отсутствует на диске")
