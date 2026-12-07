# Security + Crypto Audit Sprint (2026-08-24)

## Scope
Full pass over server crypto/security surface and alignment with `docs/CRYPTO_MODEL.md` / AGENTS.

## Findings (no critical P0 open holes)

### Already solid (prior batches)
- JWT: short access, refresh + jti blacklist, REQUIRE_REDIS fail-closed
- Login: timing-safe dummy bcrypt, HIBP k-anonymity, rate limits IP+user
- Password: SHA-256 prehash + tagged bcrypt, rehash on login
- WS: membership on join/typing/mls_message/mls_signal; legacy message disabled; rate window
- Messages/media/history_keys/mls: membership + block checks
- history_keys overwrite: only owner may replace existing envelope
- Media: stream upload, size limit, membership on download; storage path UUID + traversal guard + hmac_equal token
- Avatar: magic bytes JPEG/PNG/WebP
- Body size middleware + CSP (script-src no unsafe-inline)
- QR: separate exchange_token, hashed storage, rate limits, tests
- Recovery: P-256 JWK validation, KDF bounds, rate limits
- Delete message: crypto-shred ciphertext

### Closed in this sprint (P1 hardening)
1. **Rate-limit** `POST /api/history_keys/` (30/min/user) — DoS/DB spam protection
2. **Rate-limit** KeyPackage upload (`/api/key_packages/` and `/api/mls/key_packages`) 20/min/user
3. **Idempotency** `client_msg_id` on legacy `POST /api/messages/` (parity with MLS relay + unique index 0007)
4. **AGENTS.MD / status** updated: WASM persist is product reality; E2EE offline after F5 no longer P0; media offload marked partial

### Remaining (not closed — scope/size)
| Pri | Item |
|-----|------|
| P1 | CSP: Tailwind CDN + style-src unsafe-inline → needs frontend build / compiled CSS |
| P1 | Outbox exponential backoff timer (currently event-driven only) |
| P1 | MLS Remove: wire kick UI → propose_and_commit_remove + leaf_index for remaining members |
| P2 | Broader automated tests beyond QR + media offload |
| P2 | Production Tailscale + disk monitoring for media offload |

## Trade-offs
- Rate limits use existing Redis/in-memory path; auth-ish keys already fail-closed under REQUIRE_REDIS.
- client_msg_id on MessageCreate is optional; unique constraint still allows multiple NULL.

## Files touched
- `app/routers/history_keys.py`
- `app/routers/key_packages.py`
- `app/routers/mls.py`
- `app/routers/messages.py`
- `app/schemas/message.py`
- `AGENTS.MD`
- `CHANGES-TXTs/CHANGES-security-crypto-audit-2026-08-24.md` (this file)
