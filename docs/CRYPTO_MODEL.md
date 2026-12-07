# GeniX — product-модель E2EE

**Статус:** обновлено 2026-07-31 (WASM persist Sprint D+).

## Кратко

| Путь | Когда работает | Где живут ключи |
|------|----------------|-----------------|
| **History AES-GCM** | Всегда после boot recovery / account key | IndexedDB (клиент) + `history_key_envelopes` на сервере (ciphertext) |
| **Live MLS** | Пока Identity/Group в памяти **или** после F5 при успешном restore | RAM + **encrypted** snapshot в IndexedDB (`genix_mls`) |

После **F5 / закрытия вкладки** (при включённом persist):
1. `Provider.import_storage` восстанавливает MemoryStorage (группы, epoch, ratchet).
2. `Identity.import` / export_keypair — та же identity.
3. `Group.load(provider, group_id)` → `liveReady=true` для известных групп.
4. История по-прежнему читается через **history-key** (не зависит от live epoch).

Если persist API нет, нет account-key wrap, или `Group.load` упал → fallback как раньше:
history-first, live MLS поднимается заново (Welcome / re-found).

## WASM persist (реализация)

- **API:** `Provider.export_storage` / `import_storage`, `Identity.export_keypair` / `Identity.import`, `Group.load`.
- **Оборачивание:** app.js `_mlsPersistOpts()` — AES-GCM ключ из SHA-256(`genix-mls-persist-v1:` + account JWK `d`).
- **IDB:** база `genix_mls`, store `kv`, ключи `mls_{provider|identity|groups}_u{userId}_v1`.
- **Когда пишем:**
  - create/join group → `rememberGroup` (flush);
  - addMember / removeMember commit → flush;
  - `encryptMessage` / `processMessage` → `schedulePersist` (debounce 400 ms; commit — flush);
  - `pagehide` / `visibilitychange=hidden` / logout → `flushPersist`.
- **Без `opts.wrap`:** секреты на диск не пишем (warn + no-op).

## Группы и Remove

`propose_and_commit_remove` есть в WASM. Клиент держит leaf-map (userId→index):
founder=0, каждый локальный `addMember` — max+1; map в IDB.
`kickGroupMember`: Remove commit + relay, затем server DELETE.
Без leaf в map — ACL-only kick. Исключённый: `removed_from_chat` → `dropGroup`.

## Что обещаем

- Сообщения и медиа **E2EE**: сервер — только ciphertext + метаданные.
- История на новом устройстве — recovery-фраза (BIP39 → account keypair → envelopes).
- Offline-отправка — IndexedDB outbox + retry.
- Live MLS после F5 **на том же origin/аккаунте** — при успешном encrypted snapshot.
- Новый девайс / другой браузер без recovery → нет live snapshot (другой account-key / пустой IDB).

## Что не обещаем

- Cross-device sync live MLS state без recovery / QR login payload.
- Peer-assist history без серверных envelopes.
- Идеальный MLS Remove во всех UI-путях kick (нужен leaf_index с клиента).

## Следующие шаги

1. Протянуть `removeMember` + leaf_index в UI kick (оставшиеся шлют commit).
2. Тест: F5 mid-chat → live encrypt/decrypt без re-Welcome.
3. (Опц.) version bump IDB key при смене формата storage blob.
