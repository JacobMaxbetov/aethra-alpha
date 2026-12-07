# Sprint D2 production — Tailscale + monitoring (2026-08-24)

## Delivered

### Monitoring
- `app/services/media_monitor.py` — local disk (statvfs), counts by `storage_location`, peer health + peer disk, alert levels
- Thresholds via env: `MEDIA_DISK_*_RATIO`, `MEDIA_PENDING_*_COUNT`
- Rate-limited log alerts (`MEDIA ALERT [...]`, 5 min cooldown)

### Ops API
- `GET /api/ops/media-status` — full snapshot
- `POST /api/ops/media-transfer-once` — manual drain
- Auth: `OPS_TOKEN` via `X-Ops-Token` or `Bearer` (hmac_equal); fail-closed if unset

### Transfer loop
- Adaptive interval when pending backlog (≥20 → 30s, ≥100 → 15s)
- Integrates status probe each tick
- Env: `MEDIA_TRANSFER_INTERVAL_SEC`, `MEDIA_TRANSFER_BATCH`

### Deploy
- `docker-compose.storage.yml` — host bind `${STORAGE_BIND:-127.0.0.1}:9100` (Tailscale IP recommended)
- `.env.storage.example` — full production env
- `scripts/check_media_status.sh` — cron exit codes 0/1/2
- `docs/MEDIA_OFFLOAD.md` — production checklist

### Health
- `GET /health` adds `worker_type`, `storage_peer_configured` (no secrets)

## Files
- `app/services/media_monitor.py` (new)
- `app/services/media_transfer.py`
- `app/services/storage_peer.py` (`health_detail`)
- `app/routers/ops.py` (new)
- `app/main.py`
- `docker-compose.storage.yml` (new)
- `.env.storage.example`
- `scripts/check_media_status.sh` (new)
- `docs/MEDIA_OFFLOAD.md`
- `AGENTS.MD`
