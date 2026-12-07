# Aethra rebrand + hardening (2026-09-10)

## Rebrand GeniX → Aethra
- Product name, JWT issuer/audience (`aethra-server` / `aethra-client`)
- Redis keys: `aethra:ws`, `aethra:online:`
- DB defaults: user/db `aethra`
- Loggers: `aethra.*`
- Push title, static CSS/JS filenames (`aethra-tailwind.css`, `aethra-app.css`)
- Docker/env examples, docs strings in active code paths

## Security / hardening
1. Removed DEBUG print leaking `mls_group_id` in chats create
2. `get_current_user`: missing user → 401 Invalid token (not 404)
3. CSP: no Google Fonts (`style-src`/`font-src` = `'self'` only)
4. Frontend: removed Google Fonts links (system font stack)
5. CORS: explicit methods/headers (no `*`)
6. Structured logging instead of operational `print` in main, ws_manager, rate_limit, chats, messages, websocket, push

## Notes
- Rotate SECRET_KEY if old `.env` was shared
- Fresh Redis/DB namespace after rebrand (old `genix:*` keys unused)
- httpOnly cookie for refresh still recommended next step

## Round 2
7. MLS bridge: if binary missing, return neutral stub (no subprocess noise); real E2EE remains client WASM
8. Bridge debug/error → structured logging

## Round 3 — httpOnly refresh + UTC

### Refresh cookie
- Cookie name: `aethra_refresh`, path `/api/auth`, HttpOnly, SameSite=lax (configurable), Secure via `COOKIE_SECURE`
- Set on: `/api/auth/register`, `/login`, `/refresh`, QR `/exchange`
- Cleared on: `/logout` and failed refresh
- `/refresh` accepts token from **cookie (preferred)** or JSON body (migration)
- Access token remains in JSON body (Bearer header)

### Frontend (required for cookie path)
```js
// all auth requests:
fetch('/api/auth/refresh', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: '{}' })
// login/register: credentials: 'include' to store Set-Cookie
// stop relying on localStorage for refresh when ready; access can stay in memory
```

### datetime
- All `datetime.utcnow()` → `datetime.now(timezone.utc)`

## Round 4 — cookie-only refresh

### Backend
- JSON responses from register/login/refresh no longer include `refresh_token`
- QR exchange returns `refresh_token: null` (cookie still set)
- Refresh still accepts optional body for one-release compatibility

### Frontend (`app/static/app.js`)
- Refresh only via `credentials: 'include'` + empty body
- No `aethra_refresh` in localStorage (legacy key cleared on save/clear)
- login/register/QR exchange use `credentials: 'include'`
- `apiFetch` retries refresh on any 401 (cookie)
- `logout` calls `POST /api/auth/logout` with credentials

### Tests
- `tests/test_auth_cookies.py` — cookie set, body without refresh, refresh from cookie, logout clear

## Round 5 — access memory-only + COOKIE_SECURE
- Access JWT only in JS memory (`token` var); stripped from localStorage/sessionStorage
- Reload → `/api/auth/refresh` with httpOnly cookie
- `COOKIE_SECURE` in `.env` / compose (false on local HTTP; true on HTTPS prod)

## Round 6 — lifespan + Pydantic v2 + tests
- FastAPI lifespan (startup/shutdown WS + cancel bg tasks); removed on_event
- Settings/schemas: ConfigDict / SettingsConfigDict; min_length/max_length
- tests/test_auth_session.py — refresh reuse kills family; logout invalidates access
- tests/test_membership_acl.py — non-member 403 on chat history

## AGENTS.md 2026-09-12
- Priority: graduate Media/Groups/Reactions from MVP before native clients
- Clients last when server+web ready

