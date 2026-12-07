"""Хелперы блокировок и last-seen privacy (Sprint B)."""
from datetime import datetime, timezone

from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.block import UserBlock
from app.models.chat import Chat, chat_participants
from app.models.user import User


async def is_blocked_either_way(db: AsyncSession, user_a: int, user_b: int) -> bool:
    """True, если A блокирует B или B блокирует A."""
    result = await db.execute(
        select(UserBlock.id).where(
            or_(
                and_(UserBlock.blocker_id == user_a, UserBlock.blocked_id == user_b),
                and_(UserBlock.blocker_id == user_b, UserBlock.blocked_id == user_a),
            )
        ).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def is_blocked_by(db: AsyncSession, blocker_id: int, blocked_id: int) -> bool:
    result = await db.execute(
        select(UserBlock.id).where(
            UserBlock.blocker_id == blocker_id,
            UserBlock.blocked_id == blocked_id,
        ).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def share_private_chat(db: AsyncSession, user_a: int, user_b: int) -> bool:
    """Есть ли 1:1 private-чат между двумя пользователями (для visibility=contacts)."""
    # Подзапрос: chat_id, где оба участника
    sub_a = select(chat_participants.c.chat_id).where(
        chat_participants.c.user_id == user_a
    )
    sub_b = select(chat_participants.c.chat_id).where(
        chat_participants.c.user_id == user_b
    )
    result = await db.execute(
        select(Chat.id).where(
            Chat.chat_type == "private",
            Chat.id.in_(sub_a),
            Chat.id.in_(sub_b),
        ).limit(1)
    )
    return result.scalar_one_or_none() is not None


async def can_see_last_seen(
    db: AsyncSession,
    viewer_id: int,
    target: User,
) -> bool:
    """Может ли viewer видеть last_seen_at target'а."""
    if viewer_id == target.id:
        return True
    if await is_blocked_either_way(db, viewer_id, target.id):
        return False
    vis = (target.last_seen_visibility or "everyone").lower()
    if vis == "nobody":
        return False
    if vis == "everyone":
        return True
    if vis == "contacts":
        return await share_private_chat(db, viewer_id, target.id)
    return False


async def touch_last_seen(db: AsyncSession, user_id: int) -> None:
    """Обновить last_seen_at (best-effort, не бросает наружу)."""
    try:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user:
            user.last_seen_at = datetime.now(timezone.utc)
            await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass
