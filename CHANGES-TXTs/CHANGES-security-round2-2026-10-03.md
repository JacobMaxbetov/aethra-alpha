# Security round 2 — kick/WS/channel/KP/history/recovery — 2026-10-03

## 1. Kick / leave multi-worker + ban rejoin
- `ws_manager.force_leave_chat` — Redis `kind=force_leave` на **все** воркеры
- kick/leave в chats/channels → `await force_leave_chat`
- таблица `chat_kicks` (миграция **0015**) — после kick нельзя join по invite
- удаление `HistoryKeyEnvelope` исключённого (строковый `mls_group_id`)
- клиент по-прежнему `dropGroup` на `removed_from_chat` (MLS state)

*Ограничение:* полный crypto-Remove по-прежнему зависит от leaf-map WASM (best-effort).

## 2. Channel: disappear + pin только admin
- `PATCH /chats/{id}/disappear` — channel → `is_channel_admin`
- pin/unpin → `_require_pin_permission` (channel = admin)

## 3. KeyPackage DoS
- GET **не** помечает `used=1` (peek)
- `POST /api/key_packages/consume` после успешного MLS Welcome
- лимит 5 user_ids, 15/min
- `/api/mls/key_packages` POST сохраняет `ecdh_public_key`

## 4. История: `before_id`
- `GET /messages/chat/{id}?before_id=&limit=` — страница старше

## 5. History-key plant
- envelope другому участнику — **только creator** MLS-группы, и только если ещё нет записи
- overwrite чужого запрещён

## 6. Recovery rotate
- обязательный `password` в теле
- клиент `resetRecoveryDiscardingHistory` спрашивает пароль

## 7. DELETE /users/me
- rate-limit 5 / час на user_id

## Deploy
```bash
docker compose up -d --build app
# alembic 0015 на старте
# hard-refresh app.js?v=15
```
