# P1 — WS rate-limit + media peer-cache purge — 2026-10-03

## 1. WebSocket rate-limit per user (Redis)

**Было:** in-memory sliding window **per connection** (80/10s). N вкладок = N×лимит.  
**Стало:** `check_rate_limit(f"ws_user:{user_id}", 80, 10)` — один bucket на пользователя across workers/tabs.

- `ws_*` ключи fail-closed при недоступности Redis (как auth), даже без `REQUIRE_REDIS`.
- Сообщение клиенту без изменений: `{type: error, code: rate_limited}`.

Файлы: `app/routers/websocket.py`, `app/core/rate_limit.py`

## 2. Local media cache purge после peer

**Download (`GET /media/{id}`):**
- Если `storage_location == "peer"` → после отдачи файла `BackgroundTask` удаляет локальный `.bin`.
- Path check через `Path.is_relative_to` (fallback на prefix).

**Background loop:**
- `purge_peer_local_cache()` — удаляет leftover VPS blobs у строк с `storage_location=peer` (и `.bin.download` temp).
- Вызывается из `transfer_loop` после каждого batch.

Staging (`local` / `vps_pending`) **не** трогаем — они ещё canonical на VPS.

Файлы: `app/routers/media.py`, `app/services/media_transfer.py`

## Не в этом срезе

- QR `/exchange` challenge-response (P1.3, опционально)
- TTL purge старых `local` без peer
- EXIF strip на avatar

## Deploy

```bash
docker compose up -d --build app
# Redis обязателен для корректного WS limit в multi-worker / multi-tab
```
