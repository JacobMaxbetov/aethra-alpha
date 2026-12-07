# Sprint A (часть) — outbox + offline statuses

## Что сделано

### 1. Очередь исходящих (IndexedDB `outbox`)
- Схема IDB поднята до версии **2**: store `keys` (как раньше) + store `outbox`.
- Каждое исходящее сообщение получает `client_msg_id` (UUID).
- Optimistic UI: пузырь появляется сразу со статусом `pending` / `queued`.
- Если сеть есть — POST `/api/messages/mls/relay` сразу.
- Если offline или HTTP-ошибка — запись в outbox, статус `failed` / `queued`.
- `flushOutbox()` вызывается:
  - при `window.online`
  - при reconnect WebSocket (`onopen`)
  - после login
  - по клику на бейдж «N в очереди» над полем ввода

### 2. Статусы в UI
| Статус | Значок |
|--------|--------|
| pending / queued / sending | ◷ |
| sent | ✓ |
| delivered | ✓✓ (серые) |
| read | ✓✓ (синие) |
| failed | ! (красный) |

`updateReadReceipt` и `renderMessages` / `renderNewMessage` используют общий `statusTicksHtml()`.

### 3. Баннер «Нет сети»
Фиксированная полоска сверху при `navigator.onLine === false`.

### 4. History-first send без живой MLS-группы
Отправка больше не требует `genixMLS.hasGroup()` в текущей вкладке:
если есть history-key (IDB / envelope), сообщение уходит с `history_payload` + opaque MLS placeholder.

## Что ещё не закрыто из Sprint A
- Идемпотентность `client_msg_id` на сервере (колонка / unique) — клиентский dedup пока локальный.
- Персист Identity/Group в WASM (ограничение сборки) — offline-чат опирается на history-key.
- Авто-retry с exponential backoff по таймеру (сейчас: online event + WS + ручной flush).
- Push / PWA — Sprint B.

## Как проверить
1. Открыть чат с уже установленным history-key (хотя бы один успешный сеанс ранее).
2. DevTools → Network → Offline → отправить текст → пузырь с ◷, бейдж «1 в очереди».
3. Online → сообщение уходит, статус ✓.
4. F5 → история расшифровывается через history_payload (как раньше).
