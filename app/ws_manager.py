# app/ws_manager.py
"""
WebSocket connection manager with Redis pub/sub fan-out.

Local state (active_connections, chat_participants) remains per-worker.
Cross-worker delivery goes through Redis channel `aethra:ws`.
Presence for is_online() uses Redis keys `aethra:online:{user_id}` with TTL.
"""
from __future__ import annotations

import asyncio
import logging
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Dict, Set, Optional, List, Any

from fastapi import WebSocket

from app.core.config import settings
from app.core import metrics

log = logging.getLogger("aethra.ws")

# Unique id of this process — subscriber skips own publishes to avoid double-send
WORKER_ID = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"

REDIS_CHANNEL = "aethra:ws"
ONLINE_KEY_PREFIX = "aethra:online:"
ONLINE_TTL_SECONDS = 90  # heartbeat / reconnect window


class ConnectionManager:
    """Несколько WebSocket на одного user_id (вкладки / устройства)."""

    def __init__(self):
        # user_id -> set of live sockets (local to this worker only)
        self.active_connections: Dict[int, Set[WebSocket]] = {}
        self.user_in_chat: Dict[int, Set[int]] = {}
        self.chat_participants: Dict[int, Set[int]] = {}

        self._redis = None
        self._pubsub = None
        self._listener_task: Optional[asyncio.Task] = None
        self._started = False

    # ------------------------------------------------------------------ redis
    def _get_redis(self):
        if self._redis is not None:
            return self._redis
        try:
            import redis.asyncio as aioredis
        except ImportError:
            return None
        try:
            self._redis = aioredis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
            )
            return self._redis
        except Exception as e:
            log.warning("WS manager: Redis connect failed: %s", e)
            return None

    async def start(self) -> None:
        """Start Redis pub/sub listener. Call once from app startup (each worker)."""
        if self._started:
            return
        self._started = True
        client = self._get_redis()
        if client is None:
            log.warning("WS manager: Redis unavailable — multi-worker fan-out DISABLED (in-memory only)")
            return
        try:
            self._pubsub = client.pubsub()
            await self._pubsub.subscribe(REDIS_CHANNEL)
            self._listener_task = asyncio.create_task(self._listen_loop())
            log.info("WS manager: Redis pub/sub on %s (worker=%s)", REDIS_CHANNEL, WORKER_ID)
        except Exception as e:
            log.warning("WS manager: pub/sub subscribe failed: %s", e)
            self._pubsub = None

    async def stop(self) -> None:
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except (asyncio.CancelledError, Exception):
                pass
            self._listener_task = None
        if self._pubsub is not None:
            try:
                await self._pubsub.unsubscribe(REDIS_CHANNEL)
                await self._pubsub.close()
            except Exception:
                pass
            self._pubsub = None
        self._started = False

    async def _listen_loop(self) -> None:
        assert self._pubsub is not None
        try:
            async for message in self._pubsub.listen():
                if message is None:
                    continue
                if message.get("type") != "message":
                    continue
                data = message.get("data")
                if not data or not isinstance(data, str):
                    continue
                try:
                    envelope = json.loads(data)
                except (json.JSONDecodeError, TypeError):
                    continue
                # Membership leave must apply on EVERY worker (including origin).
                if envelope.get("kind") == "force_leave":
                    try:
                        self.leave_chat(int(envelope["user_id"]), int(envelope["chat_id"]))
                    except Exception:
                        pass
                    continue
                # Skip events published by this same worker (already delivered locally)
                if envelope.get("origin") == WORKER_ID:
                    continue
                targets = set()
                for t in envelope.get("targets") or []:
                    try:
                        targets.add(int(t))
                    except (TypeError, ValueError):
                        pass
                # chat_scope: also deliver to local members of this chat (typing/read
                # when recipient_ids were only known on the publishing worker)
                chat_scope = envelope.get("chat_scope")
                exclude = envelope.get("exclude") or []
                exclude_set = set()
                for e in exclude:
                    try:
                        exclude_set.add(int(e))
                    except (TypeError, ValueError):
                        pass
                if chat_scope is not None:
                    try:
                        cid = int(chat_scope)
                        targets |= set(self.chat_participants.get(cid, set()))
                    except (TypeError, ValueError):
                        pass
                targets -= exclude_set
                event = envelope.get("event")
                if not event or not isinstance(event, dict):
                    continue
                for uid in targets:
                    try:
                        await self._send_user_local(int(uid), event)
                    except Exception:
                        pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("WS manager listen loop error: %s", e)

    async def _publish(
        self,
        targets: List[int],
        event: dict,
        *,
        chat_scope: int | None = None,
        exclude: List[int] | None = None,
    ) -> None:
        """Publish to other workers. Local delivery is done by the caller."""
        client = self._get_redis()
        if client is None:
            return
        try:
            body: dict[str, Any] = {
                "origin": WORKER_ID,
                "targets": [int(t) for t in targets],
                "event": event,
            }
            if chat_scope is not None:
                body["chat_scope"] = int(chat_scope)
            if exclude:
                body["exclude"] = [int(x) for x in exclude]
            payload = json.dumps(body, default=str)
            await client.publish(REDIS_CHANNEL, payload)
        except Exception as e:
            log.warning("WS publish failed: %s", e)

    # --------------------------------------------------------------- presence
    async def _set_online(self, user_id: int) -> None:
        client = self._get_redis()
        if client is None:
            return
        try:
            await client.set(
                f"{ONLINE_KEY_PREFIX}{int(user_id)}",
                WORKER_ID,
                ex=ONLINE_TTL_SECONDS,
            )
        except Exception:
            pass

    async def _refresh_online(self, user_id: int) -> None:
        await self._set_online(user_id)

    async def _clear_online_if_last(self, user_id: int) -> None:
        """Clear presence only if this worker has no more sockets for the user."""
        uid = int(user_id)
        if self.active_connections.get(uid):
            return
        client = self._get_redis()
        if client is None:
            return
        try:
            key = f"{ONLINE_KEY_PREFIX}{uid}"
            val = await client.get(key)
            # Only delete if we own the key (another worker may still have the user)
            if val == WORKER_ID:
                await client.delete(key)
        except Exception:
            pass

    def is_online(self, user_id: int) -> bool:
        """Local-only check (sync). Prefer await is_online_async for multi-worker."""
        conns = self.active_connections.get(int(user_id))
        return bool(conns)

    async def is_online_async(self, user_id: int) -> bool:
        if self.is_online(user_id):
            return True
        client = self._get_redis()
        if client is None:
            return False
        try:
            return bool(await client.exists(f"{ONLINE_KEY_PREFIX}{int(user_id)}"))
        except Exception:
            return False

    # ----------------------------------------------------------- connections
    async def connect(self, websocket: WebSocket, user_id: int, already_accepted: bool = False):
        if not already_accepted:
            await websocket.accept()
        uid = int(user_id)
        self.active_connections.setdefault(uid, set()).add(websocket)
        n = len(self.active_connections[uid])
        metrics.incr("ws_connections_total")
        metrics.gauge_set("ws_connections_active", self._socket_count())
        log.info("User %s connected via WebSocket (sockets=%s, worker=%s)", uid, n, WORKER_ID)
        await self._set_online(uid)

    def _socket_count(self) -> int:
        return sum(len(s) for s in self.active_connections.values())

    async def disconnect(self, user_id: int, websocket: Optional[WebSocket] = None):
        uid = int(user_id)
        conns = self.active_connections.get(uid)
        if conns is not None:
            if websocket is not None:
                conns.discard(websocket)
            else:
                conns.clear()
            if not conns:
                del self.active_connections[uid]
                if uid in self.user_in_chat:
                    for chat_id in list(self.user_in_chat[uid]):
                        self.leave_chat(uid, chat_id)
                    del self.user_in_chat[uid]
                log.info("User %s disconnected (all sockets, worker=%s)", uid, WORKER_ID)
                await self._clear_online_if_last(uid)
            else:
                log.debug("User %s socket closed (remaining=%s)", uid, len(conns))
            metrics.incr("ws_disconnects_total")
            metrics.gauge_set("ws_connections_active", self._socket_count())

    def join_chat(self, user_id: int, chat_id: int):
        user_id = int(user_id)
        chat_id = int(chat_id)
        if user_id not in self.user_in_chat:
            self.user_in_chat[user_id] = set()
        self.user_in_chat[user_id].add(chat_id)

        if chat_id not in self.chat_participants:
            self.chat_participants[chat_id] = set()
        self.chat_participants[chat_id].add(user_id)

    def leave_chat(self, user_id: int, chat_id: int):
        user_id = int(user_id)
        chat_id = int(chat_id)
        if user_id in self.user_in_chat:
            self.user_in_chat[user_id].discard(chat_id)
        if chat_id in self.chat_participants:
            self.chat_participants[chat_id].discard(user_id)

    async def force_leave_chat(self, user_id: int, chat_id: int) -> None:
        """Drop membership on this worker and instruct all other workers via Redis.

        Kick/leave must not leave stale chat_participants on other APP_WORKERS —
        otherwise the removed user still receives ciphertext fan-out.
        """
        self.leave_chat(user_id, chat_id)
        client = self._get_redis()
        if client is None:
            return
        try:
            payload = json.dumps(
                {
                    "kind": "force_leave",
                    "origin": WORKER_ID,
                    "user_id": int(user_id),
                    "chat_id": int(chat_id),
                }
            )
            await client.publish(REDIS_CHANNEL, payload)
        except Exception as e:
            log.warning("force_leave publish failed: %s", e)

    # ------------------------------------------------------------- local send
    async def _send_user_local(self, user_id: int, event: dict) -> bool:
        """Send to local sockets of user only."""
        uid = int(user_id)
        conns = list(self.active_connections.get(uid, set()))
        if not conns:
            return False
        ok_any = False
        for ws in conns:
            try:
                await ws.send_json(event)
                ok_any = True
            except Exception:
                await self.disconnect(uid, ws)
        return ok_any

    async def _send_user(self, user_id: int, event: dict) -> bool:
        """Local deliver + publish for other workers (single-user target)."""
        ok = await self._send_user_local(user_id, event)
        await self._publish([int(user_id)], event)
        return ok

    async def _fanout(
        self,
        targets: List[int],
        event: dict,
        *,
        chat_scope: int | None = None,
        exclude: List[int] | None = None,
    ) -> None:
        """Deliver to all targets: local sockets + Redis for other workers."""
        uniq = []
        seen = set()
        for t in targets:
            try:
                uid = int(t)
            except (TypeError, ValueError):
                continue
            if uid in seen:
                continue
            seen.add(uid)
            uniq.append(uid)
        for uid in uniq:
            await self._send_user_local(uid, event)
        # Always publish when chat_scope is set (other workers may have members)
        if uniq or chat_scope is not None:
            await self._publish(uniq, event, chat_scope=chat_scope, exclude=exclude)

    # -------------------------------------------------------------- public API
    async def relay_message(self, data: dict, recipient_ids: list):
        event = {
            "type": "message",
            "from_user_id": data.get("from_user_id"),
            "payload": data.get("payload"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await self._fanout(list(recipient_ids or []), event)

    async def relay_mls_message(self, data: dict, from_user_id: int):
        chat_id = data.get("chat_id")
        if not chat_id:
            return
        event = {
            "type": "mls_message",
            "chat_id": chat_id,
            "mls_group_id": data.get("mls_group_id"),
            "payload": data.get("payload"),
            "message_type": data.get("message_type", "application"),
            "from_user_id": from_user_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        # Prefer explicit recipients if present; else local chat_participants
        targets = list(self.chat_participants.get(int(chat_id), set()))
        targets = [u for u in targets if u != from_user_id]
        await self._fanout(targets, event)

    async def broadcast_message_read(self, message_id: int, chat_id: int, reader_user_id: int):
        event = {
            "type": "message_read",
            "message_id": message_id,
            "chat_id": chat_id,
            "reader_id": reader_user_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = [
            u for u in self.chat_participants.get(int(chat_id), set())
            if u != reader_user_id
        ]
        await self._fanout(
            targets, event, chat_scope=int(chat_id), exclude=[int(reader_user_id)]
        )

    async def broadcast_mls_message(
        self,
        chat_id: int,
        mls_group_id: str,
        message_id: int,
        from_user_id: int,
        payload: str,
        message_type: str = "application",
        history_payload: str = None,
        history_nonce: str = None,
        reply_to_id: int = None,
        recipient_ids: list = None,
    ):
        chat_id = int(chat_id)
        from_user_id = int(from_user_id)
        event = {
            "type": "mls_message",
            "chat_id": chat_id,
            "mls_group_id": mls_group_id,
            "message_id": message_id,
            "from_user_id": from_user_id,
            "from_user": from_user_id,
            "payload": payload,
            "message_type": message_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if history_payload:
            event["history_payload"] = history_payload
        if history_nonce:
            event["history_nonce"] = history_nonce
        if reply_to_id is not None:
            event["reply_to_id"] = reply_to_id

        targets: Set[int] = set()
        if recipient_ids:
            for uid in recipient_ids:
                try:
                    targets.add(int(uid))
                except (TypeError, ValueError):
                    pass
        targets |= set(self.chat_participants.get(chat_id, set()))
        targets.discard(from_user_id)

        log.debug("Broadcasting MLS #%s (%s) chat=%s targets=%s local_online=%s worker=%s", message_id, message_type, chat_id, list(targets), list(self.active_connections.keys()), WORKER_ID)
        # Explicit recipient_ids from DB are enough; chat_scope as safety net
        await self._fanout(
            list(targets), event, chat_scope=chat_id, exclude=[from_user_id]
        )

    async def send_to_user(self, target_user_id: int, event: dict) -> bool:
        return await self._send_user(int(target_user_id), event)

    async def send_typing(self, chat_id: int, user_id: int, is_typing: bool):
        event = {
            "type": "typing",
            "chat_id": chat_id,
            "user_id": user_id,
            "is_typing": is_typing,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = [
            r for r in self.chat_participants.get(int(chat_id), set())
            if r != user_id
        ]
        # chat_scope so other workers deliver to their local members of this chat
        await self._fanout(
            targets, event, chat_scope=int(chat_id), exclude=[int(user_id)]
        )

    async def broadcast_message_edited(
        self,
        chat_id: int,
        message_id: int,
        from_user_id: int,
        payload: str,
        history_payload: str = None,
        history_nonce: str = None,
        edited_at: str = None,
        message_type: str = "application",
        recipient_ids: list = None,
    ):
        event = {
            "type": "message_edited",
            "chat_id": chat_id,
            "message_id": message_id,
            "from_user_id": from_user_id,
            "payload": payload,
            "message_type": message_type,
            "edited_at": edited_at,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if history_payload:
            event["history_payload"] = history_payload
        if history_nonce:
            event["history_nonce"] = history_nonce
        targets: Set[int] = set()
        if recipient_ids:
            for uid in recipient_ids:
                try:
                    targets.add(int(uid))
                except (TypeError, ValueError):
                    pass
        targets |= set(self.chat_participants.get(int(chat_id), set()))
        await self._fanout(list(targets), event, chat_scope=int(chat_id))

    async def broadcast_message_deleted(
        self,
        chat_id: int,
        message_id: int,
        from_user_id: int,
        recipient_ids: list = None,
    ):
        event = {
            "type": "message_deleted",
            "chat_id": chat_id,
            "message_id": message_id,
            "from_user_id": from_user_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets: Set[int] = set()
        if recipient_ids:
            for uid in recipient_ids:
                try:
                    targets.add(int(uid))
                except (TypeError, ValueError):
                    pass
        targets |= set(self.chat_participants.get(int(chat_id), set()))
        await self._fanout(list(targets), event, chat_scope=int(chat_id))

    async def broadcast_reaction(
        self,
        chat_id: int,
        message_id: int,
        user_id: int,
        emoji: str,
        action: str,
        reactions: list,
    ):
        """Sprint E: reaction added/removed — metadata only, no plaintext."""
        event = {
            "type": "message_reaction",
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "user_id": int(user_id),
            "emoji": emoji,
            "action": action,
            "reactions": reactions,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = list(self.chat_participants.get(int(chat_id), set()))
        await self._fanout(targets, event, chat_scope=int(chat_id))

    async def broadcast_message_pinned(
        self,
        chat_id: int,
        message_id: int,
        pinned: bool,
        pinned_at: str | None,
        by_user_id: int,
    ):
        event = {
            "type": "message_pinned",
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "pinned": bool(pinned),
            "pinned_at": pinned_at,
            "by_user_id": int(by_user_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = list(self.chat_participants.get(int(chat_id), set()))
        await self._fanout(targets, event, chat_scope=int(chat_id))

    async def broadcast_messages_expired(
        self,
        chat_id: int,
        message_ids: list,
    ):
        if not message_ids:
            return
        event = {
            "type": "messages_expired",
            "chat_id": int(chat_id),
            "message_ids": [int(x) for x in message_ids],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        targets = list(self.chat_participants.get(int(chat_id), set()))
        await self._fanout(targets, event, chat_scope=int(chat_id))


manager = ConnectionManager()
