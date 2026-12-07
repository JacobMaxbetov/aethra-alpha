# Reply / Edit / Delete

## Backend
- Миграция `0004_message_actions`: `messages.reply_to_id`, `messages.edited_at`
- `POST /api/messages/mls/relay` принимает `reply_to_id`
- `PATCH /api/messages/message/{id}` — правка ciphertext (только автор)
- `DELETE /api/messages/message/{id}?scope=all|me` — soft-delete для всех (автор) / no-op для me
- WS: `message_edited`, `message_deleted`

## Frontend
- Reply: ПКМ → Ответить → бар над полем; quote в plaintext JSON (`reply_to`)
- Edit: только свои → бар «Редактирование» → PATCH
- Delete: для всех (confirm) или только у себя (localStorage)
- Рендер: цитата, «Сообщение удалено», метка «изм.»

## После деплоя
`alembic upgrade head` (или просто рестарт app — startup сам upgrade head)
