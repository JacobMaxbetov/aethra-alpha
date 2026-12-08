# Aethra — Code Review

**Date:** 2026-12-04  
**Scope:** FastAPI backend (`app/`), static web client (`app/static/`), Alembic
migrations, deployment config, docs, test setup.  
**Method:** full static read-through; `python -m compileall` (syntax only);
targeted grep for security/quality sinks. **No test suite exists to execute**
(see H-2), and the directory is not a git repository, so there is no diff or
history to review.

> **Remediation status — 2026-12-04 (E2.5):** all four P0 findings (H-1…H-4,
> M-3) are fixed and covered by the restored suite: `pytest -q` → 35 passed,
> `ruff check app tests` clean. Dead code/duplicate KeyPackage routes (M-1,
> M-2) were removed, and migration startup can fail fast with
> `MIGRATIONS_REQUIRED=true` (M-4). Remaining work is P1/P2: frontend rendering
> hardening (M-5), observability (M-6), CSRF/secret-rotation notes (M-7/M-8),
> type-checking and docs housekeeping (L-2…L-6). See
> `CHANGES-TXTs/CHANGES-stabilization-2026-12-04.md`.

---

## 1. Verdict (initial review, before E2.5 remediation)

Aethra is an unusually complete, security-conscious **prototype**: real MLS +
history-key E2EE, httpOnly refresh rotation with reuse detection, strict CSP,
per-chat ACLs, media ciphertext offload, and well-documented design decisions.
The architecture is sound.

Production readiness is **not** blocked by the crypto design. It is blocked by
engineering hygiene:

1. one **broken security-relevant API path** (KeyPackage consume),
2. **no tests and no CI** despite documentation claiming green suites,
3. **blocking disk/network I/O on the async event loop** in the media/push hot
   paths,
4. **repo/build hygiene** (media blobs and secrets in the working tree, no
   version control, unpinned dependencies).

Treat these as a short stabilization sprint before continuing feature work on
groups/media/reactions.

### Scorecard (initial)

| Area | Score | Summary |
|---|---|---|
| Crypto / E2EE design | A− | MLS + history-key, WASM hash pinning, ciphertext-only server |
| Auth / sessions | A− | httpOnly refresh, rotation + family kill, short access TTL |
| Authorization / ACL | B+ | Consistent membership checks on HTTP + WS; a few dead/duplicate paths |
| Input validation / uploads | B | Magic bytes, EXIF strip, body caps, path-traversal guards |
| Async correctness | C | Sync file I/O and sync `webpush()` inside `async def` |
| Correctness of features | C+ | KeyPackage consume broken; dead branches/routes |
| Tests / CI | F | No `tests/` directory at all; claims are stale |
| Deploy / reproducibility | C+ | Compose is good; deps unpinned; blobs in image context |
| Frontend maintainability | C | 8k-line `app.js`, 57 `innerHTML` sinks, mostly escaped |
| Observability | C | Ops endpoint is good; app logging mostly `print`/default |

---

## 2. What is done well

- **Server is a blind relay.** Message and media payloads are opaque
  ciphertext; the server stores metadata only. `docs/CRYPTO_MODEL.md` documents
  the threat model and the F5/persist fallback honestly.
- **Session security is strong.** Access token lives in memory only; refresh is
  httpOnly + rotating; refresh reuse revokes the whole `sid` family
  (`app/routers/auth.py:121-205`). JWT `iss`/`aud`/`typ` are enforced
  (`app/core/security.py`).
- **WASM integrity pinning.** `app/static/mls-client.js:40-64` verifies a fixed
  SHA-256 of `openmls_wasm_bg.wasm` before instantiation — excellent defense
  against a compromised static host.
- **Defense in depth.** Content-Length + chunked body caps (`app/main.py:143-190`),
  CSP without `unsafe-inline`, no CDN, `nosniff`/`DENY`/Referrer-Policy,
  path-traversal checks on media (`app/routers/media.py:50-60`), avatar magic
  bytes + metadata stripping (`app/routers/users.py:340-378`).
- **ACLs are centralized and applied on both HTTP and WS.** `_require_chat_member`
  is used on send/history/edit/delete/media and on `join_chat`/`typing`/`mls_message`
  (`app/routers/messages.py`, `app/routers/websocket.py:171-300`).
