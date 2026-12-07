# Sprint E — Message UX 2.0 (reactions, forward, local search)

**Date:** 2026-08-24

## Delivered

### Reactions
- Table `message_reactions` (message_id, chat_id, user_id, emoji) + unique (message, user, emoji)
- Whitelist emoji: 👍 👎 ❤️ 🔥 😂 😮 😢 🎉 👏 🤔
- `POST /api/messages/message/{id}/reactions` — toggle add/remove
- `GET /api/messages/message/{id}/reactions`
- `GET /api/messages/chat/{id}/reactions` — bulk hydrate
- Membership ACL + rate limit 60/min
- WS `message_reaction` fan-out with aggregated summary
- Client: context-menu picker, chips under bubble, live update

### Forward
- Columns `messages.forwarded_from_message_id` / `forwarded_from_chat_id`
- Relay + HTTP send accept metadata
- Client: context «Переслать» → modal chat list → re-encrypt via existing send path
- Plaintext JSON may include `forwarded: true`; UI label «Переслано»

### Local search
- Search button in chat header
- Filters rendered messages by **decrypted** `mlsPlaintextCache` (no server plaintext)

## Migration
`0011_reactions_forward` (revises 0010)

## Files
- `app/models/reaction.py` (new)
- `app/models/message.py`
- `app/schemas/message.py`
- `app/routers/messages.py`
- `app/ws_manager.py`
- `alembic/versions/0011_reactions_forward.py`
- `alembic/env.py`
- `app/static/app.js`, `index.html`, `genix-app.css`
- `AGENTS.MD`

## Not in this sprint
- Disappearing messages, pins
- Server-side full-text search (intentionally local/decrypted only)
- Reaction on media-only edge cases polish
