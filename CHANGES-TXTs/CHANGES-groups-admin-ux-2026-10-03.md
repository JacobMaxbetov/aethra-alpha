# Groups admin UX polish — 2026-10-03

## Баги
1. **Invite / kick MLS** использовали `selectedChatId` вместо id группы из модалки → Welcome/Remove уходили не в тот чат.
2. **Rename** обновлял имя только у выбранного чата, не у группы из модалки.
3. **Ошибки API** — `detail` массивом FastAPI не читался (пустой alert).
4. **Модалка** не обновлялась по WS `chat_members_updated`.

## Улучшения
- Счётчик участников: `N / 50`
- После invite: MLS add с правильным `chat_id`; ACL остаётся source of truth
- WS: admin с live MLS сам шлёт Welcome на `added_user_ids`
- `window.*` для data-act: open/hide/rename/invite/kick/leave
- `credentials: 'include'` на invite/kick/link
- cache bust `app.js?v=14`

## Проверка
1. Группа → инфо → добавить @user → список обновляется, лимит виден
2. Kick → участник уходит у обоих; исключённый видит alert
3. Rename → имя в шапке и списке
4. Ссылка-приглашение → copy → join с другого аккаунта
