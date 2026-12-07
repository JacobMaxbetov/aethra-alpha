# Sprint B — блокировка + last seen privacy

## Backend
- Таблица `user_blocks` (миграция `0006_blocks_last_seen`)
- Колонки `users.last_seen_at`, `users.last_seen_visibility` (`everyone` | `contacts` | `nobody`)
- `app/services/privacy.py` — проверки блока, contacts, can_see_last_seen, touch_last_seen
- API:
  - `POST /api/users/me/block/{user_id}` / `DELETE` — блок / разблок
  - `GET /api/users/me/blocked` — список
  - `PATCH /api/users/me/privacy/last-seen` — политика видимости
  - `GET /api/users/{id}` — отдаёт `last_seen_at` только если разрешено; флаги `is_blocked_by_me` / `is_blocking_me`
- Создание чата и отправка сообщений (в т.ч. MLS relay) отклоняются при взаимном блоке (private 1:1)
- При WebSocket-auth обновляется `last_seen_at`

## Frontend
- Профиль собеседника: last seen строка + кнопка «Заблокировать / Разблокировать»
- Настройки → Приватность: select last seen + живой список блокировок

## После деплоя
Рестарт app (startup делает `alembic upgrade head`) или вручную `alembic upgrade head`.