- **Rate limiting is fail-closed** for auth/WS keys when `REQUIRE_REDIS=true`
  (`app/core/rate_limit.py:104-136`).
- **Media offload** is thoughtfully designed: idempotent peer put, checksum,
  `vps_pending` staging, purge-after-download, ops monitoring
  (`app/services/media_transfer.py`, `app/services/media_monitor.py`,
  `app/routers/ops.py`).
- **QR login** separates `exchange_token` from `session_id` and requires an
  ECDSA proof-of-possession (`app/routers/qr_login.py`).
- **Migrations** are versioned and startup does `alembic upgrade head` with a
  baseline stamp for legacy DBs (`app/main.py:296-390`).

---

## 3. Findings

Severity: **High** = fix before calling the area production-ready; **Medium** =
fix soon / schedule; **Low** = cleanup.

### High

#### H-1. KeyPackage consume endpoint is broken twice; one-time keys are never consumed

Two independent defects make `POST /api/key_packages/consume` fail on every call:

1. **Signature mismatch.** `consume_key_package` declares the owner as
   keyword-only (`* , _user_id`), but the router passes it positionally:

   ```python
   # app/services/mls_service.py:140
   async def consume_key_package(db, key_package_id: int, *,_user_id: int) -> bool:
   # app/routers/key_packages.py:67
   ok = await mls_service.consume_key_package(db, data.key_package_id, data.owner_user_id)
   ```

   → `TypeError: take 2 positional arguments but 3 were given`.

2. **Undefined name.** Even if called correctly by keyword, the body references
   `owner_user_id`, which is not a parameter:

   ```python
   # app/services/mls_service.py:146
   MLSKeyPackage.user_id == int(owner_user_id),
   ```

   → `NameError`.

**Impact:** the client calls this endpoint after a successful Welcome
(`app/static/app.js:2537-2549`) and only logs network failures, so the `500` is
silent. Key packages are never marked `used`. `get_key_packages` intentionally
peeks without consuming (`app/services/mls_service.py:127-129`), so the same
one-time KeyPackage can be handed out repeatedly — weakening the forward secrecy
of the initial MLS handshake and enabling replay-style reuse. It also keeps the
"unused KP" rows forever.

**Fix:** rename the parameter to `owner_user_id` (or `_user_id`) and make the
call site keyword-only; add a DB-level/test-level regression. Consider having
`consume` return a typed error and making the client treat non-2xx as a warning
that surfaces in diagnostics.

#### H-2. There is no test suite, but README and the roadmap claim passing tests

- `README.md` says “8 passed” and references `tests/test_storage_worker.py`,
  `tests/test_media_offload_unit.py`, `tests/test_media_transfer_integration.py`.
- `AGENTS.MD` says “38 pytest green” and lists QR/media/storage/auth/ACL tests.
- `requirements-test.txt` tells the reader to use `tests/conftest.py`.
- **Reality:** there is no `tests/` directory and no `test_*.py` file anywhere
  in the repository.

**Impact:** zero regression safety for a security-critical E2EE messenger. Every
claim of “tested” in the docs is currently false, and the KeyPackage bug above
would have been caught by a single endpoint test. This is the single largest
production-readiness gap.

**Fix:** restore the test suite (or remove the claims and stop advertising
coverage). Minimum viable matrix in §5. Wire `pytest` + a lint/type check into
CI before further feature work.

#### H-3. Blocking file/network I/O inside `async def` handlers

These run on the event loop and stall every other request/WS while they work:

- `app/routers/media.py:102` — `dest.open("wb")` + synchronous chunk writes for
  uploads up to 25 MiB.
- `app/services/storage_peer.py:62,94,119` — sync `path.open`, `dest.write_bytes`,
  and `sha256_file()` (called from the media upload handler and transfer jobs).
- `app/services/push_service.py:116` — synchronous `pywebpush.webpush()` in a
  loop over all subscriptions, inside `async def notify_user`.
- `app/routers/users.py:376` — synchronous avatar write (2 MiB, less severe).

**Impact:** one slow disk, SSHFS/NFS mount, or slow push endpoint blocks the
whole worker. With `APP_WORKERS=1` (the compose default) this is a trivial
availability problem; even with 2 workers it causes WS head-of-line blocking.

**Fix:** move file work to `anyio.to_thread.run_sync` / `asyncio.to_thread`;
offload `webpush()` to a thread or a small background queue; stream peer uploads
with an async file object or chunked reads.

