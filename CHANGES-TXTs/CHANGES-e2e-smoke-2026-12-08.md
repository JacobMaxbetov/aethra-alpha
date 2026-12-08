# Browser E2E smoke — 2026-12-08

## Harness

- `tests/e2e/smoke.js` (Playwright, manual/local run; `tests/e2e/README.md`).
- Not in CI: needs a running server, Redis (auth rate limiter is fail-closed
  without it) and Chromium.

## Coverage (16/16 steps green)

- register 3 users; create a 3-member MLS group; group delivered to both peers;
- group message decrypted on both peers;
- F5 → group history readable;
- encrypted image: upload → download → decrypt on the peer;
- reaction rendered on the author and peer clients;
- pin shows a decrypted preview in the pins bar; unpin via ×;
- disappearing-message ⏱ badge on the optimistic bubble;
- second device of the same user via recovery phrase: history readable and a
  live MLS message decrypted;
- forward with media: decrypt → re-encrypt → re-upload → peer decrypts in the
  target chat;
- no empty bubbles; no uncaught page errors.

## Fixes found by the smoke

- `_htmlToElement()` dropped every root after the first one, so forwarded
  media/captions (forward-label + media + caption) rendered as an empty
  "Переслано" bubble. It now returns a `DocumentFragment` for multi-root HTML.
- `applyChatWallpaper()` was called before its `const` presets were
  initialized (TDZ); moved to `window.onload`.
- TTL was missing on optimistic bubbles: MLS relay responses now include
  `expires_at` (including duplicate replay), and the client applies it via
  `_applySentMetaToUi()`.

## Verification

- E2E: `16/16 steps passed`.
- `pytest -q`: 56 passed.
- `node --test tests/js/*.test.mjs`: 8 passed.
- `ruff check app tests`, `node --check app/static/app.js`,
  `node --check tests/e2e/smoke.js`: clean.
