# Aethra

Self-hosted E2EE messenger: FastAPI backend + static web client (PWA), with
client-side MLS (OpenMLS-WASM), history-key envelopes, ciphertext-only media
storage, httpOnly refresh rotation, groups, channels, reactions and offline
outbox.

The server is a blind relay. It stores message/media ciphertext and the minimum
metadata needed for delivery; it never receives MLS/history keys in plaintext.

## Quick start (Docker Compose)

```bash
cp .env.example .env
# Required: generate a strong SECRET_KEY (>=32 chars), e.g.
python3 -c "import secrets; print(secrets.token_hex(32))"
# Put it in .env, then:
docker compose up --build
```

Open <http://127.0.0.1:8000>. Compose starts Postgres and Redis, runs
`alembic upgrade head` at app startup, and mounts media storage as a volume.

For HTTPS deployment set `COOKIE_SECURE=true` and keep `REQUIRE_REDIS=true`.
`MIGRATIONS_REQUIRED=true` (the compose default) makes startup fail instead of
serving traffic against an old schema.

## Local development

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt -r requirements-test.txt
pytest -q
node --test tests/js/*.test.mjs
npm run typecheck && npm run check:esm
ruff check app tests
```

Tests use in-memory SQLite and never contact Redis, HIBP or a storage peer. They
cover auth/refresh rotation and reuse detection, message/group/media ACLs,
idempotency, KeyPackage consume, MLS Welcome/relay/history-key ACLs, reactions
and forward metadata, QR proof-of-possession, storage-node API and security
headers. The Node tests cover the pure frontend media-metadata validators.
CI runs the same commands on every push/PR
(`.github/workflows/ci.yml`).

## Storage node (optional)

Media can be offloaded to a small storage worker (e.g. Raspberry Pi over
Tailscale). See:

- `docker-compose.storage.example.yml`
- `.env.storage.example`
- `docs/MEDIA_OFFLOAD.md`

The app keeps a local staging copy while the peer is unavailable
(`vps_pending`) and transfers it in the background.

## Documentation

- `AGENTS.MD` — product roadmap, status and working rules.
- `CODE_REVIEW.md` — review findings and remediation status.
- `docs/CRYPTO_MODEL.md` — threat model and E2EE design.
- `CHANGES-TXTs/` — historical change notes.

## Security baseline

Do not regress: access tokens in memory only, refresh token in an httpOnly
rotating cookie, CSP without `unsafe-inline`, no docs/OpenAPI by default, body
size caps, membership ACLs on HTTP + WebSocket, fail-closed Redis checks when
`REQUIRE_REDIS=true`, and ciphertext-only media storage.
# aethra-alpha
