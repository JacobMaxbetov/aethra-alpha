# Logout + QRCode import fix — 2026-10-03

## Logout «ничего не делает» / остаёшься в аккаунте

**Причина:** `fetch('/api/auth/logout')` без `credentials: 'include'` и без
`Authorization` → сервер не чистил httpOnly `aethra_refresh` → после F5
`autoLogin` снова поднимал сессию.

**Фикс клиента:** `credentials: 'include'`, Bearer если есть, сброс UI/WS,
`window.logout = logout` для `data-act`.

**Фикс сервера:** `/logout` не требует валидный access (Bearer optional);
всегда чистит cookie и revoke по cookie/jti.

## QR: `QRCode.toDataURL is not a function`

ESM default export: `mod.default || mod` в `_loadQrcodeLib`.

## Cache bust

`app.js?v=13` в `index.html`.
