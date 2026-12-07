# Sprint D2 — media offload (каркас)

## Сделано
- `storage_location` + `checksum_sha256` (миграция 0010)
- `WORKER_TYPE` / `STORAGE_PEER_*` через `storage_settings.py`
- Storage HTTP API: health, put, get, delete + Bearer token
- `storage_main.py` — процесс только storage
- App `media.py`: upload → peer или `vps_pending`; download local → peer fetch
- Background `transfer_loop` для pending → peer
- Docs: MEDIA_OFFLOAD.md, GROUPS_REMOVE.md (фиксация D)

## Не в этом срезе
- Алерты disk free на VPS/RPi
- Signed URL / redirect (всё через app proxy)
- Авто-purge local cache после peer get
- Интеграционные тесты peer

## Deploy
1. Накатить overlay + `alembic upgrade head` (startup)
2. App: STORAGE_PEER_URL + TOKEN
3. RPi: compose storage example, тот же TOKEN, Tailscale
