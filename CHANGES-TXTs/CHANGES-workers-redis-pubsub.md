# Multi-worker WS: Redis pub/sub + presence

## Проблема
`ConnectionManager` держал `active_connections` / `chat_participants` только в памяти процесса.
При `uvicorn --workers 2+` события (mls_message, typing, read, edit/delete, group notify)
не доходили до клиентов на другом worker'е. `is_online()` тоже был local-only → ложные
offline и лишние Web Push.

## Решение
### `app/ws_manager.py`
- Канал Redis `genix:ws`: envelope `{origin, targets, event, chat_scope?, exclude?}`.
- Каждый worker при startup подписывается (`manager.start()` из `main.startup_event`).
- Publish всегда с `origin=WORKER_ID`; listener **пропускает свои** сообщения (нет double-send).
- Локальная доставка + publish: `_fanout` / `_send_user`.
- `chat_scope`: подписчик дополнительно шлёт local members этого чата (typing/read, когда
  recipient_ids известны только на publishing worker).
- Presence: `genix:online:{user_id}` TTL 90s; set on connect, refresh on heartbeat,
  delete on last local socket if key owned by this worker.
- `is_online()` — sync local; `is_online_async()` — local + Redis (для `/presence`).

### Прочее
- `app/main.py` — `await manager.start()` после alembic.
- `app/routers/websocket.py` — heartbeat → `_refresh_online`.
- `app/routers/users.py` — presence через `is_online_async`.
- `docker-compose.yml` — `--workers 2`, REQUIRE_REDIS остаётся true.

## Поведение без Redis
Fan-out только in-memory (как раньше). Логируется warning.
С `REQUIRE_REDIS=true` rate-limit/auth уже fail-closed.

## Проверка
1. `docker compose up --build` (workers=2, Redis up).
2. Два пользователя в разных вкладках/браузерах → сообщение / typing / read с одного
   видны на другом без sticky-session.
3. Логи: `WS manager: Redis pub/sub on genix:ws (worker=...)`.
4. `GET /api/users/{id}/presence` → online=true если сокет на любом worker'е.
