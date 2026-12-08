# TTL на optimistic-сообщениях + fragment-фикс `_htmlToElement` — 2026-12-08

## Disappearing TTL для отправленных сообщений

- MLS relay (`POST /api/messages/mls/relay`) возвращает `expires_at` в ответе на
  новое сообщение и на duplicate-replay; channel `POST /api/messages/` отдаёт
  его через `MessageResponse`.
- `_deliverToServer()` в `app.js` теперь возвращает `{ id, expires_at }` вместо
  голого id; outbox-flush и очередь канала используют `_applySentMetaToUi()`,
  чтобы обновить optimistic-пузырь (client id → server id) и сразу добавить
  ⏱-бейдж TTL, не дожидаясь WS/перерендера.
- Регрессия: `tests/test_message_expiry_api.py` (2 теста) — relay-ответ и
  duplicate-replay с одинаковым `expires_at`; истёкшие pins не отдаются.

## `_htmlToElement`: multi-root HTML

- Внутренние билдеры могут давать несколько корневых узлов (forward-label +
  media + caption, reply-quote + text). Хелпер возвращает `DocumentFragment`
  для multi-root разметки вместо молчаливой потери всего, кроме первого
  элемента. Все call sites только `appendChild()`.

## Обои чата

- `applyChatWallpaper()` перенесён из module-init в `window.onload`: DOM к
  моменту применения уже существует.

## Verification

- `pytest -q`: 56 passed.
- `node --test tests/js/*.test.mjs`: 8 passed.
- `ruff check app tests`, `node --check app/static/app.js`: clean.
