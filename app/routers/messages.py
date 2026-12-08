from datetime import datetime, timezone, timedelta
from typing import List
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, or_
from sqlalchemy.exc import IntegrityError

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.core import metrics

log = logging.getLogger("aethra.messages")
from app.models.message import Message
from app.models.reaction import MessageReaction
from app.models.chat import chat_participants, Chat
from app.models.user import User
from app.schemas.message import (
    MessageCreate,
    MessageResponse,
    MessageEdit,
    ReactionToggle,
    ALLOWED_REACTION_EMOJIS,
)
from app.services.mls_service import mls_service
from app.ws_manager import manager
from app.services.push_service import notify_chat_members
from app.services.privacy import is_blocked_either_way

router = APIRouter(tags=["messages"])

MAX_PINS_PER_CHAT = 5


async def _expires_at_for_chat(db: AsyncSession, chat_id: int):
    """Apply chat.disappear_after_sec if set."""
    chat = await db.get(Chat, int(chat_id))
    if not chat:
        return None
    sec = getattr(chat, "disappear_after_sec", None) or 0
    if sec <= 0:
        return None
    return datetime.now(timezone.utc) + timedelta(seconds=int(sec))


async def _reject_if_blocked_in_chat(db: AsyncSession, chat_id: int, user_id: int) -> None:
    """В private 1:1: если любой участник заблокировал другого — не даём писать."""
    p_res = await db.execute(
        select(chat_participants.c.user_id).where(chat_participants.c.chat_id == chat_id)
    )
    peers = [int(r[0]) for r in p_res.all() if int(r[0]) != int(user_id)]
    if len(peers) == 1:
        if await is_blocked_either_way(db, user_id, peers[0]):
            raise HTTPException(403, detail="Переписка заблокирована")


async def _require_chat_member(db: AsyncSession, chat_id: int, user_id: int) -> None:
    result = await db.execute(
        select(chat_participants).where(
            chat_participants.c.chat_id == chat_id,
            chat_participants.c.user_id == user_id,
        )
    )
    if not result.first():
        raise HTTPException(status_code=403, detail="Вы не участник этого чата")


async def _require_pin_permission(db: AsyncSession, chat_id: int, user_id: int) -> None:
    """1:1/group: any member; channel: admin only."""
    from app.models.chat import Chat
    chat = await db.get(Chat, chat_id)
    if not chat:
        raise HTTPException(404, "Чат не найден")
    await _require_chat_member(db, chat_id, user_id)
    if getattr(chat, "chat_type", None) == "channel":
        from app.services.channels import is_channel_admin
        if not await is_channel_admin(db, chat_id, user_id):
            raise HTTPException(403, "Только админ канала может закреплять сообщения")


