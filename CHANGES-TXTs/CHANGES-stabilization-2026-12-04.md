# Stabilization gate E2.5 — 2026-12-04

Closes the P0 findings from `CODE_REVIEW.md`.

## Fixed

- **KeyPackage consume (H-1):** `consume_key_package` now takes keyword-only
  `owner_user_id`; the undefined-name/`TypeError` path is gone. The router uses
  the keyword form and the client consumes only through `/api/key_packages/`.
  Regression tests cover upload → fetch → consume, second consume (404) and a
  wrong-owner attempt that must not burn the package.
- **Tests + CI (H-2):** restored `tests/` (35 tests) with an in-memory SQLite
  harness; no Redis/HIBP/network dependency. Added `ruff`, compile check, test
  job and `pip check` in GitHub Actions. Removed stale "8/38 passed" claims.
- **Blocking I/O (H-3):** media upload/checksum/peer transfer, avatar
  write/metadata strip, Web Push, storage-node GET/DELETE and media maintenance
  file operations now run in worker threads (`asyncio.to_thread` /
  `anyio.open_file`). The inert synchronous Rust-bridge subprocess was removed
  from `create_group`.
- **Repo/build hygiene (H-4, M-3):** runtime media/avatars are ignored by
  `.gitignore` and `.dockerignore`; committed fake media blobs removed; runtime
  dependencies pinned; unused `passlib` dropped.
- **Dead code / duplicate API (M-1, M-2):** removed unreachable WebSocket `ping`
  branch, dead `create_legacy_chat`, duplicate `/api/mls/key_packages` routes
  and the unused bridge path.
- **Migrations/logging (M-4, M-6):** startup logging goes through `logging`;
  `MIGRATIONS_REQUIRED=true` makes a failed Alembic upgrade stop startup
  (enabled by default in compose).

## Verification

```bash
pytest -q                 # 35 passed
ruff check app tests      # clean
python -m compileall -q app tests
python -m pip check
```