#### H-4. Media blobs and local secrets live in the working/build tree

- `app/data/media/` contains real `*.bin` blobs (two currently).
- `.gitignore` does **not** ignore `app/data/`.
- `.dockerignore` does **not** exclude `app/data/`, and the Dockerfile does
  `COPY . .`, so local ciphertext blobs are baked into every image.
- `.env` is present in the working directory (correctly excluded from Docker
  and `.gitignore`, but there is no VCS to enforce that history is clean).

**Impact:** image bloat and accidental distribution of user ciphertext/backups;
if this tree is ever initialized as a git repo, blobs and possibly secrets can be
committed.

**Fix:** add `app/data/` (or at least `app/data/media/*.bin`) to `.gitignore` and
`.dockerignore`; keep only `.gitkeep`; mount volumes in compose (already done for
the app). Rotate any real secret that may have been shared outside `.env`.

### Medium

#### M-1. WebSocket `ping` branch is unreachable

`app/routers/websocket.py:204` already matches `"ping"` in
`("presence", "heartbeat", "ping")`, so the dedicated handler at line 311 never
runs. The earlier branch happens to send a `pong`, so behavior is *mostly* fine,
but the duplicate is dead code and the two payload shapes differ. Remove one and
keep a single contract.

#### M-2. Dead code and duplicate API surfaces

- `create_legacy_chat` (`app/routers/chats.py:221`) is unreachable:
  `create_chat` raises when `len(all_ids) > MAX_GROUP_MEMBERS`
  (line 138), then always takes the `<=` branch (line 142).
- Key packages are exposed twice: `/api/key_packages/*`
  (`app/routers/key_packages.py`) and `/api/mls/key_packages`
  (`app/routers/mls.py`). The client uses both (`app.js:1508`, `2458`, `4037`),
  which is confusing and doubles the maintenance/rate-limit surface.
- `POST /api/mls/group` returns `410` (`app/routers/mls.py:150-162`) but the
  surrounding `create_group` still carries a bridge code path that is inert.

**Fix:** delete dead branches/routes or mark them explicitly deprecated and
consolidate on one KeyPackage API.

#### M-3. Dependencies are not pinned

`requirements.txt` uses `>=` for FastAPI, SQLAlchemy, `python-jose`, `bcrypt`,
etc. A rebuild can silently pick up a breaking major version; supply-chain
reproducibility is weak for a crypto-adjacent app. Also, `passlib[bcrypt]` is
listed but the code uses `bcrypt` directly; `passlib` is unmaintained.

**Fix:** pin exact versions (or a lockfile such as `uv.lock`/`pip-compile`) and
remove unused dependencies.

#### M-4. Migration failures are logged and swallowed at startup

`app/main.py:47-52` catches any Alembic failure and logs a warning, then the app
continues serving. Combined with running `alembic upgrade` from every worker via
subprocess (`app/main.py:296-390`), a failed/partial migration can put the app
online against an old schema. The retry loop helps but is not a substitute for a
deploy-time migration gate.

**Fix:** fail fast in production (`MIGRATIONS_REQUIRED=true`), or run migrations
once as a dedicated init job and make app startup only verify the head.

#### M-5. Frontend is a single 8k-line file with many HTML sinks

> **Status 2026-12-08: ✅ rendering hardened.** All 57 `innerHTML` assignments
> were converted to DOM APIs/`textContent` (message bubbles, chat list, group &
> channel rosters, blocked list, sessions, pins, reactions, forward picker,
> search results, settings). One documented helper remains
> (`_htmlToElement()`, `app.js:4644`) for HTML produced exclusively by
> `buildMessageBodyHtml`/`groupSenderLabelHtml`, where every user value goes
> through `escHtml()`. Splitting `app.js` into modules is still open.
> Media metadata from decrypted payloads is additionally validated in
> `app/static/media-safety.js` (thumbnail must be a bounded `data:image/*`
> bitmap URL, `w`/`h` must be finite positive numbers) before it reaches the
> HTML builder.

`app/static/app.js` is 8061 lines and contains 57 `innerHTML` assignments. Most
interpolations are escaped (`escHtml`), but the pattern is fragile: one missed
`sender`/filename/`thumb` path becomes stored XSS. The CSP (`script-src 'self'`)
limits impact, but `innerHTML` still allows DOM clobbering and markup injection.
`m.thumb` is only quote-escaped (`app.js:3268`), not scheme-checked.

