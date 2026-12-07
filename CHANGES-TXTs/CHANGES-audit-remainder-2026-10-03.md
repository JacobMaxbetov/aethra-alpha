# Audit remainder — close remaining code holes — 2026-10-03

После P0 + P1 закрыты оставшиеся **кодовые** находки аудита.
Конфиг (`.env`, `REQUIRE_REDIS`, Tailscale, `OPS_TOKEN`, `STORAGE_PEER_TOKEN`) — вне скоупа.

## Сделано

### 1. Avatar metadata strip
- `app/core/image_util.py` — JPEG (APP0–15, COM), PNG (tEXt/iTXt/zTXt/tIME/eXIf)
- `POST /me/avatar` прогоняет файл через strip перед записью
- WebP без Pillow не чистится (формат уже ограничен magic bytes)

### 2. WS max frame size
- `_WS_MAX_TEXT_BYTES` (64 KiB) реально enforced: `receive()` → size check → JSON parse
- Ответ `payload_too_large` / `invalid_json`

### 3. Orphan + TTL local media purge
- `purge_orphan_and_stale_local()` в `media_transfer.py`:
  - файлы без строки в `media_files`
  - leftovers при `storage_location=peer`
  - `local`/`missing` старше `MEDIA_LOCAL_MAX_AGE_DAYS` (default 7) если peer настроен
  - `vps_pending` старше 2× TTL
- Вызов из `transfer_loop` рядом с `purge_peer_local_cache`

## Уже было закрыто ранее (этот спринт)
- P0: refresh cookie-only, session `client_ip`, HSTS gated
- P1: WS Redis rate-limit, peer-cache purge on download, QR ECDSA PoP

## Сознательно не трогаем (не code bugs)
| Тема | Почему |
|------|--------|
| Shared `STORAGE_PEER_TOKEN` | Митигация: Tailscale-only; ротация — ops runbook |
| MLS Remove leaf-map | WASM roster API; product decision |
| Username oracle | Уже auth + 10/min + 150ms delay + neutral reason |
| Chunked body limit | Уже есть counting middleware |
| `REQUIRE_REDIS` / `COOKIE_SECURE` | Deploy config |
| EXIF в WebP | Нет зависимости; низкий risk |

## Deploy
```bash
docker compose up -d --build app
# optional: MEDIA_LOCAL_MAX_AGE_DAYS=7
```
