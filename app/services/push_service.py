from __future__ import annotations

import logging

log = logging.getLogger("aethra.push")
"""Send Web Push notifications (no plaintext — only opaque metadata)."""

import asyncio
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.push import PushSubscription

try:
    from pywebpush import webpush, WebPushException
except ImportError:  # pragma: no cover
    webpush = None
    WebPushException = Exception


def push_enabled() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY and webpush is not None)


async def save_subscription(
    db: AsyncSession,
    user_id: int,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: str | None = None,
) -> PushSubscription:
    result = await db.execute(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint)
    )
    row = result.scalar_one_or_none()
    if row:
        row.user_id = user_id
        row.p256dh = p256dh
        row.auth = auth
        if user_agent:
            row.user_agent = user_agent
        row.last_used_at = datetime.now(timezone.utc)
    else:
        row = PushSubscription(
            user_id=user_id,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            user_agent=user_agent,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def remove_subscription(db: AsyncSession, user_id: int, endpoint: str) -> bool:
    result = await db.execute(
        select(PushSubscription).where(
            PushSubscription.endpoint == endpoint,
            PushSubscription.user_id == user_id,
        )
    )
    row = result.scalar_one_or_none()
    if not row:
        return False
    await db.delete(row)
    await db.commit()
    return True


async def notify_user(
    db: AsyncSession,
    user_id: int,
    *,
    title: str = "Aethra",
    body: str = "Новое сообщение",
    chat_id: int | None = None,
    exclude_user_id: int | None = None,
) -> int:
    """Send push to all subscriptions of user_id. Returns number of successful sends."""
    if not push_enabled():
        return 0
    if exclude_user_id is not None and user_id == exclude_user_id:
        return 0

    result = await db.execute(
        select(PushSubscription).where(PushSubscription.user_id == user_id)
    )
    rows = result.scalars().all()
    if not rows:
        return 0

    payload = json.dumps(
        {
            "title": title,
            "body": body,
            "chat_id": chat_id,
            "url": f"/?chat={chat_id}" if chat_id else "/",
        },
        ensure_ascii=False,
    )

    ok = 0
    dead: list[PushSubscription] = []
    for row in rows:
        sub_info = {
            "endpoint": row.endpoint,
            "keys": {"p256dh": row.p256dh, "auth": row.auth},
        }
        try:
            # pywebpush is synchronous and can block on a slow push endpoint;
            # keep that off the event loop.
            await asyncio.to_thread(
                webpush,
                subscription_info=sub_info,
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
            )
            row.last_used_at = datetime.now(timezone.utc)
            ok += 1
        except WebPushException as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            # 404/410 = subscription gone
            if status in (404, 410):
                dead.append(row)
            else:
                log.warning("WebPush error for user %s: %s", user_id, e)
        except Exception as e:
            log.warning("WebPush unexpected: %s", e)

    for row in dead:
        await db.delete(row)  # SA 2.0 async
    if dead or ok:
        await db.commit()
    return ok


async def notify_chat_members(
    db: AsyncSession,
    chat_id: int,
    participant_ids: list[int],
    *,
    sender_id: int,
    body: str = "Новое сообщение",
) -> None:
    for uid in participant_ids:
        if uid == sender_id:
            continue
        try:
            await notify_user(db, uid, title="Aethra", body=body, chat_id=chat_id)
        except Exception as e:
            log.warning("notify_user %s: %s", uid, e)
