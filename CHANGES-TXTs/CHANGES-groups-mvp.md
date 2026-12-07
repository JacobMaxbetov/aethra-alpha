# Groups MVP (Sprint C)

## Backend
- `ChatCreate.name` — опциональное имя группы
- Создание: `participant_ids.length > 1` → `chat_type=group` + MLS (до 50)
- `GET /api/chats/{id}/members` — список + `is_admin` (admin = creator)
- `POST /api/chats/{id}/members` — добавить участников (только admin)
- `PATCH /api/chats/{id}` — переименовать (только admin)

## Frontend
- Модалка «Новый чат»: вкладки **Личный** / **Группа**
- Группа: название + мультивыбор участников (@username → чипы)
- Список чатов: фиолетовый аватар + метка «группа» + N уч.
- Шапка группы: клик → info (участники, rename, invite)
- После invite — попытка `addParticipantToMlsGroup` (Welcome)

## Ограничения MVP
- Админ только создатель (без передачи прав)
- Нет kick / leave UI
- Каналы не делались

## Доработка UX
- Имя отправителя над чужими пузырями в группах
- `DELETE /api/chats/{id}/members/me` — выйти (admin передаётся следующему)
- `DELETE /api/chats/{id}/members/{user_id}` — kick (admin)
- Кнопки в модалке группы
