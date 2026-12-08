from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, insert, delete as sa_delete
from datetime import datetime, timezone, timedelta
from typing import List
import secrets
import logging

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.chat import Chat, chat_participants, ChatInvite
from app.models.mls import MLSGroup, MLSGroupMember
from app.models.user import User
from app.schemas.chat import (
    ChatCreate,
    ChatResponse,
    ChatMemberResponse,
    ChatAddMembers,
    ChatRename,
    ChatMemberRoleUpdate,
    ChatInviteCreate,
    ChatInviteResponse,
    ChatInvitePreview,
    ChatDisappearUpdate,
    DISAPPEAR_TTL_ALLOWED,
)
from app.services.mls_service import mls_service
from app.services.groups import (
    MAX_GROUP_MEMBERS,
    count_members,
    get_member_ids,
    require_group_admin,
    count_admins,
    set_member_role,
    ensure_admin_exists_after_leave,
    remove_member_rows,
    invite_is_valid,
)
from app.ws_manager import manager

router = APIRouter()
log = logging.getLogger("aethra.chats")


async def _display_name_for_user(
    db: AsyncSession, chat: Chat, for_user_id: int, participant_ids: list
) -> tuple:
    """Для private: имя = username собеседника; peer_id = id собеседника."""
    if getattr(chat, "chat_type", None) == "private":
        others = [p for p in participant_ids if int(p) != int(for_user_id)]
        if len(others) == 1:
            peer_id = int(others[0])
            res = await db.execute(select(User.username).where(User.id == peer_id))
            uname = res.scalar_one_or_none()
            return (uname or f"User_{peer_id}", peer_id)
    name = chat.name or f"Чат #{chat.id}"
    return name, None


async def _primary_admin_id(db: AsyncSession, chat_id: int) -> int | None:
    """Lowest admin user_id, or mls creator, for legacy creator_id field."""
    res = await db.execute(
        select(chat_participants.c.user_id)
        .where(
            chat_participants.c.chat_id == int(chat_id),
            chat_participants.c.role == "admin",
        )
        .order_by(chat_participants.c.user_id.asc())
        .limit(1)
    )
    row = res.first()
    if row:
        return int(row[0])
    mls_res = await db.execute(
        select(MLSGroup.creator_id).where(MLSGroup.chat_id == int(chat_id))
    )
    cid = mls_res.scalar_one_or_none()
    return int(cid) if cid is not None else None


async def _chat_payload(
    db: AsyncSession,
    chat: Chat,
    for_user_id: int,
    mls_group: MLSGroup | None = None,
) -> dict:
    p_ids = await get_member_ids(db, chat.id)
    if mls_group is None:
        mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == chat.id))
        mls_group = mls_res.scalar_one_or_none()
    display_name, peer_id = await _display_name_for_user(db, chat, for_user_id, p_ids)
    creator_id = await _primary_admin_id(db, chat.id)
    my_role = None
    if chat.chat_type in ("group", "channel"):
        from app.services.groups import get_member_role

        my_role = await get_member_role(db, chat.id, for_user_id)
    return {
        "id": chat.id,
        "mls_group_id": mls_group.mls_group_id if mls_group else None,
        "creator_id": creator_id,
        "name": display_name,
        "chat_type": chat.chat_type,
        "participants": p_ids,
        "peer_id": peer_id,
        "created_at": chat.created_at,
        "my_role": my_role,
        "disappear_after_sec": getattr(chat, "disappear_after_sec", None) or None,
        "description": getattr(chat, "description", None),
        "is_public": bool(getattr(chat, "is_public", False)),
        "subscriber_count": (
            int(getattr(chat, "subscriber_count", 0) or len(p_ids))
            if chat.chat_type == "channel"
            else None
        ),
    }


