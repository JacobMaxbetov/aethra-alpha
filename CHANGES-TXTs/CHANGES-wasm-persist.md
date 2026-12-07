# WASM persist — Sprint D+ (продолжение)

## Уже было (a0.2.1-fixed snapshot)
- WASM: `Provider.export_storage` / `import_storage`, `Identity.export_keypair` / `import`, `Group.load`
- `mls-client.js`: feature-detect, IDB `genix_mls`, restore → Group.load → liveReady
- `app.js`: `_mlsPersistOpts()` AES-GCM wrap из account ECDH (`jwk.d`)

## Дыра
Epoch/ratchet сдвигались на каждом `encryptMessage` / `processMessage`, но
snapshot писался только на create/join/add → после F5 live-состояние **устаревало**.

## Сделано сейчас
1. **`schedulePersist({ flush })`** — debounce 400 ms; flush на commit/add/remove/drop
2. **`encryptMessage` / `processMessage`** вызывают schedule (commit → flush)
3. **`flushPersist()`** — pagehide, visibility hidden, logout
4. **`dropGroup`** убирает id из `_knownGroupIds` и flush
5. **`removeMember`** — real `propose_and_commit_remove` если API есть
6. IdentityExport `.free()` после export; groups list всегда пишется (в т.ч. пустой)
7. `docs/CRYPTO_MODEL.md` обновлён под persist

## Как проверить
1. Два пользователя, 1:1, несколько сообщений live MLS.
2. F5 у одного → в консоли `💾 MLS state restored` / `Restored live MLS group`.
3. Продолжить переписку **без** re-Welcome; live decrypt ок.
4. Offline → send → online → F5 → outbox + history по-прежнему ок.
5. Logout / закрытие вкладки — без ошибок в console на flush.

## Ограничения
- Snapshot привязан к origin + userId + account-key (recovery).
- Новый браузер без recovery: live snapshot недоступен.
- Kick UI ещё не передаёт leaf_index в `removeMember` (ACL + dropGroup у kicked).
