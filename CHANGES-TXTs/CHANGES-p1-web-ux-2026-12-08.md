# P1 web UX — 2026-12-08

## 1. Chat-list search

- `#chatListSearchInput` in the sidebar; `onChatListSearch()` filters the
  rendered list by chat name and type (group/channel/private, RU/EN words).
- Empty states distinguish “no chats” from “nothing found”; the query survives
  list re-renders and is not confused with the in-chat message search.

## 2. Who may message me first

- New `users.message_privacy` column (`everyone` | `contacts` | `nobody`),
  migration `0016_message_privacy`.
- `PATCH /api/users/me/privacy/messages`; value is returned only to its owner
  (`/users/me`, `/users/{id}` for self), never to other users.
- Enforcement on starting a **new** 1:1 chat:
  - blocks always win;
  - `nobody` rejects new chats;
  - `contacts` requires any shared chat (group or private);
  - an existing 1:1 chat is returned instead of blocked (`find_private_chat`),
    so continuing a conversation never breaks;
  - outgoing chats from a restricted user are unaffected.
- Settings → Privacy now has a real select instead of the decorative toggle.
- Tests: `tests/test_message_privacy.py` (4).

## 3. Disappearing messages / pins UX

- Pin chips show a decrypted preview (text or Фото/Видео/Голосовое/Файл) and an
  inline × to unpin; hydration is guarded against a chat switch.
- `GET /chat/{id}/pins` no longer returns expired disappearing messages.
- Bubbles with `expires_at` show a ⏱ remaining-TTL badge, refreshed every 30 s;
  the existing WS `messages_expired` path already clears pins.

## 4. Wallpapers / notifications

- Chat wallpaper presets (Aurora / Emerald / Sunset / Solid) plus a custom
  colour picker, persisted in `localStorage` (`aethra_chat_wallpaper`) and
  applied to the message area; “Сбросить” restores the default.
- Notification toggles persist and apply where E2EE allows (push
  subscribe/unsubscribe, typing indicator); a text preview in a push is
  impossible because the server never sees plaintext.

## 5. @username in “New chat”

- The modal already accepted `@name`; the lookup endpoint is now
  case-insensitive (exact match first, then `lower()` fallback) and tested in
  `tests/test_username_lookup.py`.

## Verification

- `pytest -q`: 54 passed.
- `node --test tests/js/*.test.mjs`: 8 passed.
- `ruff check app tests`, `node --check app/static/app.js`: clean.
