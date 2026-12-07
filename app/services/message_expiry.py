"""Background crypto-shred for disappearing messages (expires_at <= now)."""
from __future__ import annotations

import asyncio
import logging
import os
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.message import Message
from app.ws_manager import manager

log = logging.getLogger("aethra.message_expiry")


def _interval() -> float:
    try:
        return float(os.getenv("MESSAGE_EXPIRY_INTERVAL_SEC", "30"))
    except ValueError:
        return 30.0


async def expire_once(limit: int = 200) -> int:
    """Soft-delete + crypto-shred expired messages. Returns count."""
    now = datetime.now(timezone.utc)
    by_chat: dict[int, list[int]] = defaultdict(list)
    n = 0
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(Message)
            .where(
                Message.expires_at.isnot(None),
                Message.expires_at <= now,
                Message.is_deleted == 0,
            )
            .limit(limit)
        )
        rows = list(res.scalars().all())
        for msg in rows:
            msg.is_deleted = 1
            msg.encrypted_payload = ""
            msg.history_payload = None
            msg.history_nonce = None
            msg.nonce = None
            msg.pinned_at = None  # expired pins drop
            by_chat[int(msg.chat_id)].append(int(msg.id))
            n += 1
        if n:
            await db.commit()

    for chat_id, ids in by_chat.items():
        try:
            await manager.broadcast_messages_expired(chat_id, ids)
        except Exception as e:
            log.warning("broadcast expired chat=%s: %s", chat_id, e)
    if n:
        log.info("expired/shredded %s messages", n)
    return n


async def expiry_loop(interval_sec: float | None = None) -> None:
    base = interval_sec if interval_sec is not None else _interval()
    while True:
        try:
            await expire_once()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("expiry loop: %s", e)
        await asyncio.sleep(base)
