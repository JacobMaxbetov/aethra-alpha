# Fix: пустой экран без чата + outbox привязан к user_id

## 1. «Выберите чат»
- Пока `selectedChatId === null`: виден `#chatEmptyState` (иконка, текст, кнопка «Новый чат»).
- Скрыты шапка профиля чата, лента сообщений, поле ввода, скрепка, send.
- `selectChat()` → `#chatActivePanel` visible.
- `logout()` / старт → снова empty state.
- `backToSidebar()` (мобилка) определён: сайдбар назад, empty state.

## 2. Outbox ↔ user_id
- В очередь пишется `user_id: currentUserId`.
- `flushOutbox` / бейдж считают **только** записи текущего пользователя.
- После login: `outboxPurgeOtherUsers()` — чужие записи с другого аккаунта на том же origin удаляются.
- Старые записи без `user_id` (из прошлой сборки) **не** flushятся автоматически (безопасно).

## 3. Send без чата
- Явный `alert('Выберите чат')` + поле ввода недоступно визуально (нет active panel).

## Тест
1. После login справа «Выберите чат», ввода нет.
2. Открыть чат — появляется ввод и история.
3. Offline send → outbox с user_id → logout → login **другим** user → чужой outbox не уходит.
4. Login тем же user → flush своих.
