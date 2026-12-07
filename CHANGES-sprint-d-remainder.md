# Sprint D remainder — MLS Remove + leaf map

## Сделано
- `GenixMLS._leafByUser`: userId → leafIndex (founder=0, addMember max+1)
- Persist leaves в IDB (`mls_leaves_u…`)
- `addMember(mlsGroupId, kp, targetUserId)` пишет leaf
- `removeMember(mlsGroupId, userId)` → `propose_and_commit_remove` + commit
- `kickGroupMember`: Remove commit + relay, затем server DELETE
- Outbox backoff / @username — уже были в a0.2.1

## Ограничения
- Leaf map только у клиента, который делал add (обычно admin-основатель). Чужой admin без map → ACL-only kick.
- Нет WASM roster API — после Remove «дыры» в индексах; next leaf = max+1 (ок для MVP).
- Leave group: по-прежнему server-only (self-remove proposal не wired).

## Проверка
1. Группа 3 участника, founder добавляет обоих.
2. Исключить одного → лог `🔐 MLS Remove commit… relayed`.
3. Оставшиеся process commit; excluded → `removed_from_chat` + dropGroup.
4. F5 → leaf map restored from IDB.