@router.post("/", response_model=ChatResponse)
async def create_chat(
    data: ChatCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not data.participant_ids:
        raise HTTPException(400, "Укажите хотя бы одного участника")

    from app.services.privacy import is_blocked_either_way, can_start_chat, find_private_chat

    for pid in data.participant_ids:
        if int(pid) == int(current_user.id):
            continue
        if await is_blocked_either_way(db, current_user.id, int(pid)):
            raise HTTPException(403, "Нельзя создать чат: пользователь в блокировке")

    unique_others = {int(x) for x in data.participant_ids if int(x) != int(current_user.id)}
    if len(unique_others) == 1:
        target_id = next(iter(unique_others))
        # Уже существующий 1:1 чат всегда доступен: privacy ограничивает
        # только начало НОВОГО разговора, а не продолжение старого.
        existing_id = await find_private_chat(db, current_user.id, target_id)
        if existing_id is not None:
            existing_chat = await db.get(Chat, int(existing_id))
            if existing_chat is not None:
                mls_res = await db.execute(
                    select(MLSGroup).where(MLSGroup.chat_id == existing_chat.id)
                )
                return await _chat_payload(
                    db, existing_chat, current_user.id, mls_res.scalar_one_or_none()
                )
        target = await db.get(User, target_id)
        if target is not None and not await can_start_chat(db, current_user.id, target):
            raise HTTPException(
                403, "Пользователь ограничил, кто может писать ему первым"
            )

    all_ids = list(set([int(current_user.id)] + [int(x) for x in data.participant_ids]))
    if len(all_ids) > MAX_GROUP_MEMBERS:
        raise HTTPException(400, f"В группе максимум {MAX_GROUP_MEMBERS} участников")

    return await create_mls_based_chat(data, db, current_user)


async def create_mls_based_chat(
    data: ChatCreate,
    db: AsyncSession,
    current_user: User,
):
    """Создание чата + MLS-группы"""
    unique_others = [int(x) for x in data.participant_ids if int(x) != int(current_user.id)]
    # 1:1 private when exactly one other participant
    is_private = len(unique_others) == 1

    chat_name = None
    if is_private:
        result = await db.execute(
            select(User.username).where(User.id == unique_others[0])
        )
        username = result.scalar_one_or_none()
        chat_name = username or f"User_{unique_others[0]}"
    else:
        raw = (data.name or "").strip()
        chat_name = (
            raw[:100]
            if raw
            else f"Группа ({len(set([current_user.id] + list(data.participant_ids)))})"
        )

    chat = Chat(
        name=chat_name,
        chat_type="private" if is_private else "group",
    )
    db.add(chat)
    await db.flush()

    from app.schemas.mls import MLSGroupCreate

    mls_data = MLSGroupCreate(name=chat_name, participant_ids=data.participant_ids)
    mls_group = await mls_service.create_group(db, mls_data, current_user.id)
    mls_group.chat_id = chat.id
    await db.flush()

    all_participants = list(set([int(current_user.id)] + [int(x) for x in data.participant_ids]))
    for user_id in all_participants:
        role = "admin" if (not is_private and int(user_id) == int(current_user.id)) else "member"
        await db.execute(
            insert(chat_participants).values(
                chat_id=chat.id, user_id=user_id, role=role
            )
        )

    await db.commit()
    await db.refresh(chat)
    await db.refresh(mls_group)

    payload = await _chat_payload(db, chat, current_user.id, mls_group)

    for uid in all_participants:
        if int(uid) == int(current_user.id):
            continue
        peer_payload = await _chat_payload(db, chat, uid, mls_group)
        event = {
            "type": "chat_created",
            "chat": {
                **{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in peer_payload.items()},
            },
        }
        try:
            manager.join_chat(int(uid), int(chat.id))
            await manager.send_to_user(int(uid), event)
        except Exception as e:
            log.warning("chat_created notify %s: %s", uid, e)

    return payload


@router.get("/my", response_model=List[ChatResponse])
async def get_my_chats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Chat)
        .join(chat_participants, Chat.id == chat_participants.c.chat_id)
        .where(chat_participants.c.user_id == current_user.id)
        .order_by(Chat.created_at.desc())
    )
    user_chats = result.scalars().all()
    response = []
    for chat in user_chats:
        response.append(await _chat_payload(db, chat, current_user.id))
    return response