**Fix:** move rendering to DOM APIs/`textContent`, or centralize a strict
`html` tagged template that escapes by default; add a small lint rule banning raw
`innerHTML` interpolation. Split `app.js` into modules (auth, ws, media, render)
in a follow-up.

#### M-6. Observability is thin

> **Status 2026-12-08: ✅ core fixed.** `app/core/observability.py` configures
> structured logging (`LOG_FORMAT=json` → one JSON object per line, `LOG_LEVEL`),
> with an `X-Request-ID` contextvar set by an outermost HTTP middleware
> (propagates sanitized client ids, generates otherwise) and per-WS-connection
> ids. Access log per request (method/path/status/duration, no query strings),
> and `app/core/metrics.py` keeps in-process counters/gauges (HTTP total/4xx/5xx
> + duration, WS connections/disconnects, relay messages/duplicates), exposed
> via `GET /api/ops/metrics` (OPS_TOKEN, per-worker). Remaining: external
> metrics backend/Prometheus scrape config (endpoint is scrape-ready) and
> frontend error reporting.

The ops endpoint (`/api/ops/media-status`) is good, but application logging is
mostly `print()` in the Alembic startup path and default loggers elsewhere; there
is no request ID, structured logging, or metrics. For a production messenger,
debugging WS/MLS failures without correlation IDs will be painful.

**Fix:** configure `logging` (JSON formatter, levels, no secrets), add request IDs
and basic counters (WS connections, relay errors, media pending age).

#### M-7. Refresh-cookie CSRF posture is implicit

Refresh relies on `SameSite=Lax` + CORS and has no CSRF token. `Lax` blocks
cross-site POSTs in modern browsers, and the response only returns an access
token to the same-origin JS, so practical risk is low — but it is worth an
explicit note/test, especially if `COOKIE_SAMESITE=none` is ever used for a
cross-origin client.

#### M-8. Single HS256 secret, no rotation

All access and refresh tokens are signed with one `SECRET_KEY`; there is no
`kid`/multi-key verification path. Rotating the secret logs everyone out (a
deliberate trade-off, but undocumented). If the secret leaks, there is no
graceful rotation. At minimum document the rotation procedure and keep the key
out of the image.

### Low

- **L-1. Stale README.** It describes an “install into a0.2.1-fixed” flow with
  `cp` commands and “8 passed” tests, not the current repository. Rewrite it as
  a short quickstart.
- **L-2. Documentation sprawl.** Dozens of `CHANGES-TXTs/*.md` plus root
  `CHANGES-*.md`. Keep an index or move them under `docs/changes/`.
- **L-3. `print()` in production startup** (`app/main.py:348-387`). Fine for a
  dev log, but should go through `logging`.
- **L-4. `get_token_claims` disables `verify_exp`**
  (`app/core/security.py:89-101`). It is only used for bookkeeping, but the name
  invites misuse. Rename to `decode_token_unverified` and document call sites.
- **L-5. No CI configuration** (`.github/workflows/` absent). Add lint, tests,
  and a dependency audit.
- **L-6. Type checking is absent.** No `mypy`/`pyright` config; the KeyPackage
  bugs are exactly what a type checker catches.

---

## 4. Security review notes (what to keep)

- **Do not regress** the httpOnly refresh + access-in-memory model. It is the
  main reason a stored-XSS is not instantly a full account takeover.
- **Do not re-enable** Swagger/OpenAPI by default; current gating is correct.
- **Keep** the body-size middleware, CSP, `REQUIRE_REDIS` fail-closed behavior,
  and WASM SHA-256 pinning.
- **Watch** the broken KeyPackage consume (H-1): it is a protocol-integrity
  issue, not just a 500.
- **Watch** the synchronous `webpush()` (H-3): an attacker-controlled slow
  endpoint could be used for cheap worker starvation.
- **Consider** per-route rate limits on `/api/mls/relay` and `/api/messages/`
  (currently generic) once metrics exist.

---

## 5. Recommended test matrix (minimum)

1. **Auth/session:** register/login/refresh rotation, refresh reuse kills family,
   logout revokes, expired/`typ` confusion rejected.
2. **ACL:** non-member cannot read/send/edit/delete/media/join WS/relay; kicked
   member loses access immediately.
