# Sprint D2 — Media offload (VPS app + storage peer)

## Модель

| Узел | WORKER_TYPE | Роль |
|------|-------------|------|
| VPS | `app` (или `auto`) | API, WS, Postgres, Redis; медиа: prefer peer |
| RPi | `storage` | Только `/storage/*` put/get/delete/health |

Клиент **всегда** ходит на app. App при необходимости проксирует blob с peer.

## Env

```env
WORKER_TYPE=app
STORAGE_PEER_URL=http://rpi-genix:9100
STORAGE_PEER_TOKEN=long-random-shared-secret
MEDIA_LOCAL_DIR=app/data/media

# на storage-ноде:
WORKER_TYPE=storage
STORAGE_DATA_DIR=/mnt/ssd/genix-media
STORAGE_PEER_TOKEN=same-secret
```

Без `STORAGE_PEER_URL` — поведение как до D2 (всё local).

## storage_location

| Значение | Смысл |
|----------|--------|
| `local` | blob только на app (peer не настроен или legacy) |
| `vps_pending` | peer offline / put failed — staging на VPS |
| `peer` | blob на storage, local staging удалён |
| `missing` | метаданные есть, файла нигде нет |

## Поток upload

1. Client → `POST /api/media/upload` (ciphertext)
2. App пишет staging + checksum
3. Если peer healthy → PUT `/storage/objects/{id}` → `peer`, unlink local
4. Иначе → `vps_pending`
5. Background loop раз в ~60s переносит pending → peer

## Поток download

1. Client → `GET /api/media/{id}` (auth + chat member)
2. Local file → отдать
3. Иначе GET с peer → cache local → отдать

## Docker (пример storage)

```yaml
# docker-compose.storage.yml (на RPi)
services:
  storage:
    image: genix-app:local
    environment:
      WORKER_TYPE: storage
      STORAGE_DATA_DIR: /data
      STORAGE_PEER_TOKEN: ${STORAGE_PEER_TOKEN}
    volumes:
      - /mnt/ssd/genix-media:/data
    command: >
      uvicorn app.storage_main:app --host 0.0.0.0 --port 9100
    ports:
      - "9100:9100"
```

На app-ноде в `.env`: `STORAGE_PEER_URL=http://<tailscale-ip>:9100`.

## Безопасность

- Token только внутри mesh (Tailscale); RPi не в публичный интернет.
- Клиент не знает peer URL.
- Checksum на put — идемпотентность и защита от битой передачи.

## Production (Tailscale + monitoring)

### 1. Tailscale

1. Установить Tailscale на VPS и RPi; оба в одном tailnet.
2. ACL: только app-нода → TCP 9100 на storage-тег; RPi **без** inbound из internet.
3. На RPi: `STORAGE_BIND=$(tailscale ip -4)` при publish порта (см. `docker-compose.storage.yml`).

### 2. Deploy storage (RPi)

```bash
export STORAGE_PEER_TOKEN=$(openssl rand -hex 32)   # сохранить — тот же на VPS
export STORAGE_HOST_DIR=/mnt/ssd/genix-media
export STORAGE_BIND=$(tailscale ip -4)
mkdir -p "$STORAGE_HOST_DIR"
docker compose -f docker-compose.storage.yml up -d --build
curl -H "Authorization: Bearer $STORAGE_PEER_TOKEN" http://127.0.0.1:9100/storage/health
```

### 3. App (VPS) `.env`

```env
WORKER_TYPE=app
STORAGE_PEER_URL=http://100.x.y.z:9100
STORAGE_PEER_TOKEN=<same>
OPS_TOKEN=<openssl rand -hex 32>
MEDIA_DISK_WARN_FREE_RATIO=0.15
MEDIA_DISK_CRIT_FREE_RATIO=0.05
MEDIA_PENDING_WARN_COUNT=50
MEDIA_PENDING_CRIT_COUNT=200
MEDIA_TRANSFER_INTERVAL_SEC=60
```

### 4. Ops API

| Endpoint | Auth | Назначение |
|----------|------|------------|
| `GET /api/ops/media-status` | `X-Ops-Token` или `Bearer OPS_TOKEN` | disk, peer, pending, alerts |
| `POST /api/ops/media-transfer-once` | то же | ручной drain очереди |
| `GET /health` | public | liveness + `storage_peer_configured` |

Без `OPS_TOKEN` ops-эндпоинты **503** (fail-closed).

### 5. Cron / alert

```bash
# /etc/cron.d/genix-media (каждые 5 мин)
*/5 * * * * OPS_TOKEN=... APP_URL=http://127.0.0.1:8000 /opt/genix/scripts/check_media_status.sh
# exit 1 = warning, 2 = critical
```

Логи app: `MEDIA ALERT [...]` при warning/critical (cooldown 5 мин).

### 6. Checklist

- [ ] RPi SSD смонтирован, `STORAGE_HOST_DIR` writable
- [ ] Порт 9100 не слушает публичный IP
- [ ] Один и тот же `STORAGE_PEER_TOKEN` на app и storage
- [ ] `OPS_TOKEN` задан, cron на media-status
- [ ] Upload при offline RPi → `vps_pending`, после online → `peer`
- [ ] Диск VPS: monitoring free space (staging backlog)
