# Sprint E2 P0 continuation — 2026-12-08

## A. Media E2EE edge cases (block A)

- `app/static/media-safety.js` (new, loaded before `app.js`):
  - `sanitizeThumbDataUrl()` accepts only bounded `data:image/*` bitmap URLs
    (JPEG/PNG/WebP/GIF/…), rejects SVG, non-data schemes, control characters,
    quotes/angle brackets/backslashes; default cap 64 KiB.
  - `safeMediaDimension()` and `mediaAspectRatio()` validate `w`/`h`.
- `m.thumb` is no longer interpolated with a quote-only replace: it is
  validated and then `escHtml()`-escaped. `w`/`h` reach the CSSOM only as
  `digits/digits`.
- Media hydration:
  - per-frame state (`loading`/`done`/`error`) and a max of 3 attempts;
  - retry re-runs only the failed frame (loaded media is not re-downloaded and
    object URLs are not duplicated);
  - 401 refresh retry is bounded to one retry;
  - downloaded ciphertext is capped at 25 MiB + GCM tag (server upload limit);
  - blob URLs of the previous render are revoked once the container is
    replaced (the tracker existed but was never wired into `renderMessages`).
- Regression tests: `tests/js/media_safety.test.mjs` (Node built-in runner,
  8 tests) + CI step `node --test tests/js/*.test.mjs`.

## B. Groups / MLS multi-device consistency (block B, server-side)

- `tests/test_mls_groups.py` (new, 5 tests):
  - Welcome is stored per target user and readable from both devices/sessions
    of that user, repeatedly (F5), but not by other members or non-members;
  - multiple Welcomes are returned newest-first with an id tie-breaker, so a
    re-invite/resend is picked deterministically even when timestamps tie;
  - target must be a member; unknown group is indistinguishable from “not a
    member” (403);
  - after kick, Welcome fetch, Commit/application relay and history-key access
    are denied for every device of the removed user, while remaining members
    keep working;
  - relay payload/enum limits and the closed legacy `POST /api/mls/group`;
  - history-key envelope ACL: owner rotation, creator-only peer insert,
    no peer overwrite, non-member target rejected, kick lockout.
- No server model change: MLS crypto stays client-side (OpenMLS WASM); the
  server remains the ACL + opaque-storage source of truth.

## C. Reactions / forward production polish (block C)

- Reactions:
  - `GET /api/messages/message/{id}/reactions` returns 404 for deleted
    messages; bulk chat hydration excludes reactions of deleted messages;
  - client hydration is guarded against a chat switch while the request is in
    flight, drops stale entries (last reaction removed on another device) and
    re-renders all visible messages so old chips disappear.
- Long-press context menu: `touchcancel` handling, 10 px movement threshold,
  multi-touch cancel, and suppression of the synthetic click that used to close
  the menu immediately after opening.
- Forward:
  - media is decrypted, re-encrypted and re-uploaded into the target chat, so
    the forwarded bubble is downloadable there instead of referencing a media
    id bound to the source chat's ACL;
  - empty content is refused instead of producing an empty bubble;
  - non-finite (optimistic UUID) source ids are not sent as server metadata.
- Empty/invalid decrypted content no longer renders an empty bubble.
- `tests/test_reactions_forward.py` (new, 5 tests): aggregation + `me` per
  viewer, toggle add/remove, validation/ACL/kick, deleted-message hydration,
  forward metadata round-trip + `client_msg_id` idempotency, empty payload 422.

## Verification

- `pytest -q`: 49 passed.
- `node --test tests/js/*.test.mjs`: 8 passed.
- `ruff check app tests`, `compileall`, `node --check app/static/app.js`: clean.