3. **Key packages:** upload → fetch → consume marks `used`; second consume
   returns 404; concurrent fetch/consume does not double-issue (Postgres).
4. **Messages:** idempotent `client_msg_id` (HTTP + relay), edit/delete ownership,
   block rules, disappearing expiry.
5. **Media:** upload/download ACL, size cap, path traversal, peer offline →
   `vps_pending`, transfer once → `peer` + local unlink.
6. **Groups/channels:** roles, invite limits/expiry, kick ban, channel publish ACL.
7. **QR login:** create/confirm/exchange PoP, replay/expired exchange rejected.
8. **Crypto unit-ish:** output shapes are opaque; recovery envelope round-trip
   (can be mocked at the API boundary).
9. **Static checks:** `ruff` (or flake8) + `mypy`; a pyflakes run would have
   caught H-1.

Use the existing `aiosqlite`/in-memory Redis plan described in
`requirements-test.txt`, plus a Postgres-backed job for `FOR UPDATE` semantics.

---

## 6. Prioritized remediation plan

### P0 — before more feature work (1 short sprint) — ✅ done 2026-12-04
1. ✅ Fix `consume_key_package` (H-1) + add test.
2. ✅ Restore a real test suite and CI; delete/repair false “tests green” claims
   (H-2). Current gate: 35 tests + ruff + compileall + pip check.
3. ✅ Move media/push blocking I/O off the event loop (H-3).
4. ✅ Clean repo/build hygiene: ignore `app/data`, exclude from Docker, pin deps
   (H-4, M-3).

### P1 — next
5. ✅ Remove dead WS/chat/MLS branches and consolidate KeyPackage API (M-1, M-2).
6. ✅ Make migrations fail-fast or a dedicated deploy step (M-4).
7. ✅ Add structured logging + request IDs + metrics (M-6; `LOG_FORMAT=json`,
   `X-Request-ID` middleware, `/api/ops/metrics`) + CI dependency audit (L-5).
8. ✅ Harden the frontend rendering path (M-5: innerHTML → DOM APIs; split into
   modules still open).

### P2 — when stabilizing the product
9. ✅ Document secret rotation / token key strategy (M-8) + CSRF posture
   (M-7) — `docs/SECRET_ROTATION.md`.
10. ✅ README quickstart (L-1) + change-doc index (L-2) —
    `docs/CHANGES_INDEX.md`.
11. 🟡 Type-check the codebase (L-6): `tsc --checkJs` over `media-safety.js` +
    `mls-client.js` in CI; `app.js`/`media-client.js` need a module migration
    before per-file checking.

---

## 7. Evidence index

| Finding | Primary evidence |
|---|---|
| H-1 KeyPackage consume | `app/services/mls_service.py:140,146`; `app/routers/key_packages.py:67`; `app/static/app.js:2537-2549` |
| H-2 no tests | no `tests/`; `README.md`; `AGENTS.MD`; `requirements-test.txt` |
| H-3 blocking I/O | `app/routers/media.py:102`; `app/services/storage_peer.py:62,94,119`; `app/services/push_service.py:116`; `app/routers/users.py:376` |
| H-4 repo hygiene | `app/data/media/*.bin`; `.gitignore`; `.dockerignore`; `Dockerfile` (`COPY . .`) |
| M-1 unreachable ping | `app/routers/websocket.py:204,311` |
| M-2 dead/duplicate | `app/routers/chats.py:138,142,221`; `app/routers/mls.py:21-25`; `app/routers/key_packages.py:13` |
| M-3 unpinned deps | `requirements.txt` |
| M-4 migration swallow | `app/main.py:47-52,296-390` |
| M-5 frontend sinks | `app/static/app.js` (8061 lines, 57 `innerHTML`); `:3268` |
| M-6 observability | `app/main.py:348-387`; no logging config |
| M-7 CSRF | `app/core/auth_cookies.py`; `app/routers/auth.py:136` |
| M-8 JWT rotation | `app/core/security.py` |

---

## 8. Bottom line

Keep the crypto and auth architecture. The four P0 items — especially restoring
tests and fixing KeyPackage consumption — are closed as of 2026-12-04; the
repo now has a reproducible test/CI gate. The remaining risk is P1/P2:
frontend rendering hardening, observability and type-checking, not the E2EE
design. `pytest -q` and `ruff check app tests` are the merge gate.
