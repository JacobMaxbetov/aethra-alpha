"""Channels API: create, update, invite, subscribe/leave, key envelopes, admin."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, insert
from datetime import datetime, timezone, timedelta
from typing import List
import secrets
import logging

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.models.chat import Chat, chat_participants, ChatInvite, ChannelKeyEnvelope, ChannelKey
from app.models.user import User
from app.schemas.chat import (
    ChannelCreate,
    ChannelUpdate,
    ChatResponse,
    ChatMemberResponse,
    ChatMemberRoleUpdate,
    ChatInviteCreate,
    ChatInviteResponse,
    ChatInvitePreview,
    ChannelKeyEnvelopeBatch,
    ChannelKeyEnvelopeResponse,
    ChannelServerKeyUpload,
    ChannelServerKeyResponse,
)
from app.services.channels import (
    count_subscribers,
    get_subscriber_ids,
    require_channel,
    require_channel_admin,
    count_admins,
    set_member_role,
    ensure_admin_exists_after_leave,
    remove_subscriber,
    refresh_subscriber_count,
    check_subscriber_limit,
    get_member_role,
)
from app.services.groups import invite_is_valid
from app.ws_manager import manager

router = APIRouter(prefix="/channels", tags=["channels"])
log = logging.getLogger("aethra.channels")


async def _primary_admin_id(db: AsyncSession, chat_id: int) -> int | None:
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
    return int(row[0]) if row else None


async def _channel_payload(db: AsyncSession, chat: Chat, for_user_id: int) -> dict:
    p_ids = await get_subscriber_ids(db, chat.id)
    creator_id = await _primary_admin_id(db, chat.id)
    my_role = await get_member_role(db, chat.id, for_user_id)
    return {
        "id": chat.id,
        "mls_group_id": None,
        "creator_id": creator_id,
        "name": chat.name,
        "chat_type": "channel",
        "participants": p_ids,
        "peer_id": None,
        "created_at": chat.created_at,
        "my_role": my_role,
        "disappear_after_sec": getattr(chat, "disappear_after_sec", None) or None,
        "description": getattr(chat, "description", None),
        "is_public": bool(getattr(chat, "is_public", False)),
        "subscriber_count": int(getattr(chat, "subscriber_count", 0) or len(p_ids)),
    }


@router.post("/", response_model=ChatResponse)
async def create_channel(
    data: ChannelCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Укажите название канала")

    chat = Chat(
        name=name[:100],
        chat_type="channel",
        description=(data.description or "").strip()[:500] or None,
        is_public=False,
        subscriber_count=1,
    )
    db.add(chat)
    await db.flush()
    await db.execute(
        insert(chat_participants).values(
            chat_id=chat.id, user_id=current_user.id, role="admin"
        )
    )
    await db.commit()
    await db.refresh(chat)

    payload = await _channel_payload(db, chat, current_user.id)
    try:
        manager.join_chat(int(current_user.id), int(chat.id))
    except Exception as e:
        log.warning("create_channel join_chat: %s", e)
    return payload


@router.patch("/{chat_id}", response_model=ChatResponse)
async def update_channel(
    chat_id: int,
    data: ChannelUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    chat = await require_channel_admin(db, chat_id, current_user.id)
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Название не может быть пустым")
        chat.name = name[:100]
    if data.description is not None:
        desc = data.description.strip()
        chat.description = desc[:500] if desc else None
    await db.commit()
    await db.refresh(chat)
    payload = await _channel_payload(db, chat, current_user.id)
    event = {
        "type": "channel_updated",
        "chat_id": int(chat_id),
        "name": chat.name,
        "description": chat.description,
    }
    for uid in payload["participants"]:
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return payload


@router.get("/{chat_id}", response_model=ChatResponse)
async def get_channel(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    chat = await require_channel(db, chat_id)
    if not await get_member_role(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не подписаны на канал")
    return await _channel_payload(db, chat, current_user.id)


@router.get("/{chat_id}/members", response_model=List[ChatMemberResponse])
async def list_channel_members(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel(db, chat_id)
    if not await get_member_role(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не подписаны на канал")
    res = await db.execute(
        select(chat_participants.c.user_id, chat_participants.c.role).where(
            chat_participants.c.chat_id == int(chat_id)
        )
    )
    role_map = {int(r[0]): (r[1] or "member") for r in res.all()}
    if not role_map:
        return []
    users_res = await db.execute(select(User).where(User.id.in_(list(role_map.keys()))))
    users = users_res.scalars().all()
    out = []
    for u in users:
        role = role_map.get(int(u.id), "member")
        out.append(
            ChatMemberResponse(
                id=u.id,
                username=u.username,
                full_name=getattr(u, "full_name", None),
                avatar_url=getattr(u, "avatar_url", None),
                is_admin=role == "admin",
                role=role,
            )
        )
    out.sort(key=lambda m: (0 if m.role == "admin" else 1, m.id))
    return out


@router.patch("/{chat_id}/members/{user_id}/role", response_model=ChatMemberResponse)
async def update_channel_member_role(
    chat_id: int,
    user_id: int,
    data: ChatMemberRoleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel_admin(db, chat_id, current_user.id)
    target_role = await get_member_role(db, chat_id, user_id)
    if target_role is None:
        raise HTTPException(404, "Пользователь не подписан на канал")
    if data.role == "member" and target_role == "admin":
        if await count_admins(db, chat_id) <= 1:
            raise HTTPException(400, "Нельзя снять последнего администратора")
    await set_member_role(db, chat_id, user_id, data.role)
    await db.commit()
    u = await db.get(User, user_id)
    if not u:
        raise HTTPException(404, "Пользователь не найден")
    event = {
        "type": "channel_member_role",
        "chat_id": int(chat_id),
        "user_id": int(user_id),
        "role": data.role,
    }
    for uid in await get_subscriber_ids(db, chat_id):
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return ChatMemberResponse(
        id=u.id,
        username=u.username,
        full_name=getattr(u, "full_name", None),
        avatar_url=getattr(u, "avatar_url", None),
        is_admin=data.role == "admin",
        role=data.role,
    )


@router.post("/{chat_id}/invites", response_model=ChatInviteResponse)
async def create_channel_invite(
    chat_id: int,
    data: ChatInviteCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel_admin(db, chat_id, current_user.id)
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
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)
    return ChatInviteResponse(
        id=inv.id,
        chat_id=inv.chat_id,
        token=inv.token,
        invite_url=f"/?invite={token}",
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        max_uses=inv.max_uses,
        use_count=inv.use_count or 0,
        revoked_at=inv.revoked_at,
    )


@router.get("/invites/preview/{token}", response_model=ChatInvitePreview)
async def preview_channel_invite(
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ChatInvite).where(ChatInvite.token == token))
    inv = res.scalar_one_or_none()
    if not inv:
        return ChatInvitePreview(
            chat_id=0, chat_name="", member_count=0, valid=False, detail="Ссылка не найдена"
        )
    chat = await db.get(Chat, inv.chat_id)
    if not chat or chat.chat_type != "channel":
        return ChatInvitePreview(
            chat_id=0, chat_name="", member_count=0, valid=False, detail="Канал не найден"
        )
    now = datetime.now(timezone.utc)
    ok, detail = invite_is_valid(inv, now)
    count = await count_subscribers(db, chat.id)
    return ChatInvitePreview(
        chat_id=chat.id,
        chat_name=chat.name or f"Канал #{chat.id}",
        member_count=count,
        valid=ok,
        detail=None if ok else detail,
        chat_type="channel",
        description=getattr(chat, "description", None),
    )


@router.post("/invites/join/{token}", response_model=ChatResponse)
async def join_channel_by_invite(
    token: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    res = await db.execute(select(ChatInvite).where(ChatInvite.token == token))
    inv = res.scalar_one_or_none()
    if not inv:
        raise HTTPException(404, "Ссылка не найдена")
    chat = await require_channel(db, inv.chat_id)
    now = datetime.now(timezone.utc)
    ok, detail = invite_is_valid(inv, now)
    if not ok:
        raise HTTPException(400, detail or "Ссылка недействительна")
    existing = await get_member_role(db, chat.id, current_user.id)
    if existing is not None:
        return await _channel_payload(db, chat, current_user.id)
    await check_subscriber_limit(db, chat)
    await db.execute(
        insert(chat_participants).values(
            chat_id=chat.id, user_id=current_user.id, role="member"
        )
    )
    inv.use_count = int(inv.use_count or 0) + 1
    await refresh_subscriber_count(db, chat.id)
    await db.commit()
    await db.refresh(chat)
    payload = await _channel_payload(db, chat, current_user.id)
    try:
        manager.join_chat(int(current_user.id), int(chat.id))
        await manager.send_to_user(
            int(current_user.id),
            {"type": "chat_created", "chat": payload},
        )
    except Exception as e:
        log.warning("join_channel notify self: %s", e)
    event = {
        "type": "channel_subscriber_joined",
        "chat_id": int(chat.id),
        "user_id": int(current_user.id),
        "subscriber_count": payload["subscriber_count"],
    }
    for uid in payload["participants"]:
        if int(uid) == int(current_user.id):
            continue
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return payload


@router.post("/{chat_id}/leave")
async def leave_channel(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel(db, chat_id)
    role = await get_member_role(db, chat_id, current_user.id)
    if role is None:
        raise HTTPException(400, "Вы не подписаны на канал")
    if role == "admin":
        n_admins = await count_admins(db, chat_id)
        if n_admins <= 1:
            remaining = await count_subscribers(db, chat_id)
            if remaining > 1:
                await ensure_admin_exists_after_leave(db, chat_id, current_user.id)
    await remove_subscriber(db, chat_id, current_user.id)
    await refresh_subscriber_count(db, chat_id)
    await db.commit()
    try:
        await manager.force_leave_chat(int(current_user.id), int(chat_id))
        await manager.send_to_user(
            int(current_user.id),
            {"type": "removed_from_chat", "chat_id": int(chat_id)},
        )
    except Exception:
        pass
    event = {
        "type": "channel_subscriber_left",
        "chat_id": int(chat_id),
        "user_id": int(current_user.id),
    }
    for uid in await get_subscriber_ids(db, chat_id):
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return {"ok": True}


@router.delete("/{chat_id}/members/{user_id}")
async def kick_channel_member(
    chat_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel_admin(db, chat_id, current_user.id)
    if int(user_id) == int(current_user.id):
        raise HTTPException(400, "Используйте leave, чтобы выйти")
    target_role = await get_member_role(db, chat_id, user_id)
    if target_role is None:
        raise HTTPException(404, "Пользователь не подписан")
    if target_role == "admin" and await count_admins(db, chat_id) <= 1:
        raise HTTPException(400, "Нельзя исключить последнего администратора")
    await remove_subscriber(db, chat_id, user_id)
    await refresh_subscriber_count(db, chat_id)
    await db.commit()
    try:
        await manager.force_leave_chat(int(user_id), int(chat_id))
        await manager.send_to_user(
            int(user_id),
            {"type": "removed_from_chat", "chat_id": int(chat_id)},
        )
    except Exception:
        pass
    event = {
        "type": "channel_subscriber_left",
        "chat_id": int(chat_id),
        "user_id": int(user_id),
    }
    for uid in await get_subscriber_ids(db, chat_id):
        try:
            await manager.send_to_user(int(uid), event)
        except Exception:
            pass
    return {"ok": True}


_MAX_ENCRYPTED_KEY_LEN = 16_384


@router.post("/{chat_id}/key_envelopes")
async def upload_channel_key_envelopes(
    chat_id: int,
    data: ChannelKeyEnvelopeBatch,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel_admin(db, chat_id, current_user.id)
    allowed = await check_rate_limit(f"channel_keys_upload:{current_user.id}", 30, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много загрузок channel-key envelopes")
    subscriber_ids = set(await get_subscriber_ids(db, chat_id))
    inserted = 0
    updated = 0
    for env in data.envelopes:
        uid = int(env.user_id)
        if uid not in subscriber_ids:
            continue
        if len(env.encrypted_key) > _MAX_ENCRYPTED_KEY_LEN:
            raise HTTPException(400, "encrypted_key слишком большой")
        res = await db.execute(
            select(ChannelKeyEnvelope).where(
                ChannelKeyEnvelope.chat_id == int(chat_id),
                ChannelKeyEnvelope.user_id == uid,
                ChannelKeyEnvelope.key_version == int(env.key_version),
            )
        )
        existing = res.scalar_one_or_none()
        if existing:
            existing.encrypted_key = env.encrypted_key
            updated += 1
        else:
            db.add(
                ChannelKeyEnvelope(
                    chat_id=int(chat_id),
                    user_id=uid,
                    encrypted_key=env.encrypted_key,
                    key_version=int(env.key_version),
                )
            )
            inserted += 1
    await db.commit()
    return {"ok": True, "inserted": inserted, "updated": updated}


@router.get("/{chat_id}/key_envelopes/me", response_model=ChannelKeyEnvelopeResponse)
async def get_my_channel_key_envelope(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_channel(db, chat_id)
    if not await get_member_role(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не подписаны на канал")
    res = await db.execute(
        select(ChannelKeyEnvelope)
        .where(
            ChannelKeyEnvelope.chat_id == int(chat_id),
            ChannelKeyEnvelope.user_id == current_user.id,
        )
        .order_by(ChannelKeyEnvelope.key_version.desc())
        .limit(1)
    )
    env = res.scalar_one_or_none()
    if not env:
        raise HTTPException(404, "Конверт ключа канала ещё не выдан")
    return env


# --- Server-held channel key (offline distribution) ---

@router.put("/{chat_id}/crypto_key", response_model=ChannelServerKeyResponse)
async def put_channel_server_key(
    chat_id: int,
    data: ChannelServerKeyUpload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Admin uploads AES channel key so subscribers can fetch without admin online."""
    await require_channel_admin(db, chat_id, current_user.id)
    # basic sanity: base64 of 32 bytes ≈ 44 chars
    key_b64 = (data.key_b64 or "").strip()
    if len(key_b64) < 40 or len(key_b64) > 128:
        raise HTTPException(400, "Некорректный key_b64")

    res = await db.execute(select(ChannelKey).where(ChannelKey.chat_id == int(chat_id)))
    row = res.scalar_one_or_none()
    if row:
        row.key_b64 = key_b64
        row.key_version = int(data.key_version or 1)
        row.updated_by = current_user.id
    else:
        row = ChannelKey(
            chat_id=int(chat_id),
            key_b64=key_b64,
            key_version=int(data.key_version or 1),
            updated_by=current_user.id,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)
    return ChannelServerKeyResponse(
        chat_id=row.chat_id, key_b64=row.key_b64, key_version=row.key_version
    )