@router.post("/", response_model=MessageResponse)
async def send_message(
    data: MessageCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _require_chat_member(db, data.chat_id, current_user.id)
    await _reject_if_blocked_in_chat(db, data.chat_id, current_user.id)

    # Channels: only admins may publish
    chat = await db.get(Chat, int(data.chat_id))
    if chat and getattr(chat, "chat_type", None) == "channel":
        from app.services.channels import is_channel_admin
        if not await is_channel_admin(db, data.chat_id, current_user.id):
            raise HTTPException(403, "Только администратор канала может публиковать")

    allowed = await check_rate_limit(f"msg_send:{current_user.id}", 120, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много сообщений")

    client_msg_id = None
    if data.client_msg_id:
        client_msg_id = str(data.client_msg_id).strip()[:64] or None
    if client_msg_id:
        existing = await db.execute(
            select(Message).where(
                Message.from_user_id == current_user.id,
                Message.client_msg_id == client_msg_id,
            )
        )
        prev = existing.scalar_one_or_none()
        if prev is not None:
            return prev

    expires_at = await _expires_at_for_chat(db, data.chat_id)
    msg = Message(
        chat_id=data.chat_id,
        from_user_id=current_user.id,
        encrypted_payload=data.encrypted_payload,
        nonce=data.nonce,
        message_type=data.message_type,
        history_payload=data.history_payload,
        history_nonce=data.history_nonce,
        reply_to_id=data.reply_to_id,
        client_msg_id=client_msg_id,
        forwarded_from_message_id=data.forwarded_from_message_id,
        forwarded_from_chat_id=data.forwarded_from_chat_id,
        expires_at=expires_at,
    )
    db.add(msg)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        if client_msg_id:
            existing = await db.execute(
                select(Message).where(
                    Message.from_user_id == current_user.id,
                    Message.client_msg_id == client_msg_id,
                )
            )
            prev = existing.scalar_one_or_none()
            if prev is not None:
                return prev
        raise
    await db.refresh(msg)
    return msg


@router.post("/message/{message_id}/status")
async def update_message_status(
    message_id: int,
    status: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")

    await _require_chat_member(db, msg.chat_id, current_user.id)

    updated = False
    now = datetime.now(timezone.utc)

    if status == "delivered" and not msg.delivered_at:
        msg.status = "delivered"
        msg.delivered_at = now
        updated = True
    elif status == "read" and not msg.read_at:
        msg.status = "read"
        msg.read_at = now
        updated = True

    if updated:
        await db.commit()
        await db.refresh(msg)
        if status == "read":
            try:
                await manager.broadcast_message_read(
                    message_id=msg.id,
                    chat_id=msg.chat_id,
                    reader_user_id=current_user.id,
                )
            except Exception as e:
                log.warning("broadcast read: %s", e)

    return {"status": "updated", "message_id": message_id, "new_status": msg.status}


@router.get("/chat/{chat_id}", response_model=List[MessageResponse])
async def get_chat_history(
    chat_id: int,
    limit: int = Query(100, ge=1, le=200),
    after_id: int | None = None,
    before_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """История чата.
    after_id — id > after_id (poll-sync, ascending).
    before_id — id < before_id (page older, newest-first then reversed).
    """
    await _require_chat_member(db, chat_id, current_user.id)

    q = select(Message).where(Message.chat_id == chat_id)
    if after_id is not None:
        q = q.where(Message.id > int(after_id)).order_by(Message.id.asc()).limit(limit)
        result = await db.execute(q)
        return list(result.scalars().all())
    if before_id is not None:
        q = q.where(Message.id < int(before_id)).order_by(desc(Message.id)).limit(limit)
        result = await db.execute(q)
        messages = list(result.scalars().all())
        return list(reversed(messages))

    result = await db.execute(
        q.order_by(desc(Message.created_at)).limit(limit)
    )
    messages = result.scalars().all()
    return list(reversed(messages))


@router.patch("/message/{message_id}", response_model=MessageResponse)
async def edit_message(
    message_id: int,
    data: MessageEdit,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Автор заменяет ciphertext (и history_*) — plaintext сервер не видит."""
    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")
    if msg.from_user_id != current_user.id:
        raise HTTPException(403, "Можно редактировать только свои сообщения")
    if msg.is_deleted:
        raise HTTPException(400, "Удалённое сообщение нельзя редактировать")

    await _require_chat_member(db, msg.chat_id, current_user.id)

    msg.encrypted_payload = data.encrypted_payload
    if data.history_payload is not None:
        msg.history_payload = data.history_payload
    if data.history_nonce is not None:
        msg.history_nonce = data.history_nonce
    if data.message_type is not None:
        msg.message_type = data.message_type
    msg.edited_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(msg)

    try:
        await manager.broadcast_message_edited(
            chat_id=msg.chat_id,
            message_id=msg.id,
            from_user_id=current_user.id,
            payload=msg.encrypted_payload,
            history_payload=msg.history_payload,
            history_nonce=msg.history_nonce,
            edited_at=msg.edited_at.isoformat() if msg.edited_at else None,
            message_type=msg.message_type,
        )
    except Exception as e:
        log.warning("broadcast edit: %s", e)

    return msg


@router.delete("/message/{message_id}")
async def delete_message(
    message_id: int,
    scope: str = Query("all", description="all = для всех (soft-delete), me = только локально (клиент)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    scope=all — soft-delete на сервере (is_deleted=1), ciphertext остаётся,
    но клиенты показывают «Сообщение удалено». Только автор.
    scope=me — no-op на сервере (клиент прячет у себя); отвечаем 204.
    """
    if scope == "me":
        return {"status": "ok", "scope": "me", "message_id": message_id}

    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")
    if msg.from_user_id != current_user.id:
        raise HTTPException(403, "Удалить для всех может только автор")

    await _require_chat_member(db, msg.chat_id, current_user.id)

    if not msg.is_deleted:
        msg.is_deleted = 1
        # Crypto-shred: ciphertext с сервера убираем — остаётся только tombstone.
        # Бэкапы БД до delete по-прежнему могут содержать старый ciphertext.
        msg.encrypted_payload = ""
        msg.history_payload = None
        msg.history_nonce = None
        msg.nonce = None
        await db.commit()
        await db.refresh(msg)

    try:
        await manager.broadcast_message_deleted(
            chat_id=msg.chat_id,
            message_id=msg.id,
            from_user_id=current_user.id,
        )
    except Exception as e:
        log.warning("broadcast delete: %s", e)

    return {"status": "deleted", "scope": "all", "message_id": message_id}


@router.post("/mls/relay")
async def relay_mls_message(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mls_group_id = data.get("mls_group_id")
    chat_id = data.get("chat_id")
    payload = data.get("payload")
    message_type = data.get("message_type", "application")
    reply_to_id = data.get("reply_to_id")

    if not mls_group_id or not chat_id or not payload:
        raise HTTPException(400, "Отсутствуют обязательные поля")
    if not isinstance(payload, str) or len(payload) > 262_144:
        raise HTTPException(413, "payload слишком большой")
    hp = data.get("history_payload")
    if hp is not None and (not isinstance(hp, str) or len(hp) > 262_144):
        raise HTTPException(413, "history_payload слишком большой")

    allowed = await check_rate_limit(f"msg_relay:{current_user.id}", 120, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много сообщений")

    if not await mls_service.is_user_in_group(db, mls_group_id, current_user.id):
        raise HTTPException(403, "Вы не участник MLS-группы")

    # chat_participants — основной ACL (kick/leave); MLS-member мог рассинхронизироваться
    await _require_chat_member(db, int(chat_id), current_user.id)
    await _reject_if_blocked_in_chat(db, int(chat_id), current_user.id)

    if reply_to_id is not None:
        try:
            reply_to_id = int(reply_to_id)
        except (TypeError, ValueError):
            reply_to_id = None
        if reply_to_id is not None:
            parent = await db.execute(select(Message).where(Message.id == reply_to_id))
            parent_msg = parent.scalar_one_or_none()
            if not parent_msg or parent_msg.chat_id != chat_id:
                reply_to_id = None

    client_msg_id = data.get("client_msg_id")
    if client_msg_id is not None:
        client_msg_id = str(client_msg_id).strip()[:64] or None

    # Идемпотентность outbox: тот же client_msg_id от того же user → вернуть существующую
    if client_msg_id:
        existing = await db.execute(
            select(Message).where(
                Message.from_user_id == current_user.id,
                Message.client_msg_id == client_msg_id,
            )
        )
        prev = existing.scalar_one_or_none()
        if prev is not None:
            metrics.incr("relay_duplicates_total")
            return {
                "status": "accepted",
                "id": prev.id,
                "message_id": prev.id,
                "mls_group_id": mls_group_id,
                "chat_id": chat_id,
                "from_user_id": current_user.id,
                "payload": prev.encrypted_payload,
                "message_status": prev.status or "sent",
                "reply_to_id": prev.reply_to_id,
                "client_msg_id": client_msg_id,
                "duplicate": True,
                "expires_at": prev.expires_at.isoformat() if prev.expires_at else None,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    fwd_mid = data.get("forwarded_from_message_id")
    fwd_cid = data.get("forwarded_from_chat_id")
    try:
        fwd_mid = int(fwd_mid) if fwd_mid is not None else None
    except (TypeError, ValueError):
        fwd_mid = None
    try:
        fwd_cid = int(fwd_cid) if fwd_cid is not None else None
    except (TypeError, ValueError):
        fwd_cid = None

    expires_at = await _expires_at_for_chat(db, int(chat_id))
    msg = Message(
        chat_id=chat_id,
        from_user_id=current_user.id,
        encrypted_payload=payload,
        message_type=message_type,
        status="sent",
        history_payload=data.get("history_payload"),
        history_nonce=data.get("history_nonce"),
        reply_to_id=reply_to_id,
        client_msg_id=client_msg_id,
        forwarded_from_message_id=fwd_mid,
        forwarded_from_chat_id=fwd_cid,
        expires_at=expires_at,
    )
    db.add(msg)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        # гонка unique constraint — повторно прочитать
        if client_msg_id:
            existing = await db.execute(
                select(Message).where(
                    Message.from_user_id == current_user.id,
                    Message.client_msg_id == client_msg_id,
                )
            )
            prev = existing.scalar_one_or_none()
            if prev is not None:
                metrics.incr("relay_duplicates_total")
                return {
                    "status": "accepted",
                    "id": prev.id,
                    "message_id": prev.id,
                    "mls_group_id": mls_group_id,
                    "chat_id": chat_id,
                    "from_user_id": current_user.id,
                    "payload": prev.encrypted_payload,
                    "message_status": prev.status or "sent",
                    "reply_to_id": prev.reply_to_id,
                    "client_msg_id": client_msg_id,
                    "duplicate": True,
                    "expires_at": prev.expires_at.isoformat() if prev.expires_at else None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
        raise
    await db.refresh(msg)
    metrics.incr("relay_messages_total")

    # Участники из БД — источник истины для live-доставки
    p_res = await db.execute(
        select(chat_participants.c.user_id).where(
            chat_participants.c.chat_id == int(chat_id)
        )
    )
    p_ids = [int(r[0]) for r in p_res.all()]

    # Подписать local-online участников на чат (на случай если client join пропустил).
    # is_online() — local worker only; Redis presence used elsewhere via is_online_async.
    for uid in p_ids:
        if manager.is_online(uid):
            manager.join_chat(uid, int(chat_id))

    await manager.broadcast_mls_message(
        chat_id=int(chat_id),
        mls_group_id=mls_group_id,
        message_id=msg.id,
        from_user_id=current_user.id,
        payload=payload,
        message_type=message_type,
        history_payload=data.get("history_payload"),
        history_nonce=data.get("history_nonce"),
        reply_to_id=reply_to_id,
        recipient_ids=p_ids,
    )

    # Web Push: только application-сообщения, без plaintext
    if message_type in (None, "application", "text"):
        try:
            await notify_chat_members(
                db, int(chat_id), p_ids, sender_id=current_user.id, body="Новое сообщение"
            )
        except Exception as e:
            log.warning("push notify: %s", e)

    return {
        "status": "accepted",
        "id": msg.id,
        "message_id": msg.id,
        "mls_group_id": mls_group_id,
        "chat_id": chat_id,
        "from_user_id": current_user.id,
        "payload": payload,
        "message_status": "sent",
        "reply_to_id": reply_to_id,
        "client_msg_id": client_msg_id,
        "forwarded_from_message_id": fwd_mid,
        "forwarded_from_chat_id": fwd_cid,
        "expires_at": msg.expires_at.isoformat() if msg.expires_at else None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _aggregate_reactions(rows: list, current_user_id: int) -> list[dict]:
    """Group reaction rows into [{emoji, count, user_ids, me}]."""
    by_emoji: dict[str, list[int]] = {}
    for r in rows:
        by_emoji.setdefault(r.emoji, []).append(int(r.user_id))
    out = []
    for emoji, uids in sorted(by_emoji.items(), key=lambda x: (-len(x[1]), x[0])):
        out.append({
            "emoji": emoji,
            "count": len(uids),
            "user_ids": uids,
            "me": int(current_user_id) in uids,
        })
    return out


@router.post("/message/{message_id}/reactions")
async def toggle_reaction(
    message_id: int,
    data: ReactionToggle,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle reaction: add if missing, remove if present (same emoji)."""
    emoji = (data.emoji or "").strip()
    if emoji not in ALLOWED_REACTION_EMOJIS:
        raise HTTPException(400, "Недопустимый emoji для реакции")

    allowed = await check_rate_limit(f"msg_react:{current_user.id}", 60, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много реакций")

    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg or msg.is_deleted:
        raise HTTPException(404, "Сообщение не найдено")

    await _require_chat_member(db, msg.chat_id, current_user.id)

    existing = await db.execute(
        select(MessageReaction).where(
            MessageReaction.message_id == message_id,
            MessageReaction.user_id == current_user.id,
            MessageReaction.emoji == emoji,
        )
    )
    row = existing.scalar_one_or_none()
    action = "removed"
    if row is not None:
        await db.delete(row)
        await db.commit()
    else:
        db.add(MessageReaction(
            message_id=message_id,
            chat_id=msg.chat_id,
            user_id=current_user.id,
            emoji=emoji,
        ))
        try:
            await db.commit()
            action = "added"
        except IntegrityError:
            # concurrent double-toggle — treat as already present
            await db.rollback()
            action = "added"

    all_rows = (
        await db.execute(
            select(MessageReaction).where(MessageReaction.message_id == message_id)
        )
    ).scalars().all()
    summary = _aggregate_reactions(list(all_rows), current_user.id)

    try:
        await manager.broadcast_reaction(
            chat_id=msg.chat_id,
            message_id=message_id,
            user_id=current_user.id,
            emoji=emoji,
            action=action,
            reactions=summary,
        )
    except Exception as e:
        log.warning("broadcast reaction: %s", e)

    return {
        "status": action,
        "message_id": message_id,
        "chat_id": msg.chat_id,
        "emoji": emoji,
        "reactions": summary,
    }


@router.get("/message/{message_id}/reactions")
async def get_message_reactions(
    message_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg or msg.is_deleted:
        raise HTTPException(404, "Сообщение не найдено")
    await _require_chat_member(db, msg.chat_id, current_user.id)

    rows = (
        await db.execute(
            select(MessageReaction).where(MessageReaction.message_id == message_id)
        )
    ).scalars().all()
    return {
        "message_id": message_id,
        "chat_id": msg.chat_id,
        "reactions": _aggregate_reactions(list(rows), current_user.id),
    }


@router.get("/chat/{chat_id}/reactions")
async def get_chat_reactions(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """All reactions in a chat (for bulk hydrate after open)."""
    await _require_chat_member(db, chat_id, current_user.id)
    rows = (
        await db.execute(
            select(MessageReaction)
            .join(Message, Message.id == MessageReaction.message_id)
            .where(
                MessageReaction.chat_id == chat_id,
                Message.chat_id == chat_id,
                Message.is_deleted == 0,
            )
        )
    ).scalars().all()
    by_msg: dict[int, list] = {}
    for r in rows:
        by_msg.setdefault(int(r.message_id), []).append(r)
    return {
        "chat_id": chat_id,
        "messages": {
            str(mid): _aggregate_reactions(lst, current_user.id)
            for mid, lst in by_msg.items()
        },
    }


@router.post("/message/{message_id}/pin")
async def pin_message(
    message_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Pin message (max MAX_PINS_PER_CHAT). Channels: admin only."""
    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg or msg.is_deleted:
        raise HTTPException(404, "Сообщение не найдено")
    await _require_pin_permission(db, msg.chat_id, current_user.id)

    if msg.pinned_at is not None:
        return {
            "status": "already_pinned",
            "message_id": msg.id,
            "chat_id": msg.chat_id,
            "pinned_at": msg.pinned_at.isoformat() if msg.pinned_at else None,
        }

    cnt = await db.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.chat_id == msg.chat_id,
            Message.pinned_at.isnot(None),
        )
    )
    if int(cnt or 0) >= MAX_PINS_PER_CHAT:
        raise HTTPException(
            400, f"В чате максимум {MAX_PINS_PER_CHAT} закреплённых сообщений"
        )

    msg.pinned_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(msg)

    try:
        await manager.broadcast_message_pinned(
            chat_id=msg.chat_id,
            message_id=msg.id,
            pinned=True,
            pinned_at=msg.pinned_at.isoformat() if msg.pinned_at else None,
            by_user_id=current_user.id,
        )
    except Exception as e:
        log.warning("broadcast pin: %s", e)

    return {
        "status": "pinned",
        "message_id": msg.id,
        "chat_id": msg.chat_id,
        "pinned_at": msg.pinned_at.isoformat() if msg.pinned_at else None,
    }


@router.delete("/message/{message_id}/pin")
async def unpin_message(
    message_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Message).where(Message.id == message_id))
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(404, "Сообщение не найдено")
    await _require_pin_permission(db, msg.chat_id, current_user.id)

    if msg.pinned_at is None:
        return {"status": "not_pinned", "message_id": msg.id, "chat_id": msg.chat_id}

    msg.pinned_at = None
    await db.commit()

    try:
        await manager.broadcast_message_pinned(
            chat_id=msg.chat_id,
            message_id=msg.id,
            pinned=False,
            pinned_at=None,
            by_user_id=current_user.id,
        )
    except Exception as e:
        log.warning("broadcast unpin: %s", e)

    return {"status": "unpinned", "message_id": msg.id, "chat_id": msg.chat_id}


@router.get("/chat/{chat_id}/pins")
async def list_pinned_messages(
    chat_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _require_chat_member(db, chat_id, current_user.id)
    res = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.pinned_at.isnot(None),
            Message.is_deleted == 0,
            # Исчезающее сообщение не должно висеть в закреплённых после TTL.
            or_(
                Message.expires_at.is_(None),
                Message.expires_at > datetime.now(timezone.utc),
            ),
        )
        .order_by(Message.pinned_at.desc())
        .limit(MAX_PINS_PER_CHAT)
    )
    rows = list(res.scalars().all())
    return {
        "chat_id": chat_id,
        "pins": [
            {
                "message_id": m.id,
                "pinned_at": m.pinned_at.isoformat() if m.pinned_at else None,
                "from_user_id": m.from_user_id,
                "message_type": m.message_type,
                "is_deleted": m.is_deleted,
                "expires_at": m.expires_at.isoformat() if m.expires_at else None,
            }
            for m in rows
        ],
    }