@router.get("/{chat_id}/members", response_model=List[ChatMemberResponse])
async def list_chat_members(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.services.groups import is_member

    if not await is_member(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не участник этого чата")

    p_res = await db.execute(
        select(chat_participants.c.user_id, chat_participants.c.role).where(
            chat_participants.c.chat_id == chat_id
        )
    )
    rows = p_res.all()
    role_map = {int(r[0]): (r[1] or "member") for r in rows}
    p_ids = list(role_map.keys())

    users = []
    if p_ids:
        u_res = await db.execute(select(User).where(User.id.in_(p_ids)))
        users = list(u_res.scalars().all())

    def sort_key(u):
        is_adm = role_map.get(int(u.id)) == "admin"
        return (not is_adm, u.username or "")

    return [
        ChatMemberResponse(
            id=u.id,
            username=u.username,
            full_name=u.full_name,
            avatar_url=u.avatar_url,
            is_admin=role_map.get(int(u.id)) == "admin",
            role=role_map.get(int(u.id), "member"),
        )
        for u in sorted(users, key=sort_key)
    ]


@router.post("/{chat_id}/members", response_model=ChatResponse)
async def add_chat_members(
    chat_id: int,
    data: ChatAddMembers,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Добавить участников в группу (любой admin)."""
    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    if chat.chat_type != "group":
        raise HTTPException(400, "Добавлять участников можно только в группу")

    await require_group_admin(db, chat_id, current_user.id)

    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == chat_id))
    mls_group = mls_res.scalar_one_or_none()

    existing = set(await get_member_ids(db, chat_id))
    total_after = len(existing | {int(x) for x in data.participant_ids})
    if total_after > MAX_GROUP_MEMBERS:
        raise HTTPException(400, f"В группе максимум {MAX_GROUP_MEMBERS} участников")

    from app.services.privacy import is_blocked_either_way

    added = []
    for pid in data.participant_ids:
        pid = int(pid)
        if pid in existing:
            continue
        if await is_blocked_either_way(db, current_user.id, pid):
            raise HTTPException(403, f"Пользователь {pid} в блокировке")
        u = await db.get(User, pid)
        if not u:
            raise HTTPException(404, f"Пользователь {pid} не найден")
        await db.execute(
            insert(chat_participants).values(
                chat_id=chat_id, user_id=pid, role="member"
            )
        )
        if mls_group:
            db.add(MLSGroupMember(mls_group_id=mls_group.id, user_id=pid))
        added.append(pid)
        existing.add(pid)

    await db.commit()
    payload = await _chat_payload(db, chat, current_user.id, mls_group)

    for uid in added:
        event = {
            "type": "chat_created",
            "chat": {
                "id": chat.id,
                "mls_group_id": payload["mls_group_id"],
                "creator_id": payload["creator_id"],
                "name": chat.name,
                "chat_type": chat.chat_type,
                "participants": payload["participants"],
                "peer_id": None,
                "created_at": chat.created_at.isoformat() if chat.created_at else None,
                "my_role": "member",
            },
        }
        try:
            manager.join_chat(int(uid), int(chat.id))
            await manager.send_to_user(int(uid), event)
        except Exception as e:
            log.warning("add_members notify %s: %s", uid, e)

    # notify existing members of roster change
    event_upd = {
        "type": "chat_members_updated",
        "chat_id": int(chat_id),
        "participants": list(existing),
        "added_user_ids": added,
    }
    for uid in existing:
        if uid in added:
            continue
        try:
            await manager.send_to_user(int(uid), event_upd)
        except Exception:
            pass

    return payload


@router.patch("/{chat_id}/members/{user_id}/role", response_model=ChatMemberResponse)
async def update_member_role(
    chat_id: int,
    user_id: int,
    data: ChatMemberRoleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Назначить / снять admin (только admin). Нельзя снять последнего admin."""
    chat = await db.get(Chat, chat_id)
    if not chat or chat.chat_type != "group":
        raise HTTPException(404, "Группа не найдена")

    await require_group_admin(db, chat_id, current_user.id)

    from app.services.groups import is_member, get_member_role

    if not await is_member(db, chat_id, user_id):
        raise HTTPException(404, "Участник не найден")

    new_role = data.role
    cur = await get_member_role(db, chat_id, user_id)
    if cur == new_role:
        pass
    elif new_role == "member" and cur == "admin":
        if await count_admins(db, chat_id) <= 1:
            raise HTTPException(400, "Нельзя снять последнего администратора")
        await set_member_role(db, chat_id, user_id, "member")
    else:
        await set_member_role(db, chat_id, user_id, new_role)

    # Sync primary creator_id for legacy clients
    primary = await _primary_admin_id(db, chat_id)
    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == chat_id))
    mls = mls_res.scalar_one_or_none()
    if mls and primary is not None:
        mls.creator_id = primary

    await db.commit()

    u = await db.get(User, int(user_id))
    role = await get_member_role(db, chat_id, user_id) or "member"

    # notify
    event = {
        "type": "chat_member_role",
        "chat_id": int(chat_id),
        "user_id": int(user_id),
        "role": role,
    }
    for uid in await get_member_ids(db, chat_id):
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass

    return ChatMemberResponse(
        id=u.id,
        username=u.username,
        full_name=u.full_name,
        avatar_url=u.avatar_url,
        is_admin=role == "admin",
        role=role,
    )


@router.patch("/{chat_id}", response_model=ChatResponse)
async def rename_chat(
    chat_id: int,
    data: ChatRename,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    if chat.chat_type != "group":
        raise HTTPException(400, "Переименовать можно только группу")

    await require_group_admin(db, chat_id, current_user.id)

    chat.name = data.name.strip()[:100]
    await db.commit()
    await db.refresh(chat)
    return await _chat_payload(db, chat, current_user.id)


@router.patch("/{chat_id}/disappear", response_model=ChatResponse)
async def set_chat_disappear(
    chat_id: int,
    data: ChatDisappearUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set default disappearing TTL for new messages in this chat."""
    from app.services.groups import is_member, get_member_role

    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    if not await is_member(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не участник этого чата")

    # Groups + channels: admin only; private 1:1: any participant
    if chat.chat_type == "group":
        role = await get_member_role(db, chat_id, current_user.id)
        if role != "admin":
            raise HTTPException(403, "Только админ может менять автоудаление")
    elif chat.chat_type == "channel":
        from app.services.channels import is_channel_admin
        if not await is_channel_admin(db, chat_id, current_user.id):
            raise HTTPException(403, "Только админ канала может менять автоудаление")

    sec = data.disappear_after_sec
    if sec is None or sec == 0:
        chat.disappear_after_sec = None
    else:
        if int(sec) not in DISAPPEAR_TTL_ALLOWED:
            raise HTTPException(
                400,
                "disappear_after_sec: 0/null или 30, 60, 300, 3600, 86400, 604800",
            )
        chat.disappear_after_sec = int(sec)
    await db.commit()
    await db.refresh(chat)
    return await _chat_payload(db, chat, current_user.id)


@router.delete("/{chat_id}/members/me", status_code=204)
async def leave_group(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Выйти из группы. Последний admin → promote следующего."""
    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    if chat.chat_type != "group":
        raise HTTPException(400, "Выйти можно только из группы")

    from app.services.groups import is_member

    if not await is_member(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не участник этого чата")

    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == chat_id))
    mls_group = mls_res.scalar_one_or_none()
    members = await get_member_ids(db, chat_id)

    new_admin = await ensure_admin_exists_after_leave(db, chat_id, current_user.id)
    remaining_before = [uid for uid in members if uid != int(current_user.id)]

    await remove_member_rows(db, chat_id, current_user.id, mls_group)

    if not remaining_before:
        if mls_group:
            await db.delete(mls_group)
        await db.delete(chat)
        await db.commit()
        try:
            await manager.force_leave_chat(int(current_user.id), int(chat_id))
        except Exception:
            pass
        return None

    await db.commit()
    try:
        await manager.force_leave_chat(int(current_user.id), int(chat_id))
    except Exception:
        pass

    event = {
        "type": "chat_members_updated",
        "chat_id": chat_id,
        "participants": remaining_before,
        "left_user_id": current_user.id,
        "new_admin_id": new_admin,
    }
    for uid in remaining_before:
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return None


@router.delete("/{chat_id}/members/{user_id}", status_code=204)
async def kick_group_member(
    chat_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Исключить участника (admin). Нельзя кикнуть последнего другого admin без demote — можно кикнуть admin если остаётся ≥1 admin."""
    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    if chat.chat_type != "group":
        raise HTTPException(400, "Только для групп")
    if int(user_id) == int(current_user.id):
        raise HTTPException(400, "Чтобы выйти, используйте leave")

    await require_group_admin(db, chat_id, current_user.id)

    from app.services.groups import is_member, get_member_role

    if not await is_member(db, chat_id, user_id):
        raise HTTPException(404, "Участник не найден")

    target_role = await get_member_role(db, chat_id, user_id)
    if target_role == "admin" and await count_admins(db, chat_id) <= 1:
        raise HTTPException(400, "Нельзя исключить последнего администратора")

    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == chat_id))
    mls_group = mls_res.scalar_one_or_none()

    await remove_member_rows(db, chat_id, int(user_id), mls_group)

    # Ban rejoin via invite until row cleared (MVP: permanent)
    from app.models.chat_kick import ChatKick
    await db.execute(
        sa_delete(ChatKick).where(
            ChatKick.chat_id == int(chat_id),
            ChatKick.user_id == int(user_id),
        )
    )
    db.add(ChatKick(chat_id=int(chat_id), user_id=int(user_id), kicked_by=int(current_user.id)))

    # Drop history-key envelope for kicked user (they must not keep offline history access via new device)
    if mls_group is not None:
        from app.models.mls import HistoryKeyEnvelope
        await db.execute(
            sa_delete(HistoryKeyEnvelope).where(
                HistoryKeyEnvelope.mls_group_id == mls_group.mls_group_id,
                HistoryKeyEnvelope.user_id == int(user_id),
            )
        )

    # Sync primary admin
    primary = await _primary_admin_id(db, chat_id)
    if mls_group and primary is not None:
        mls_group.creator_id = primary

    await db.commit()

    # Note: true MLS Remove commit requires WASM propose_and_commit_remove
    # (not in current openmls_wasm). Server ACL is source of truth; client
    # should drop local Group for the kicked user and stop encrypting to them.

    try:
        await manager.force_leave_chat(int(user_id), int(chat_id))
    except Exception:
        pass
    try:
        await manager.send_to_user(
            int(user_id),
            {
                "type": "removed_from_chat",
                "chat_id": int(chat_id),
                "reason": "kicked",
                "by_user_id": int(current_user.id),
                # Hint for client: drop live MLS group state
                "mls_drop": True,
            },
        )
    except Exception as e:
        log.warning("kick notify %s: %s", user_id, e)

    remaining = await get_member_ids(db, chat_id)
    event = {
        "type": "chat_members_updated",
        "chat_id": int(chat_id),
        "participants": remaining,
        "kicked_user_id": int(user_id),
        # Remaining members: if liveReady, ideally process Remove commit when WASM supports it
        "mls_remove_pending": True,
    }
    for uid in remaining:
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return None


# ---- Invite links ----

@router.post("/{chat_id}/invites", response_model=ChatInviteResponse)
async def create_invite(
    chat_id: int,
    data: ChatInviteCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.chat_type != "group":
        raise HTTPException(404, "Группа не найдена")
    await require_group_admin(db, chat_id, current_user.id)

    token = secrets.token_urlsafe(24)
    expires_at = None
    if data.expires_in_hours:
        expires_at = datetime.now(timezone.utc) + timedelta(hours=int(data.expires_in_hours))

    inv = ChatInvite(
        chat_id=chat_id,
        token=token,
        created_by=current_user.id,
        expires_at=expires_at,
        max_uses=data.max_uses,
        use_count=0,
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)

    return ChatInviteResponse(
        id=inv.id,
        chat_id=inv.chat_id,
        token=inv.token,
        invite_url=f"/?invite={inv.token}",
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        max_uses=inv.max_uses,
        use_count=inv.use_count or 0,
        revoked_at=inv.revoked_at,
    )


@router.get("/{chat_id}/invites", response_model=List[ChatInviteResponse])
async def list_invites(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    chat = await db.get(Chat, chat_id)
    if not chat or chat.chat_type != "group":
        raise HTTPException(404, "Группа не найдена")
    await require_group_admin(db, chat_id, current_user.id)

    res = await db.execute(
        select(ChatInvite)
        .where(ChatInvite.chat_id == chat_id, ChatInvite.revoked_at.is_(None))
        .order_by(ChatInvite.created_at.desc())
    )
    rows = list(res.scalars().all())
    return [
        ChatInviteResponse(
            id=i.id,
            chat_id=i.chat_id,
            token=i.token,
            invite_url=f"/?invite={i.token}",
            created_at=i.created_at,
            expires_at=i.expires_at,
            max_uses=i.max_uses,
            use_count=i.use_count or 0,
            revoked_at=i.revoked_at,
        )
        for i in rows
    ]


@router.delete("/{chat_id}/invites/{token}", status_code=204)
async def revoke_invite(
    chat_id: int,
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_group_admin(db, chat_id, current_user.id)
    res = await db.execute(
        select(ChatInvite).where(
            ChatInvite.chat_id == int(chat_id),
            ChatInvite.token == token,
        )
    )
    inv = res.scalar_one_or_none()
    if not inv:
        raise HTTPException(404, "Ссылка не найдена")
    inv.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    return None


@router.get("/invites/preview/{token}", response_model=ChatInvitePreview)
async def preview_invite(
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ChatInvite).where(ChatInvite.token == token))
    inv = res.scalar_one_or_none()
    if not inv:
        raise HTTPException(404, "Ссылка не найдена")
    chat = await db.get(Chat, inv.chat_id)
    if not chat:
        raise HTTPException(404, "Группа не найдена")
    now = datetime.now(timezone.utc)
    ok, detail = invite_is_valid(inv, now)
    n = await count_members(db, inv.chat_id)
    return ChatInvitePreview(
        chat_id=inv.chat_id,
        chat_name=chat.name or f"Группа #{chat.id}",
        member_count=n,
        valid=ok,
        detail=None if ok else detail,
    )


@router.post("/invites/join/{token}", response_model=ChatResponse)
async def join_via_invite(
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(
        select(ChatInvite).where(ChatInvite.token == token).with_for_update()
    )
    inv = res.scalar_one_or_none()
    if not inv:
        raise HTTPException(404, "Ссылка не найдена")

    now = datetime.now(timezone.utc)
    ok, detail = invite_is_valid(inv, now)
    if not ok:
        raise HTTPException(410, detail or "Ссылка недействительна")

    chat = await db.get(Chat, inv.chat_id)
    if not chat or chat.chat_type != "group":
        raise HTTPException(404, "Группа не найдена")

    from app.services.groups import is_member

    if await is_member(db, inv.chat_id, current_user.id):
        return await _chat_payload(db, chat, current_user.id)

    from app.models.chat_kick import ChatKick
    kicked = await db.execute(
        select(ChatKick).where(
            ChatKick.chat_id == inv.chat_id,
            ChatKick.user_id == current_user.id,
        )
    )
    if kicked.scalar_one_or_none():
        raise HTTPException(403, "Вас исключили из этой группы — повторный вход по ссылке запрещён")

    n = await count_members(db, inv.chat_id)
    if n >= MAX_GROUP_MEMBERS:
        raise HTTPException(400, f"В группе максимум {MAX_GROUP_MEMBERS} участников")

    from app.services.privacy import is_blocked_either_way

    # Block check against any admin (best-effort)
    admins_res = await db.execute(
        select(chat_participants.c.user_id).where(
            chat_participants.c.chat_id == inv.chat_id,
            chat_participants.c.role == "admin",
        )
    )
    for (aid,) in admins_res.all():
        if await is_blocked_either_way(db, current_user.id, int(aid)):
            raise HTTPException(403, "Нельзя вступить: блокировка с администратором")

    mls_res = await db.execute(select(MLSGroup).where(MLSGroup.chat_id == inv.chat_id))
    mls_group = mls_res.scalar_one_or_none()

    await db.execute(
        insert(chat_participants).values(
            chat_id=inv.chat_id, user_id=current_user.id, role="member"
        )
    )
    if mls_group:
        db.add(MLSGroupMember(mls_group_id=mls_group.id, user_id=current_user.id))

    inv.use_count = int(inv.use_count or 0) + 1
    await db.commit()

    payload = await _chat_payload(db, chat, current_user.id, mls_group)

    members = await get_member_ids(db, inv.chat_id)
    event = {
        "type": "chat_members_updated",
        "chat_id": int(inv.chat_id),
        "participants": members,
        "added_user_ids": [int(current_user.id)],
        "via_invite": True,
    }
    for uid in members:
        if int(uid) == int(current_user.id):
            continue
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass

    try:
        manager.join_chat(int(current_user.id), int(inv.chat_id))
        await manager.send_to_user(
            int(current_user.id),
            {
                "type": "chat_created",
                "chat": {
                    **{
                        k: (v.isoformat() if hasattr(v, "isoformat") else v)
                        for k, v in payload.items()
                    },
                },
            },
        )
    except Exception:
        pass

    return payload
