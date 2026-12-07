# Pins + disappearing messages (2026-08-24)

## Disappearing
- `chats.disappear_after_sec` — default TTL for **new** messages (0/null = off)
- Allowed: 30, 60, 300, 3600, 86400, 604800
- `messages.expires_at` set on send from chat default
- Background `message_expiry.expiry_loop` — soft-delete + crypto-shred ciphertext
- WS `messages_expired` with message_ids
- API: `PATCH /api/chats/{id}/disappear`
- UI: select in chat header

## Pins
- `messages.pinned_at`
- Max 5 pins per chat
- `POST/DELETE /api/messages/message/{id}/pin`
- `GET /api/messages/chat/{id}/pins`
- WS `message_pinned`
- UI: context menu, pins bar, badge on bubble

## Migration
`0012_pins_disappearing`

## Security notes
- Server never sees plaintext; only TTL/pin metadata
- Expired messages: ciphertext cleared (same as delete-for-all)
- Group disappear TTL: admin only; private: any member
