# Realtime: сообщения без клика по чату

## Было
- `leave_chat` при смене диалога → WS только для открытого чата
- `mls_message` обрабатывался только если `chat_id === selectedChatId`
- Список чатов без превью и unread

## Стало
- `joinAllChats()` после `loadMyChats` и на WS reconnect
- `leave_chat` при select убран
- `onRealtimeMessage` кладёт в `messagesCache[chatId]`, превью, unread, сортировка
- Открытый чат: `renderNewMessage`; закрытый: бейдж
- Свой send обновляет превью «Вы: …»
