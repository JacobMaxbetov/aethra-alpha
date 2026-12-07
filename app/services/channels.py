"""Helpers for Channels: ACL, limits, publish rights, key envelopes."""
from sqlalchemy import select, func, update, delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from app.models.chat import Chat, chat_participants, ChannelKeyEnvelope

MAX_PRIVATE_CHANNEL_SUBSCRIBERS = 10_000
MAX_PUBLIC_CHANNEL_SUBSCRIBERS = 100_000


async def count_subscribers(db: AsyncSession, chat_id: int) -> int:
    res = await db.execute(
        select(func.count())
        .select_from(chat_participants)
        .where(chat_participants.c.chat_id == int(chat_id))
    )
    return int(res.scalar_one() or 0)


async def get_subscriber_ids(db: AsyncSession, chat_id: int) -> list[int]:
    res = await db.execute(
        select(chat_participants.c.user_id).where(
            chat_participants.c.chat_id == int(chat_id)
        )
    )
    return [int(r[0]) for r in res.all()]


async def get_member_role(db: AsyncSession, chat_id: int, user_id: int) -> str | None:
    res = await db.execute(
        select(chat_participants.c.role).where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.user_id == int(user_id),
        )
    )
    row = res.first()
    return (row[0] if row else None) or None


async def is_subscriber(db: AsyncSession, chat_id: int, user_id: int) -> bool:
    return await get_member_role(db, chat_id, user_id) is not None


async def is_channel_admin(db: AsyncSession, chat_id: int, user_id: int) -> bool:
    role = await get_member_role(db, chat_id, user_id)
    return role == "admin"


async def require_channel(db: AsyncSession, chat_id: int) -> Chat:
    chat = await db.get(Chat, int(chat_id))
    if not chat or chat.chat_type != "channel":
        raise HTTPException(404, "Канал не найден")
    return chat


async def require_channel_admin(db: AsyncSession, chat_id: int, user_id: int) -> Chat:
    chat = await require_channel(db, chat_id)
    if not await is_channel_admin(db, chat_id, user_id):
        raise HTTPException(403, "Только администратор канала")
    return chat


async def require_can_publish(db: AsyncSession, chat_id: int, user_id: int) -> Chat:
    return await require_channel_admin(db, chat_id, user_id)


async def count_admins(db: AsyncSession, chat_id: int) -> int:
    res = await db.execute(
        select(func.count())
        .select_from(chat_participants)
        .where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.role == "admin",
        )
    )
    return int(res.scalar_one() or 0)


async def set_member_role(
    db: AsyncSession, chat_id: int, user_id: int, role: str
) -> None:
    if role not in ("admin", "member"):
        raise HTTPException(400, "role: admin | member")
    await db.execute(
        update(chat_participants)
        .where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.user_id == int(user_id),
        )
        .values(role=role)
    )


async def ensure_admin_exists_after_leave(
    db: AsyncSession, chat_id: int, leaving_user_id: int
) -> int | None:
    members = await get_subscriber_ids(db, chat_id)
    remaining = [uid for uid in members if uid != int(leaving_user_id)]
    if not remaining:
        return None
    admins_left = 0
    for uid in remaining:
        if await is_channel_admin(db, chat_id, uid):
            admins_left += 1
    if admins_left > 0:
        return None
    new_admin = sorted(remaining)[0]
    await set_member_role(db, chat_id, new_admin, "admin")
    return new_admin


async def remove_subscriber(db: AsyncSession, chat_id: int, user_id: int) -> None:
    await db.execute(
        sa_delete(chat_participants).where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.user_id == int(user_id),
        )
    )
    await db.execute(
        sa_delete(ChannelKeyEnvelope).where(
            ChannelKeyEnvelope.chat_id == int(chat_id),
            ChannelKeyEnvelope.user_id == int(user_id),
        )
    )


async def refresh_subscriber_count(db: AsyncSession, chat_id: int) -> int:
    n = await count_subscribers(db, chat_id)
    await db.execute(
        update(Chat).where(Chat.id == int(chat_id)).values(subscriber_count=n)
    )
    return n


def max_subscribers_for(chat: Chat) -> int:
    if getattr(chat, "is_public", False):
        return MAX_PUBLIC_CHANNEL_SUBSCRIBERS
    return MAX_PRIVATE_CHANNEL_SUBSCRIBERS


async def check_subscriber_limit(db: AsyncSession, chat: Chat) -> None:
    current = await count_subscribers(db, chat.id)
    limit = max_subscribers_for(chat)
    if current >= limit:
        raise HTTPException(400, f"Лимит подписчиков канала исчерпан ({limit})")


async def get_latest_key_version(db: AsyncSession, chat_id: int) -> int:
    res = await db.execute(
        select(func.max(ChannelKeyEnvelope.key_version)).where(
            ChannelKeyEnvelope.chat_id == int(chat_id)
        )
    )
    v = res.scalar_one_or_none()
    return int(v or 1)
