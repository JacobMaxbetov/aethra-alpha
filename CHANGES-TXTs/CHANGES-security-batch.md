# Security batch (audit follow-up)

## High
- WS legacy `message` disabled
- WS `typing` / `mls_message` / `mls_signal` — membership checks; from_user from auth
- Avatar: 2 MiB + magic bytes (JPEG/PNG/WebP)
- Media upload: stream to disk with size counter (no full RAM buffer)

## Medium
- `client_msg_id` unique per sender (migration 0007) + relay idempotency
- `REQUIRE_REDIS=true` in prod compose — auth rate-limit fail-closed if Redis down
- Username availability check throttled (30/min per user)
- OpenAPI still off by default; compose sets ENABLE_DOCS=false

## Other
- Sample VAPID keys cleared from `.env` template
- JWT access TTL default 24h (was 7d)
- CSP `'unsafe-inline'` / full refresh-token flow — not in this batch (needs frontend split)

## Deploy
`docker compose up --build` → alembic 0007; set real VAPID via `python gen_vapid_keys.py`; keep ENABLE_DOCS unset/false on genixtest.
