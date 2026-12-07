# P1.3 — QR /exchange proof of possession — 2026-10-03

## Что сделано

На `POST /api/auth/qr/{session_id}/exchange` помимо `exchange_token` требуется
**`client_proof`**: ECDSA P-256 SHA-256 подпись (raw r‖s, base64url) сообщения

```
aethra-qr-exchange-v1|{session_id}|{exchange_token}
```

ключом, соответствующим `client_pubkey_jwk` из `/create`.

### Зачем

- `session_id` в QR → публичен
- `exchange_token` только в HTTP /create → уже закрывал «сфотографировали QR»
- **PoP** закрывает сценарий: украли `exchange_token` (XSS/лог), но нет ephemeral private key в памяти Device A

### Сервер

- `app/core/crypto_util.py` — `verify_p256_es256_raw`, `qr_exchange_proof_message`
- `app/schemas/qr_login.py` — `QrExchangeRequest.client_proof` (required)
- `app/routers/qr_login.py` — проверка после `exchange_token`, до `consumed`

### Клиент

- `app/static/app.js` — `_qrExchangeProof()`: export ECDH JWK → import ECDSA → sign
- `_finishQrLogin` шлёт `{ exchange_token, client_proof }`

### Совместимость

Breaking для любых клиентов, которые ещё шлют только `exchange_token`.
Встроенный web-клиент обновлён. Миграций БД нет.

## Deploy

```bash
docker compose up -d --build app
# hard-refresh браузера (app.js no-cache)
```
