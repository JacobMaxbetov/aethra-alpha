# ESM migration of the web client (app.js / media-client.js / media-safety.js) — 2026-12-11

## What changed

- `app/static/app.js`, `app/static/media-client.js` and `app/static/media-safety.js`
  are now real ES modules. `index.html` loads a single entry:
  `<script type="module" src="/static/app.js?v=20">` (the separate classic
  `media-safety.js` / `media-client.js` tags are gone).
- Root `package.json` has `"type": "module"`, so the Node regression tests import
  `media-safety.js` directly (the `vm` sandbox loader was removed).
- `media-safety.js` exports its validators (`sanitizeThumbDataUrl`,
  `safeMediaDimension`, `mediaAspectRatio`, upload-retry policy) instead of
  publishing the `window.AethraMediaSafety` global; `media-client.js` imports
  them. Consumers are fail-closed by construction (no global fallback).
- Classic-script globals that inline `data-act` delegation used are re-registered
  explicitly in `app.js` (`Object.assign(window, {...})`, 70 handlers); three
  special cases (`openAttachPicker`, `closeSettingsOpenQrScan`,
  `onAttachFilesSelected`) are handled by the delegation switch / media-client.
  All 73 `data-act` names in the markup were checked against this list.

## Circular-import removal (audit finding)

- Before: `app.js` imported from `media-client.js` **and** `media-client.js`
  imported shared helpers/state from `app.js`. It only worked because all
  cross-imported bindings were used inside functions (no top-level access); one
  top-level use of `selectedChatId`/`currentUserId` would have hit the TDZ and
  broken page load.
- Now: the dependency is one-way (`app.js → media-client.js → media-safety.js`).
  `app.js` injects the host bindings via `configureMediaClient({...})`, with
  arrow getters for mutable state (`getCurrentUserId`, `getSelectedChatId`).
  `media-client.js` no longer imports `app.js`.
- Audit also found two functions (`buildMessageBodyHtml`, `hasRenderableBody`)
  that were still shared through the old global scope but not bridged after the
  migration — a runtime `ReferenceError` on message rendering. They are now
  exported/imported explicitly.

## New CI gate

- `npm run check:esm` (CI step "Frontend ESM graph/name check"):
  - `scripts/check-esm-names.mjs` type-checks the migrated modules and fails on
    TS2304 (Cannot find name) only — the exact "no longer imported" bug class.
    Full `checkJs` on these files is a larger migration (DOM typing errors).
  - `scripts/check-esm-graph.mjs` loads the real module graph under Node with
    DOM stubs: link errors, top-level exceptions, and re-introduction of the
    `media-client.js → app.js` cycle fail the check.
  - `app/static/aethra-globals.d.ts` declares the `lucide` vendor global.
- Verified the gate fails when `buildMessageBodyHtml` is removed from the
  import list, and passes otherwise.

## Verified

- `pytest -q` (64), `ruff check app tests`, `node --test tests/js/*.test.mjs` (10),
  `npm run typecheck`, `npm run check:esm` — all green.

## Not verified here

- Browser E2E (`tests/e2e/smoke.js`) was not run: it needs a running server,
  Redis and Playwright/Chromium. Run it before deploying the migration.
