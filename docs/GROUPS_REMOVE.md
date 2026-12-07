# Groups — kick / MLS Remove (product decision)

**Статус:** зафиксировано 2026-07-31 (конец Sprint D).

## Поведение для пользователя

- **Исключение из группы всегда работает** через server ACL (`chat_participants`).
- Исключённый не получает новые сообщения, не может писать, видит `removed_from_chat`.
- UI не показывает «crypto remove failed».

## Крипто-Remove (best-effort)

- WASM: `propose_and_commit_remove(leaf_index)`.
- Клиент хранит **локальный** leaf-map (userId → index): founder = 0, локальный `addMember` → max+1, map в IndexedDB.
- При kick: если leaf известен → Remove commit + relay, затем server DELETE.
- Если leaf неизвестен (другой admin, map потерян) → **только ACL** + warn в консоли.

## Что это НЕ ломает

- Лимит 50 участников (считается по БД, не по leaf index).
- Производительность чата / F5 / history.
- E2EE plaintext (сервер по-прежнему не видит текст).

## Что не обещаем

- Гарантированный MLS Remove от любого admin без leaf-map.
- Audit-grade «исключённый математически вне эпохи» без roster API в WASM.

## Следующий шаг (не D2)

Пересборка openmls_wasm с `Group.members()` / leaf после add — тогда map не нужна.
