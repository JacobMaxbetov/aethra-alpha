import asyncio
import logging
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.ws_manager import manager
from app.core.security import decode_access_token
from app.core.rate_limit import check_rate_limit
from datetime import datetime, timezone

router = APIRouter()
log = logging.getLogger("aethra.websocket")

AUTH_TIMEOUT_SECONDS = 10
# Per-user sliding window (Redis-backed, shared across workers + tabs).
# 80 events / 10s covers typing + presence + mls fan-out without enabling flood.
_WS_RATE_LIMIT = 80
_WS_RATE_WINDOW = 10  # seconds (int for Redis TTL)
_WS_MAX_TEXT_BYTES = 64 * 1024


async def get_current_user_id(websocket: WebSocket):
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        await websocket.close(code=4001, reason="Auth timeout")
        return None

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        await websocket.close(code=4001, reason="Expected auth message")
        return None

    if data.get("type") != "auth" or not data.get("token"):
        await websocket.close(code=4001, reason="Missing token")
        return None

    user_id = await decode_access_token(data["token"])
    if not user_id:
        await websocket.close(code=4002, reason="Invalid token")
        return None

    return user_id


async def _user_is_chat_member(user_id: int, chat_id: int) -> bool:
    """ACL: тот же критерий, что HTTP _require_chat_member — строка в chat_participants."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.models.chat import chat_participants

    try:
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(chat_participants.c.chat_id).where(
                    chat_participants.c.chat_id == int(chat_id),
                    chat_participants.c.user_id == int(user_id),
                ).limit(1)
            )
            return res.first() is not None
    except Exception as e:
        log.warning("chat membership check failed: %s", e)
        return False


async def _subscribe_user_to_all_chats(user_id: int) -> None:
    """Серверная подписка на все чаты — live-доставка не зависит от клиента.
    Список chat_id берётся только из БД (уже фильтр по user_id) — клиентский
    join_chat отдельно проверяется через _user_is_chat_member.
    """
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.models.chat import chat_participants

    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(chat_participants.c.chat_id).where(
                chat_participants.c.user_id == user_id
            )
        )
        chat_ids = [int(r[0]) for r in res.all()]
    for cid in chat_ids:
        manager.join_chat(user_id, int(cid))
    if chat_ids:
        log.info("User %s server-subscribed to %s chats", user_id, len(chat_ids))


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # ВАЖНО: get_current_user_id уже сам вызывает websocket.accept() (нужно
    # принять соединение, прежде чем можно получать сообщения для аутентификации).
    user_id = await get_current_user_id(websocket)
    if user_id is None:
        return

    # Request-id для логов этого WS-соединения (asyncio-таск копирует контекст,
    # поэтому id не утекает в другие соединения; сброс не нужен).
    import uuid as _uuid
    from app.core.observability import request_id_ctx as _rid_ctx
    _rid_ctx.set(f"ws-{_uuid.uuid4().hex[:12]}")

    await manager.connect(websocket, user_id, already_accepted=True)
    try:
        from app.core.database import AsyncSessionLocal
        from app.services.privacy import touch_last_seen
        async with AsyncSessionLocal() as _db:
            await touch_last_seen(_db, user_id)
    except Exception as _e:
        log.warning("touch_last_seen: %s", _e)
    # Подписать на ВСЕ чаты пользователя сразу (не ждать client joinAllChats)
    try:
        await _subscribe_user_to_all_chats(user_id)
    except Exception as e:
        log.warning("subscribe all chats for %s: %s", user_id, e)

    try:
        while True:
            # Cap frame size before JSON parse (DoS / memory).
            try:
                raw_msg = await websocket.receive()
            except WebSocketDisconnect:
                raise
            if raw_msg.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect()
            text = raw_msg.get("text")
            if text is None:
                # binary frames not used by protocol
                continue
            if len(text.encode("utf-8")) > _WS_MAX_TEXT_BYTES:
                try:
                    await websocket.send_json({
                        "type": "error",
                        "code": "payload_too_large",
                        "detail": f"WS-сообщение больше {_WS_MAX_TEXT_BYTES} байт",
                    })
                except Exception:
                    pass
                continue
            try:
                data = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                try:
                    await websocket.send_json({
                        "type": "error",
                        "code": "invalid_json",
                        "detail": "Ожидался JSON",
                    })
                except Exception:
                    pass
                continue
            if not isinstance(data, dict):
                continue

            # Per-user Redis limit (all tabs/workers share one bucket).
            # Fail-closed when Redis is down for ws_* keys (see rate_limit.py).
            allowed = await check_rate_limit(
                f"ws_user:{user_id}", _WS_RATE_LIMIT, _WS_RATE_WINDOW
            )
            if not allowed:
                try:
                    await websocket.send_json({
                        "type": "error",
                        "code": "rate_limited",
                        "detail": "Слишком много WS-событий",
                    })
                except Exception:
                    pass
                continue
            message_type = data.get("type")

            # === REAL-TIME CHAT PRESENCE ===
            # Security fix: join_chat раньше принимал любой chat_id без сверки с БД —
            # любой auth-пользователь мог подписаться на чужой чат и получать
            # ciphertext/метаданные/typing/read через in-memory chat_participants.
            if message_type == "join_chat":
                chat_id = data.get("chat_id")
                if chat_id is not None:
                    try:
                        chat_id = int(chat_id)
                    except (TypeError, ValueError):
                        chat_id = None
                    if chat_id is not None:
                        if await _user_is_chat_member(user_id, chat_id):
                            manager.join_chat(user_id, chat_id)
                        else:
                            try:
                                await websocket.send_json({
                                    "type": "error",
                                    "code": "not_a_member",
                                    "chat_id": chat_id,
                                    "detail": "Вы не участник этого чата",
                                })
                            except Exception:
                                pass

            elif message_type == "leave_chat":
                chat_id = data.get("chat_id")
                if chat_id is not None:
                    try:
                        chat_id = int(chat_id)
                    except (TypeError, ValueError):
                        chat_id = None
                    if chat_id is not None:
                        # leave разрешаем без ACL: выйти из подписки, на которой
                        # вас уже нет — no-op; лишняя проверка только для логов.
                        manager.leave_chat(user_id, chat_id)

            elif message_type in ("presence", "heartbeat", "ping"):
                # Клиентский heartbeat: обновляем last_seen_at, чтобы offline
                # порог и UI «был(а) …» опирались на сервер, а не только на
                # момент connect. Также продлеваем Redis presence TTL.
                try:
                    from app.core.database import AsyncSessionLocal
                    from app.services.privacy import touch_last_seen
                    async with AsyncSessionLocal() as _db:
                        await touch_last_seen(_db, user_id)
                except Exception as _e:
                    log.warning("heartbeat last_seen: %s", _e)
                try:
                    await manager._refresh_online(user_id)
                except Exception:
                    pass
                try:
                    await websocket.send_json({"type": "pong", "ts": datetime.now(timezone.utc).isoformat()})
                except Exception:
                    pass

            elif message_type == "typing" or data.get("type") == "typing":
                chat_id = data.get("chat_id")
                is_typing = data.get("is_typing", False)
                if chat_id is not None:
                    try:
                        chat_id = int(chat_id)
                    except (TypeError, ValueError):
                        chat_id = None
                    if chat_id is not None and await _user_is_chat_member(user_id, chat_id):
                        await manager.send_typing(
                            chat_id=chat_id,
                            user_id=user_id,
                            is_typing=is_typing,
                        )

            # === Сообщения ===
            # Security fix: legacy WS message с произвольным to_users удалён —
            # это был открытый push любому онлайн-клиенту без ACL.
            elif message_type == "message":
                try:
                    await websocket.send_json({
                        "type": "error",
                        "code": "legacy_ws_message_disabled",
                        "detail": "Используйте HTTP POST /api/messages/mls/relay",
                    })
                except Exception:
                    pass

            # Security fix: live MLS fan-out только для участников чата;
            # from_user_id всегда из auth, не из client payload.
            # Персистентность по-прежнему только через HTTP /mls/relay.
            elif message_type == "mls_message":
                chat_id = data.get("chat_id")
                try:
                    chat_id = int(chat_id) if chat_id is not None else None
                except (TypeError, ValueError):
                    chat_id = None
                if chat_id is None or not await _user_is_chat_member(user_id, chat_id):
                    try:
                        await websocket.send_json({
                            "type": "error",
                            "code": "not_a_member",
                            "detail": "Вы не участник этого чата",
                        })
                    except Exception:
                        pass
                else:
                    data = dict(data)
                    data["from_user_id"] = user_id
                    data["from_user"] = user_id
                    await manager.relay_mls_message(data, user_id)

            elif message_type == "mls_signal":
                # request_welcome / welcome_ready — только между участниками одного чата
                target_user_id = data.get("target_user_id")
                signal = data.get("signal")
                chat_id = data.get("chat_id")
                try:
                    target_user_id = int(target_user_id) if target_user_id is not None else None
                    chat_id = int(chat_id) if chat_id is not None else None
                except (TypeError, ValueError):
                    target_user_id, chat_id = None, None
                allowed = False
                if target_user_id and signal and chat_id is not None:
                    if await _user_is_chat_member(user_id, chat_id) and await _user_is_chat_member(
                        target_user_id, chat_id
                    ):
                        allowed = True
                if allowed:
                    await manager.send_to_user(target_user_id, {
                        "type": "mls_signal",
                        "signal": signal,
                        "chat_id": chat_id,
                        "mls_group_id": data.get("mls_group_id"),
                        "from_user_id": user_id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                else:
                    try:
                        await websocket.send_json({
                            "type": "error",
                            "code": "signal_forbidden",
                            "detail": "Сигнал только между участниками одного чата",
                        })
                    except Exception:
                        pass

    except WebSocketDisconnect:
        await manager.disconnect(user_id, websocket)
    except Exception as e:
        log.warning("WebSocket error for user %s: %s", user_id, e)
        await manager.disconnect(user_id, websocket)