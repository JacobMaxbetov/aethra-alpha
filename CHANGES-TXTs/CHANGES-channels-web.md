# Channels — backend + Web UI (2026-09-19)

## Backend
- Migration 0013_channels
- ChannelKeyEnvelope, services/channels.py, routers/channels.py
- send_message: admin-only publish for channels
- ChatResponse: description, is_public, subscriber_count

## Web
- Tab «Канал» in new chat modal
- Create channel, list badge, info modal, invite, leave, admin ACL on compose
- Invite join dual-path (group then channel)

## Next
- Channel key envelopes ECDH + encrypt messages with channel key
- Reactions UX polish in channels
