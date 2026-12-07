"""
Роутер для хранения/получения зашифрованных конвертов с ключом истории.

Сервер хранит непрозрачный шифртекст — открытый AES-ключ истории он не видит.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field
from typing import Optional

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.models.user import User
from app.models.mls import HistoryKeyEnvelope
from app.services.mls_service import mls_service

router = APIRouter(prefix="/history_keys", tags=["history"])

_MAX_ENCRYPTED_KEY_LEN = 16_384
_UPLOAD_RATE_LIMIT = 30
_UPLOAD_RATE_WINDOW = 60


class EnvelopeUpload(BaseModel):
    mls_group_id: str = Field(..., min_length=1, max_length=64)
    user_id: int
    encrypted_key: str = Field(..., min_length=1, max_length=_MAX_ENCRYPTED_KEY_LEN)
    ecdh_public_key: Optional[str] = None


class EnvelopeUploadBatch(BaseModel):
    envelopes: list[EnvelopeUpload] = Field(..., min_length=1, max_length=50)


@router.post("/")
async def upload_envelopes(
    data: EnvelopeUploadBatch,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Основатель/участник загружает зашифрованные конверты для участников группы.

    Overwrite policy (audit P1):
      - missing envelope → any member may insert (founder wrapping for peers);
      - existing envelope → only the owner (env.user_id == current_user) may replace.
    A malicious member can no longer destroy others' history access.
    """
    allowed = await check_rate_limit(
        f"history_keys_upload:{current_user.id}", _UPLOAD_RATE_LIMIT, _UPLOAD_RATE_WINDOW
    )
    if not allowed:
        raise HTTPException(429, "Слишком много загрузок history-key envelopes")

    member_cache: dict[str, bool] = {}
    group_members_cache: dict[str, set[int]] = {}

    async def _ensure_caller_in_group(gid: str) -> None:
        if gid not in member_cache:
            member_cache[gid] = await mls_service.is_user_in_group(db, gid, current_user.id)
        if not member_cache[gid]:
            raise HTTPException(403, "Вы не участник этой MLS-группы")

    async def _group_member_ids(gid: str) -> set[int]:
        if gid not in group_members_cache:
            ids = await mls_service.get_group_members(db, gid)
            group_members_cache[gid] = {int(x) for x in ids}
        return group_members_cache[gid]

    stored = 0
    skipped = 0
    for env in data.envelopes:
        await _ensure_caller_in_group(env.mls_group_id)
        members = await _group_member_ids(env.mls_group_id)
        if int(env.user_id) not in members:
            raise HTTPException(
                400,
                f"user_id={env.user_id} не является участником группы {env.mls_group_id}",
            )

        existing = await db.execute(
            select(HistoryKeyEnvelope).where(
                HistoryKeyEnvelope.mls_group_id == env.mls_group_id,
                HistoryKeyEnvelope.user_id == env.user_id,
            )
        )
        row = existing.scalar_one_or_none()
        # Insert/replace policy:
        # - own envelope: always (device bootstrap)
        # - peer envelope: only MLS group creator, and only if missing
        #   (prevents any member from planting a known key for another user)
        if int(env.user_id) != int(current_user.id):
            from app.models.mls import MLSGroup
            g = await db.execute(
                select(MLSGroup).where(MLSGroup.mls_group_id == env.mls_group_id)
            )
            group = g.scalar_one_or_none()
            if not group or int(group.creator_id or 0) != int(current_user.id):
                raise HTTPException(
                    403,
                    "Только создатель группы может выдать history-key envelope другому участнику",
                )
            if row is not None:
                skipped += 1
                continue
        if row is not None:
            await db.delete(row)
            await db.flush()
        db.add(HistoryKeyEnvelope(
            mls_group_id=env.mls_group_id,
            user_id=env.user_id,
            encrypted_key=env.encrypted_key,
        ))
        stored += 1
    await db.commit()
    return {"status": "ok", "count": stored, "skipped": skipped}


@router.get("/{mls_group_id}")
async def get_envelope(
    mls_group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not await mls_service.is_user_in_group(db, mls_group_id, current_user.id):
        raise HTTPException(403, "Вы не участник этой MLS-группы")

    result = await db.execute(
        select(HistoryKeyEnvelope).where(
            HistoryKeyEnvelope.mls_group_id == mls_group_id,
            HistoryKeyEnvelope.user_id == current_user.id,
        )
    )
    envelope = result.scalar_one_or_none()
    if not envelope:
        raise HTTPException(404, "Конверт не найден")
    return {"encrypted_key": envelope.encrypted_key}
