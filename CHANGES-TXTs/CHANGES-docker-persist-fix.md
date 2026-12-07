# Snapshot 2026-07-31 — docker + WASM persist fix

## Fix: `_mlsPersistOpts is not defined`
- Added `async function _mlsPersistOpts()` in `app/static/app.js`
- AES-GCM wrap/unwrap for MLS provider storage in IndexedDB (key from account ECDH)
- Unblocks `GenixMLS.init()` after incomplete WASM-persist wiring

## Docker one-command (Debian)
- `docker-compose.yml` — postgres + redis + **app** enabled
- `Dockerfile` — PyPI install (wheels optional)
- `.env.example`, `.dockerignore`, `wheels/.gitkeep`

```bash
cp .env.example .env
# set SECRET_KEY=
docker compose up --build
# → http://127.0.0.1:8000
```