@router.get("/{chat_id}/crypto_key", response_model=ChannelServerKeyResponse)
async def get_channel_server_key(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Any subscriber may fetch the channel key (server-held distribution)."""
    await require_channel(db, chat_id)
    if not await get_member_role(db, chat_id, current_user.id):
        raise HTTPException(403, "Вы не подписаны на канал")
    res = await db.execute(select(ChannelKey).where(ChannelKey.chat_id == int(chat_id)))
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Ключ канала ещё не опубликован админом")
    return ChannelServerKeyResponse(
        chat_id=row.chat_id, key_b64=row.key_b64, key_version=row.key_version
    )


@router.post("/{chat_id}/crypto_key/rotate", response_model=ChannelServerKeyResponse)
async def rotate_channel_server_key(
    chat_id: int,
    data: ChannelServerKeyUpload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Admin rotates channel AES key. Bumps key_version; subscribers must re-fetch.

    Old messages remain readable only if clients kept the previous key locally.
    New messages use the new key only.
    """
    await require_channel_admin(db, chat_id, current_user.id)
    key_b64 = (data.key_b64 or "").strip()
    if len(key_b64) < 40 or len(key_b64) > 128:
        raise HTTPException(400, "Некорректный key_b64")

    res = await db.execute(select(ChannelKey).where(ChannelKey.chat_id == int(chat_id)))
    row = res.scalar_one_or_none()
    if row:
        new_ver = int(row.key_version or 1) + 1
        row.key_b64 = key_b64
        row.key_version = new_ver
        row.updated_by = current_user.id
    else:
        new_ver = int(data.key_version or 1)
        row = ChannelKey(
            chat_id=int(chat_id),
            key_b64=key_b64,
            key_version=new_ver,
            updated_by=current_user.id,
        )
        db.add(row)
    await db.commit()
    await db.refresh(row)

    # Notify online subscribers to re-fetch key
    try:
        event = {
            "type": "channel_key_rotated",
            "chat_id": int(chat_id),
            "key_version": row.key_version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = await get_subscriber_ids(db, chat_id)
        await manager._fanout(targets, event, chat_scope=int(chat_id), exclude=[])
    except Exception as e:
        log.warning("channel_key_rotated broadcast: %s", e)

    return ChannelServerKeyResponse(
        chat_id=row.chat_id, key_b64=row.key_b64, key_version=row.key_version
    )

