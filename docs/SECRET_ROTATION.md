# Secret & key rotation

What to rotate, where it lives, what breaks, and how to do it safely.
Companion to `docs/CRYPTO_MODEL.md` (what the server can and cannot see).

> Never bake secrets into the Docker image or commit `.env`. They are passed as
> environment variables at runtime (`.env` is git-ignored).

## Inventory

| Secret | Where | Blast radius on rotation | Who rotates |
|--------|-------|--------------------------|-------------|
| `SECRET_KEY` | env (HS256 signing key) | **All access and refresh tokens become invalid → every user is logged out** and must log in again. There is no `kid`/multi-key path. | Operator |
| `POSTGRES_PASSWORD` / `DATABASE_URL` | env + Postgres | App cannot reach the DB until both sides agree; restart required. | Operator |
| `REDIS_URL` credentials | env + Redis | Rate limit / WS fan-out / revocation fail closed (`REQUIRE_REDIS=true` → auth errors). | Operator |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` | env | **All Web Push subscriptions become invalid** (browsers bind the subscription to the public key). Users must re-subscribe. | Operator |
| `STORAGE_PEER_TOKEN` | env on app **and** storage node | Media offload/transfer fails until both nodes use the same value; restart both. | Operator |
| `OPS_TOKEN` | env + monitoring scripts | `/api/ops/*` stops accepting the old token; update cron/Prometheus/scripts. | Operator |
| Channel AES key | per channel, server-stored + client cache | **Old channel posts can no longer be decrypted by clients** (the previous key is dropped from `localStorage`/cache on rotation). New posts use the new key. | Channel admin (UI: Rotate key) |
| Account recovery keypair | client + `account_recovery_backup` | `/api/recovery/rotate` re-wraps the backup with a new public key. **History envelopes bound to the old public key become unreadable by design.** Requires the account password. | User |
| MLS identity / history keys | client only (IndexedDB) | Server never holds them; a new device/recovery phrase re-establishes them. Server-side rotation is impossible by design. | User (client) |
| Per-file media keys | inside the E2EE message payload | Not a server secret; rotation is per message (re-encrypt/re-upload). | Client |

## Planned `SECRET_KEY` rotation (scheduled)

This is intentionally a hard cut (documented trade-off from the code review):

1. Pick a low-traffic window and announce the logout.
2. Generate a new key:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Update `SECRET_KEY` in the deployment env (never in the image) and restart
   every app worker.
4. Verify: old token → 401; fresh login works; `/health` is 200.
5. Optionally clear server-side sessions (`user_sessions`) so revoked tokens do
   not linger in the DB:
   ```sql
   DELETE FROM user_sessions;
   ```

## Compromise rotation (assume the key leaked)

Do all of the above **and**:

- Rotate `POSTGRES_PASSWORD`, Redis credentials and `STORAGE_PEER_TOKEN` if the
  host may be compromised; restart every service.
- Review logs for forged-token use; the access token TTL
  (`ACCESS_TOKEN_EXPIRE_MINUTES`) bounds exposure of tokens signed with the old
  key after the restart.
- If VAPID keys were on the same host, rotate them too (see below).
- No graceful overlap exists: the server verifies with exactly one key.

## VAPID (Web Push) rotation

1. Generate a new pair: `python3 gen_vapid_keys.py`.
2. Put both keys in the env and restart.
3. Clear stale subscriptions so clients re-subscribe:
   ```sql
   DELETE FROM push_subscriptions;
   ```
4. Users re-enable notifications in Settings; the service worker re-subscribes.

## Storage peer token

1. Set the same new value in the app node and the storage node env.
2. Restart both. In-flight transfers are retried from `vps_pending`; blobs are
   idempotent by media id + checksum, so no data is lost.
3. Check `GET /api/ops/media-status` (`peer.healthy=true`, pending drains).

## Channel key rotation

Admin UI → Channel info → Rotate key (server bumps `key_version`, broadcasts
`channel_key_rotated`).

- Clients drop the cached key and fetch the new one; **old posts become
  unreadable** unless their plaintext was already cached.
- If history matters, export the current key from the admin device
  (`localStorage["aethra_channel_key_<chatId>"]`) before rotating.
- A compromised subscriber must also be removed; rotation alone does not
  revoke the old ciphertext they already have.

## Account recovery key rotation

- Client calls `/api/recovery/rotate` with the account password and the newly
  wrapped backup.
- The server stores only the wrapped blob; it cannot verify the old phrase.
- Peers with history envelopes wrapped to the old public key lose access to
  that history (by design, see the endpoint comment). Keep the old phrase until
  every device has re-synced.

## Session revocation (no secret change)

Prefer this for a lost device:

- Per device: Settings → Devices → revoke; or
  `DELETE /api/auth/sessions/{id}`.
- Everything: revoke-all / logout on all devices; JWT `jti` blacklist lives in
  Redis (fail-closed when `REQUIRE_REDIS=true`).

## Refresh-cookie / CSRF posture (M-7)

- The refresh token is an `httpOnly` cookie; the access token stays in memory.
- `SameSite=Lax` blocks cross-site POSTs from third-party pages, and CORS only
  allows `ALLOWED_ORIGINS`. This is the current CSRF defense.
- If a deployment sets `COOKIE_SAMESITE=none` (cross-origin client), add an
  explicit CSRF token (double-submit) before doing so.
- `COOKIE_SECURE=true` is required behind HTTPS; on plain-HTTP localhost it
  must stay `false` or the browser drops the cookie.

## Verification checklist after any rotation

- `GET /health` → 200.
- Old credentials/tokens rejected; new login works.
- WebSocket connects, a message round-trips, media downloads.
- `GET /api/ops/metrics` → `alert_status` not `critical`.
- `GET /api/ops/media-status` → expected after storage rotation.
