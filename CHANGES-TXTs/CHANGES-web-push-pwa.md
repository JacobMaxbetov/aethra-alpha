# Web Push + PWA

## Backend
- `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` in `.env` (see `gen_vapid_keys.py`)
- Table `push_subscriptions` (migration `0005`)
- `GET /api/push/vapid-public-key`
- `POST|DELETE /api/push/subscribe`
- After `mls/relay` application message → push to other chat members (**no plaintext**)

## Frontend / PWA
- `/sw.js` — push handler + minimal shell cache
- `/manifest.webmanifest` — installable
- Register SW on load; subscribe after login if «Уведомления» on
- Toggle in Settings turns subscribe/unsubscribe
- `?chat=ID` deep link from notification

## Test
1. Restart app (`docker compose up --build`) — alembic 0005
2. Chrome → login → allow notifications
3. Application → Service Workers → `/sw.js` active
4. Second user sends message while first tab **backgrounded** → OS notification
5. Click notification → focuses app
6. Settings → disable notifications → no more push

## Notes
- Localhost OK for Push in Chromium; Safari needs HTTPS + user gesture
- `notification_preview` does **not** put message text in push (E2EE) — body always «Новое сообщение»
- Production: regenerate VAPID (`python gen_vapid_keys.py`), do not reuse sample keys
