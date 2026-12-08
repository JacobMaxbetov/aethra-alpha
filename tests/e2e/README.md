# Browser E2E smoke

Manual/local end-to-end smoke for the web client. It is **not** part of CI: it
needs a running server, Redis and a Chromium binary.

What it covers:

- register 3 users, create a 3-member MLS group;
- group message decrypted on both peers;
- reload (F5) and read group history;
- encrypted image upload → download → decrypt;
- reactions rendered on both clients;
- pin with decrypted preview + unpin from the pins bar;
- disappearing-message TTL badge;
- second device of the same user via recovery phrase, history + live MLS
  message;
- forward with media re-encryption/re-upload into the target chat;
- no empty bubbles, no uncaught page errors.

## Prerequisites

- Redis reachable through `REDIS_URL` (the auth rate limiter fails closed
  without it).
- The server running, e.g. on `http://127.0.0.1:8011`:

```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export DATABASE_URL="postgresql+asyncpg://aethra:aethra@localhost/aethra"
export REDIS_URL="redis://127.0.0.1:6379/0"
export REQUIRE_REDIS=false
export COOKIE_SECURE=false
uvicorn app.main:app --port 8011
```

- Chromium/Chrome installed (`CHROMIUM_PATH`, default `/usr/bin/chromium`).

## Run

```bash
cd tests/e2e
npm install
npx playwright install chromium   # or reuse a system Chromium
node smoke.js
```

Environment overrides:

- `AETHRA_E2E_BASE` (default `http://127.0.0.1:8011`)
- `CHROMIUM_PATH` (default `/usr/bin/chromium`)

Each run creates fresh users with a timestamp suffix, so it can run against a
long-lived dev database.
