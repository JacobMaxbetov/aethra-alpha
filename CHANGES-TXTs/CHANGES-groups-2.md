# Groups 2.0 — роли, invite-link, лимит 50, kick/leave + MLS note

## Backend
- Миграция `0009_group_roles_invites`:
  - `chat_participants.role` (`admin` | `member`), backfill creator → admin
  - таблица `chat_invites` (token, expires, max_uses, revoke)
- `app/services/groups.py` — MAX_GROUP_MEMBERS=50, admin checks, promote last-admin on leave
- API:
  - admin = роль, не только mls_groups.creator_id (creator_id = primary admin для legacy)
  - PATCH /api/chats/{id}/members/{user_id}/role — admin|member
  - POST/GET /api/chats/{id}/invites, DELETE .../invites/{token}
  - GET /api/chats/invites/preview/{token}, POST /api/chats/invites/join/{token}
  - kick/leave/rename/add — любой admin; нельзя снять/кикнуть последнего admin
  - лимит 50 на create / add / join-by-invite
- ChatResponse.my_role, ChatMemberResponse.role

## MLS remove
- openmls_wasm не экспортирует propose_and_commit_remove — настоящего Remove-commit нет
- Источник истины после kick: chat_participants (ACL на relay/WS)
- Клиент исключённого: dropGroup(mls_group_id) на removed_from_chat
- GenixMLS.removeMember — stub до пересборки WASM

## Frontend
- Модалка группы: назначить/снять админ, создать invite-ссылку, копировать
- ?invite=TOKEN после login → preview + join
- my_role === admin для admin-панели

## Deploy
docker compose up --build
# startup: alembic upgrade head → 0009
