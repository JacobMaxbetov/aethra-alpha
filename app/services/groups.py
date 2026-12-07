"""Helpers for Groups 2.0: roles, member limits, admin checks."""
from sqlalchemy import select, func, update
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from app.models.chat import chat_participants, ChatInvite
from app.models.mls import MLSGroup, MLSGroupMember

# Hard cap for MLS-backed groups (product + WASM practicality)
MAX_GROUP_MEMBERS = 50


async def count_members(db: AsyncSession, chat_id: int) -> int:
    res = await db.execute(
        select(func.count())
        .select_from(chat_participants)
        .where(chat_participants.c.chat_id == int(chat_id))
    )
    return int(res.scalar_one() or 0)


async def get_member_ids(db: AsyncSession, chat_id: int) -> list[int]:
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


async def is_member(db: AsyncSession, chat_id: int, user_id: int) -> bool:
    role = await get_member_role(db, chat_id, user_id)
    return role is not None


async def is_group_admin(db: AsyncSession, chat_id: int, user_id: int) -> bool:
    role = await get_member_role(db, chat_id, user_id)
    return role == "admin"


async def require_group_admin(db: AsyncSession, chat_id: int, user_id: int) -> None:
    if not await is_group_admin(db, chat_id, user_id):
        raise HTTPException(403, "Только администратор группы")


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
    """If the last admin leaves, promote the lowest user_id among remaining.

    Returns new admin user_id or None if no one left.
    """
    members = await get_member_ids(db, chat_id)
    remaining = [uid for uid in members if uid != int(leaving_user_id)]
    if not remaining:
        return None
    admins_left = 0
    for uid in remaining:
        if await is_group_admin(db, chat_id, uid):
            admins_left += 1
    if admins_left > 0:
        return None
    # Promote first remaining (stable order by id)
    new_admin = sorted(remaining)[0]
    await set_member_role(db, chat_id, new_admin, "admin")
    # Keep mls_groups.creator_id in sync as "primary admin" for legacy clients
    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == int(chat_id)))
    mls = mls_res.scalar_one_or_none()
    if mls:
        mls.creator_id = new_admin
    return new_admin


async def remove_member_rows(
    db: AsyncSession, chat_id: int, user_id: int, mls_group: MLSGroup | None
) -> None:
    from sqlalchemy import delete as sa_delete

    await db.execute(
        sa_delete(chat_participants).where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.user_id == int(user_id),
        )
    )
    if mls_group:
        await db.execute(
            sa_delete(MLSGroupMember).where(
                MLSGroupMember.mls_group_id == mls_group.id,
                MLSGroupMember.user_id == int(user_id),
            )
        )


def _as_aware_utc(dt):
    """Compare expires_at safely whether DB returned naive or aware UTC."""
    if dt is None:
        return None
    if getattr(dt, "tzinfo", None) is None:
        from datetime import timezone
        return dt.replace(tzinfo=timezone.utc)
    return dt


def invite_is_valid(invite: ChatInvite, now) -> tuple[bool, str]:
    if invite.revoked_at is not None:
        return False, "Ссылка отозвана"
    exp = _as_aware_utc(invite.expires_at)
    now_a = _as_aware_utc(now)
    if exp is not None and now_a is not None and exp <= now_a:
        return False, "Ссылка истекла"
    if invite.max_uses is not None and int(invite.use_count or 0) >= int(invite.max_uses):
        return False, "Лимит использований исчерпан"
    return True, ""
