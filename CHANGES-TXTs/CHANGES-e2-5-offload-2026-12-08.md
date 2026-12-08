# E2-5 Media offload deploy verification (local two-node run) — 2026-12-08

The real RPi/Tailscale run needs hardware; this verifies the offload path
locally with two actual processes (app + storage node over HTTP).

## Setup

- Redis on `:6399`, storage node `uvicorn app.storage_main:app` on `:9100`
  (`STORAGE_DATA_DIR=/tmp/opencode/e25/storage`), app on `:8011` with
  `STORAGE_PEER_URL=http://127.0.0.1:9100`, matching `STORAGE_PEER_TOKEN`,
  `OPS_TOKEN` and a separate `MEDIA_LOCAL_DIR`.

## Verified

- Storage auth: no token → 401, wrong → 403, correct → 200 with disk stats.
- App `/health` reports `storage_peer_configured: true`; ops media-status
  reports `peer.healthy: true` and the peer disk.
- Browser E2E (28/28) with the peer active: every media upload is offloaded
  (`peer: 3`) and the image is downloaded/decrypted/re-hydrated through the
  app proxy.
- Offline path: storage stopped → upload returns `storage_location:
  "vps_pending"`, ops shows `peer_down` alert.
- Drain: storage back → `POST /api/ops/media-transfer-once` moved the blob
  (`vps_pending: 0`, `peer: +1`); `GET /api/media/{id}` returns the exact
  payload proxied from the peer.
- `scripts/check_media_status.sh`: exit 0 on ok, 2 on bad token.

## Bug found and fixed: peer download race

Two concurrent GETs for the same media id (optimistic render + WS echo):

1. Both saw no local cache file.
2. Each downloaded from the peer into the **same** `.bin.download` temp.
3. One replaced it into the cache and returned a `FileResponse` with a
   background task that deletes the file after the response.
4. The other served the same cache file; the first response's purge deleted
   it before the second was sent → `RuntimeError: File at path ... does not
   exist` → 500, and the image never hydrated.

Fix (`app/routers/media.py`):

- Responses never delete the cache file anymore. Cleanup stays with the
  transfer loop (`purge_peer_local_cache` / `purge_orphan_and_stale_local`),
  which already runs periodically.
- Download temp names are unique per request
  (`{id}.bin.download.{hex}`).
- `purge_orphan_and_stale_local` only sweeps download temps older than 1 hour
  (never an active download) and handles the new temp naming.

Tests: `tests/test_media_transfer.py` +3 (fresh temp kept / stale temp and
peer cache purged; peer download leaves the cache for the loop; concurrent
downloads use distinct temp files).

## Deploy nits fixed

- `scripts/check_media_status.sh` is now executable (cron calls it directly).
- `docs/MEDIA_OFFLOAD.md`: stale `genix` names → Aethra, cron path, and the
  duplicated inline compose replaced by a pointer to the real file.
- `docker-compose.storage.example.yml`: publish 9100 on `127.0.0.1` (or
  `STORAGE_BIND`) instead of all interfaces, matching its own security note.

## Still needs hardware

RPi + Tailscale end-to-end (real network latency, SSD mount, Tailscale ACL,
long-running drain) and a mobile-browser pass.
