# Реализация входа по QR-коду — заметки по отклонениям от дизайн-документа

См. основной документ: `genix-qr-login-design.md`. Бэкенд (`app/routers/qr_login.py`,
`app/models/qr_login.py`, `app/schemas/qr_login.py`) уже был реализован практически
1:1 по дизайну. Ниже — то немногое, что в реализации отличается от исходного текста
дизайн-документа, и почему.

## 1. `/exchange` не требует `refresh_bootstrap`

Дизайн (§4.4) предполагал, что Device B кладёт в зашифрованный payload
`refresh_bootstrap` — одноразовый токен, который Device A обменивает на
access_token. В реализации `confirmed_user_id` сохраняется на сервере в открытом
виде уже на шаге `/confirm` (сервер узнаёт пользователя из его Bearer-токена —
это обычная, проверяемая сервером аутентификация), а `session_id` (uuid4, 122 бита
энтропии) сам по себе уже является capability-токеном, которым Device A владеет с
момента `/create`. Поэтому `/exchange` выдаёт `access_token` напрямую по
`confirmed_user_id`, не требуя расшифровывать `payload_ciphertext` для этого.

Шифротекст в реализации нужен ТОЛЬКО для доставки Device A account-level recovery
keypair — то, что делает вход бесшовным (не нужно вводить recovery-фразу).

Если в будущем понадобится более строгая модель (например, требовать от Device A
доказательства владения ephemeral private key на `/exchange` — скажем, подписи
челленджа), это отдельное усиление, см. комментарий в начале
`app/routers/qr_login.py`.

## 2. Клиент получает `client_pubkey_jwk` из ответа `/scan`, а не отдельным запросом

Дизайн не уточнял явно, как именно Device B "достаёт" `client_pubkey_jwk` сессии
(§4.4, шаг 1) — QR несёт только `session_id` и `fp` (§4.1), сам ключ в него не
зашит. В реализации `POST /qr/{id}/scan` (который Device B и так вызывает сразу
после распознавания QR камерой) в ответе, помимо `{"status": "scanned"}`, теперь
возвращает `client_pubkey_jwk` — без лишнего round-trip. Это не секрет: то же самое
значение уже было доступно любому, кто отсканировал публичный QR-код — только в
виде отпечатка (`fp`), а не самого JWK. Добавлена схема `QrScanResponse`.

## 3. Клиентская часть (было не сделано в первом проходе)

- Кнопка «Войти по QR-коду» на экране логина → модал `qrLoginModal` (Device A):
  генерация эфемерной ECDH P-256 keypair через WebCrypto, `POST /qr/create`,
  рендер QR (динамический `import('https://esm.sh/qrcode@1.5.4')` — тот же паттерн,
  что уже использовался для bip39 в recovery-флоу), WS с fallback на polling.
- Кнопка со значком QR в сайдбаре → модал `qrScanModal` (Device B): камера
  (`getUserMedia`) + декодирование (`import('https://esm.sh/jsqr@1.4.0')`),
  `POST /scan`, экран сверки `fp`, `POST /confirm` / `POST /deny`.
- `login()` и `finishQrLogin()` (после `/exchange`) теперь используют общий
  `completeLogin()` — раньше этот хвост (сохранить токен, `connectWebSocket()`,
  `loadMyChats()`, `initMLS()`, ...) был продублирован только в `login()`.
- Account-level recovery keypair, полученный по QR, кэшируется той же функцией
  `_cacheAccountKeypair()`, что и recovery-флоу — поэтому `ensureAccountKey()`
  внутри `initMLS()` находит его уже на месте и не запрашивает recovery-фразу.

## 4. Тесты (было не сделано в первом проходе)

`tests/test_qr_login.py` + `tests/conftest.py`, покрывают чеклист §9 дизайна
пункт за пунктом — детали и оговорка про недоказуемость "confirm с чужим
ciphertext отклоняется" на сервере (блайнд-релей) — см. docstring в начале
файла теста.

**Не проверено исполнением** — в среде подготовки этого изменения не было
доступа в сеть, поэтому `pytest`/`fastapi`/`sqlalchemy`/`aiosqlite` и т.д. не
установить и тесты не прогнать. Код синтаксически проверен (`py_compile`,
`node --check` для извлечённого `<script>`), но перед тем как полагаться на
зелёный CI, стоит прогнать самим:

```bash
pip install -r requirements.txt -r requirements-test.txt
pytest tests/test_qr_login.py -v
```
