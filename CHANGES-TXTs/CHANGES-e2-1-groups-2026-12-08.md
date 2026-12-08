# E2-1 Groups / MLS → production path — 2026-12-08

## Проблема

Leaf-карта группы (`userId → leaf_index`) жила только в IndexedDB того
устройства, которое добавляло участника. После F5 на другом устройстве,
на втором устройстве того же пользователя или у другого admin'а Remove
деградировал до ACL-only. Хуже: OpenMLS **переиспользует** освободившийся
leaf после Remove (проверено эмпирически), а клиент считал новый leaf как
`max+1` — после первого кика это могло удалить из MLS-группы **чужого**
участника.

## Сервер: реестр leaf'ов

- `mls_group_members.leaf_index` (nullable) + `UNIQUE(mls_group_id, leaf_index)`,
  миграция `0017_mls_leaf_index` (batch mode, работает и на SQLite).
- Основатель при создании чата получает leaf 0 (он всегда корень
  `Group.create_new`).
- `POST /api/mls/welcome` принимает `target_leaf_index` от адден'а и
  сохраняет его в реестр: повтор для того же адресата разрешён, занятый
  другим участником leaf → 409, диапазон 0..65535 (422 на negative).
- `GET /api/mls/group/{mls_group_id}/leaves` (только участники) отдаёт
  `[{user_id, leaf_index}]` — карта восстанавливается после F5 и на любом
  устройстве. Leaf index — публичные метаданные дерева, ключей там нет.
- Kick/leave уже удаляют строку `mls_group_members` → реестр чистится сам.

## Клиент

- `mls-client.js`:
  - `_nextLeafIndex()` теперь берёт **наименьший свободный** leaf (как OpenMLS),
    а не `max+1`;
  - `applyLeafMap()` / `getLeafEntries()` / `forgetLeaf()` — синхронизация
    карты с реестром;
  - `canSafelyRemove()` выполняет Remove только если все участники чата
    имеют известный и уникальный leaf (иначе ACL-only, без риска снять чужого).
- `app.js`:
  - `syncMlsLeafMap()` вызывается перед add / join / kick / leave;
  - Welcome отправляется вместе с `target_leaf_index`;
  - после `chat_members_updated` вышедший/кикнутый убирается из карты;
  - убран Add-commit на `chat_members_updated` у каждого admin'а: Welcome
    рассылает только инициатор, иначе параллельные коммиты расходят эпохи
    MLS-группы (второй путь — `request_welcome`).

## Admin UX

- Клик по заголовку группы открывал группу **и** профиль поверх неё
  (не хватало `return`) — модалка профиля перекрывала кнопки управления.
- При 50 участниках поля/кнопки приглашения отключаются, плейсхолдер
  «Лимит 50 участников»; ошибка сервера всё равно показывается через
  `_apiDetail`.

## Тесты

- `tests/test_mls_groups.py` (+2): реестр leaf'ов (основатель 0, welcome с leaf,
  чтение любым участником/устройством, 403 вне группы, 409 конфликт,
  422/400 валидация) и очистка реестра после kick/leave.
- E2E browser smoke: +5 шагов (21/21) — kick со **второго устройства** другого
  admin'а через реестр (проверяется, что Remove commit реально ушёл), участники
  расшифровывают сообщения в новой эпохе, leave со второго устройства,
  состояние группы после kick/leave/F5, без uncaught page errors.

## Проверка

- `pytest -q`: 58 passed.
- `node --test tests/js/*.test.mjs`: 8 passed.
- Browser E2E: 21/21 steps passed.
- `ruff check app tests`, `node --check app/static/{app,mls-client}.js`: clean.
