agents.md

Это roadmap проекта и его описание. ВСЕГДА отмечайте что сделали при каждом патче и держите его актуальным.

# Aethra — ревизия статуса относительно ТЗ
**Дата:** 2026-12-08  
**Кодовая база:** `a0.3.x` (security harden + cookie auth; стабилизация E2.5
закрыта 2026-12-04, тесты/CI восстановлены)

> **P0 security 2026-10-03 (закрыто):** refresh только httpOnly cookie (body path удалён);
> session IP через `client_ip()`; HSTS только при `COOKIE_SECURE=true`.
> См. `CHANGES-TXTs/CHANGES-p0-security-2026-10-03.md`.
>
> **P1 2026-10-03:** WS rate-limit per-user (Redis, fail-closed `ws_*`);
> media peer-cache purge after download + background `purge_peer_local_cache`.
> См. `CHANGES-TXTs/CHANGES-p1-ws-media-2026-10-03.md`.
>
> **P1.3 QR PoP:** `/exchange` требует ECDSA-подпись ephemeral key
> (`client_proof`) + `exchange_token`. См. `CHANGES-TXTs/CHANGES-p1-qr-pop-2026-10-03.md`.
>
> **Audit remainder 2026-10-03:** avatar metadata strip; WS 64KiB frame cap;
> orphan/TTL local media purge. См. `CHANGES-TXTs/CHANGES-audit-remainder-2026-10-03.md`.
>
> **Code review 2026-12-04 / E2.5 (P0 закрыт 2026-12-04):** исправлен
> `/api/key_packages/consume`, восстановлены `tests/` (35) + CI, blocking
> disk/`webpush` I/O вынесен из event loop, media-blobs исключены из
> git/docker-контекста, зависимости pinned, dead code удалён. Остались
> P1/P2: frontend sinks, request IDs/metrics, type-check, secret rotation docs.
> Детали — `CODE_REVIEW.md`; changelog —
> `CHANGES-TXTs/CHANGES-stabilization-2026-12-04.md`.

> **Sprint E2 P0 продолжение 2026-12-08:** медиа-метаданные валидируются
> (`media-safety.js`: только bounded `data:image/*` thumb, numeric w/h),
> hydrate-лимит 3 попытки на frame, bounded 401 retry; server-side MLS
> Welcome/Remove/relay/history-key ACL покрыты тестами (2 устройства, F5,
> kick); reactions hydrate после смены чата и forward-медиа без «пустых»
> пузырей. `pytest`: 64 passed + 10 JS-тестов. Changelog —
> `CHANGES-TXTs/CHANGES-sprint-e2-p0-2026-12-08.md`.

> **Правило приоритета:** нативные клиенты (Android APK / Windows exe) — **в самом конце**,
> когда **сервер + web** доведены до рабочих production-систем (не MVP).
> Сейчас фокус: вывести из MVP **медиа E2EE + blur**, **группы**, **reactions / forward**.

---

## 1. Где мы сейчас относительно ТЗ

| Блок ТЗ | Статус | Комментарий |
|--------|--------|-------------|
| Username + password, без телефона | ✅ | Регистрация / логин, смена username с live-проверкой; HIBP + timing-safe login |
| QR-login между устройствами | ✅ | create → scan → confirm → exchange, WS + polling, recovery-keypair в ciphertext, тесты |
| 1:1 чаты, WS, typing, read | ✅ | Multi-worker fan-out через Redis pub/sub, presence TTL; membership ACL на join/typing/mls |
| E2EE (MLS + history-key) | ✅ | History-first + **WASM Identity/Group persist** (encrypted IDB snapshot, account-key wrap); live после F5 на том же origin |
| Медиа E2EE + blur preview | 🟢 prod-hardening | AES-GCM client, blur LQIP, compress, hydrate retry, objectURL revoke, ACL download test; offload path уже есть; decrypted-media cache, upload retry, E2E cache/F5; локальный two-node offload прогон ✅ (2026-12-08) | Реальный RPi/Tailscale прогон offload; ручная проверка на мобильном браузере |
| Recovery-фраза (BIP39) | ✅ | Account-level ECDH, `/api/recovery/{setup,backup,rotate}`; validated JWK/KDF |
| Сессии / logout | ✅ | `user_sessions`, revoke one / revoke-all, JWT jti blacklist (REQUIRE_REDIS fail-closed) |
| Профиль, аватар, username search | ✅ | Аватар 2 MiB + magic bytes; username available + PATCH |
| Группы | ✅ | Roles/invite/kick/leave + **ACL tests**; invite datetime-safe; **MLS Remove + серверный реестр leaf'ов** (kick/leave с любого устройства, E2E 21/21) |
| Каналы | ✅❌ no public chanels | Private channels, Channel Key crypto, invite, admin publish ACL |
| Web Push + PWA (web) | ✅ | VAPID, `push_subscriptions`, SW, manifest, deep-link `?chat=` — для **web-клиента** |
| Reply / edit / delete | ✅ | `reply_to_id`, `edited_at`, soft-delete all/me + crypto-shred ciphertext, WS events |
| Reactions / forward | ✅ | Toggle+WS+hydrate ACL tests; `me` пересчитывается per-viewer; picker-подсветка; forward в каналы и медиа re-upload; IntegrityError-safe; getToken refresh |
| Голосовые сообщения | ✅ | MediaRecorder → AES-GCM → media upload → MLS/history |
| Блокировка + last seen privacy | ✅ | `user_blocks`, `last_seen_visibility` + `message_privacy` everyone/contacts/nobody |
| Звонки WebRTC | ❌ | |
| Боты / Telegram-совместимый API | ❌ | |
| Premium / aliases | ❌ | |
| 2FA через Telegram-бот | ❌ | |
| Android клиент | ❌ **последним** | Нативный APK только после готового server+web |
| Windows клиент | ❌ **последним** | Нативный exe только после готового server+web |
| Outbox / offline statuses | ✅ | IndexedDB outbox + `client_msg_id` (HTTP send + MLS relay idempotent), статусы pending→read |
| Realtime chat list | ✅ | `joinAllChats`, preview + unread без клика по чату |
| Настройки (UI) | ✅ | Privacy / Devices / Chats / Advanced — с реальными API где есть бэкенд |
| Offload media storage (RPi) | ✅ prod-ready | Tailscale compose, `/api/ops/media-status`, disk+pending alerts, adaptive transfer |

**Итог:** secure **1:1** web E2EE (history + persisted MLS), push, offline, reply/edit/delete. **Groups / media / reactions** — MVP, выводим в prod (Sprint E2). Не полный Aethra из ТЗ (нет каналов, звонков, ботов, нативных клиентов, Premium), но ядро продукта закрыто.

Оценка покрытия фич по полному ТЗ: **~45–50%** (crypto offline harden + media offload).
**Production-readiness:** P0 stabilization gate закрыт — есть tests/CI, KeyPackage
consume исправлен, hot-path I/O вынесен из event loop, runtime-данные исключены
из build-контекста, зависимости pinned. «✅» в таблице означает «фича есть и
покрыта базовой регрессией», а не полный production-аудит: P1/P2 из
`CODE_REVIEW.md` закрыты в E2-4 (2026-12-08), кроме полного module-сплита
`app.js` и ручных прогонов на реальном железе/мобильном браузере.

---

## 2. Архитектура хранения

Не делаем «удалить пакет через 5–30 секунд».

Актуальная модель Aethra:

1. Клиент шифрует (MLS и/или history AES-GCM).
2. Сервер хранит только ciphertext + минимум метаданных (`chat_id`, `from`, timestamps, delivery status, `client_msg_id`, `reply_to_id`, `edited_at`).
3. Сервер **не** видит plaintext сообщений и медиа.
4. История на новом устройстве: recovery-фраза → account keypair → history envelopes.
5. **Postgres** — users, chats, participants (+ role), messages (ciphertext), media **metadata**, MLS key packages / groups / welcomes, history_key_envelopes, account_recovery_backup, user_sessions, push_subscriptions, user_blocks, chat_invites.
6. **Redis** — presence (`aethra:online:{uid}` TTL 90s), pub/sub `aethra:ws` (multi-worker fan-out), rate limit, token revocation. **Не** хранилище истории.
7. **Медиа-blobs** — см. §2.1 (offload на storage-worker).

Совместимо с текущим кодом и целью «анонимность + E2EE», без фантазии про полный zero-storage.

### 2.1. Offload media storage (non-storage app)

Цель: **не грузить VPS диском** под медиа. Сообщения (ciphertext) остаются на VPS/Postgres; бинарные медиа уезжают на выделенный storage-узел.

| Узел | Роль | `WORKER_TYPE` | Онлайн |
|------|------|---------------|--------|
| VPS | App: API, WS, Postgres, Redis, message ciphertext | `app` | 24/7 |
| Raspberry Pi 4B + SSD 128 ГБ (USB) | Storage: медиа-blobs | `storage` | ~99.99% (домашний always-on) |
| Домашний ПК | Помощь VPS compute (не storage) | `auto` | Днём; ночью выключается |

**Сеть:** Tailscale (mesh VPN). Узлы видят друг друга по Tailscale IP/hostname без открытия портов наружу на RPi.

**Логика размещения медиа:**

1. Клиент загружает ciphertext медиа на **app** (VPS) — как сейчас (`POST /api/media/upload`).
2. App пытается сразу прокинуть blob на **storage** (RPi), если storage online (healthcheck по Tailscale).
3. Если storage offline → blob остаётся на VPS (staging), метаданные в Postgres помечают `storage_location=vps_pending`.
4. Когда storage снова online → background transfer VPS → RPi, затем удаление staging на VPS, `storage_location=rpi`.
5. Отдача клиенту: app проксирует или отдаёт signed URL/redirect на storage (через Tailscale-only backend path; наружу клиент ходит только на VPS).

**`WORKER_TYPE` в `.env` (единственное различие деплоев):**

```env
# app | storage | auto
WORKER_TYPE=app

# Для app / auto — куда слать медиа:
STORAGE_PEER_URL=http://rpi-aethra:9100   # Tailscale hostname
STORAGE_PEER_TOKEN=...                   # shared secret между узлами

# Для storage:
STORAGE_DATA_DIR=/mnt/ssd/aethra-media
STORAGE_LISTEN=0.0.0.0:9100
```

| Значение | Поведение процесса |
|----------|-------------------|
| `app` | Полный API + WS + БД. Медиа: prefer peer storage, fallback local staging. |
| `storage` | Только media put/get/delete + health. **Без** публичного API мессенджера, без Postgres app-схемы. |
| `auto` | Как `app`, но без роли storage; может брать на себя часть фоновых задач (миграции уже на app, rate-limit shared через Redis). Ночью ПК off — VPS работает один. |

**Проект остаётся универсальным:** один и тот же образ/репозиторий; различие только в `.env` (+ volume для `STORAGE_DATA_DIR` на RPi). Без RPi (`STORAGE_PEER_URL` пустой) — поведение как сейчас: медиа на VPS.

**Риски (принимаем как факт):**

| Риск | Митигация / последствия |
|------|-------------------------|
| RPi offline дольше обычного | Медиа копятся на VPS disk → нужен monitoring free space + alert |
| SSD/USB отказ на RPi | Бэкап blobs (rsync/restic на второй диск или object storage); метаданные в Postgres переживают |
| Tailscale down | App не достучится до storage → тот же fallback, что offline RPi |
| ПК `auto` выключается ночью | Ожидаемо; не использовать как единственный worker для критичных задач |
| Shared `STORAGE_PEER_TOKEN` утечка | Токен только внутри Tailscale ACL; rotate при компрометации |
| Двойная запись / partial transfer | Идемпотентный put по `media_id`, checksum, статус в Postgres |

**Не делаем:** клиентский direct-to-RPi (RPi не торчит в интернет); P2P раздачу медиа между пользователями.

### Миграции (alembic)

| Rev | Содержание |
|-----|------------|
| 0001 | baseline schema |
| 0002 | user_sessions |
| 0003 | media_files |
| 0004 | message_actions (reply_to_id, edited_at) |
| 0005 | push_subscriptions |
| 0006 | user_blocks + last_seen_* |
| 0007 | client_msg_id unique per sender |
| 0008 | refresh_jti |
| 0009 | group roles + chat_invites |
| *будущая* | `media_files.storage_location` / checksum / pending transfer |

Startup: `alembic upgrade head`.

---

## 3. Что уже сделано по спринтам (факт)

### Sprint A — crypto + offline (закрыто по плану MVP + persist)
- History-first send без живой MLS-группы в вкладке
- IndexedDB outbox v2 + `client_msg_id` + статусы UI (◷ ✓ ✓✓ !)
- Баннер «Нет сети», flush на `online` / WS reconnect / login
- Outbox привязан к `user_id` (purge чужих после login)
- Идемпотентность `client_msg_id` на сервере (миграция 0007) + HTTP POST /messages
- Empty state «Выберите чат»
- **WASM Identity/Group persist** (export/import_storage, encrypted IDB, account-key wrap)

**Остаётся открытым в crypto:**
- Peer-assist истории (не делали)
- Leaf-map может отсутствовать после F5 без restore → Remove fallback ACL-only

### Sprint B — продукт 1:1
- Web Push + PWA (`sw.js`, manifest, VAPID, data-only body «Новое сообщение») — **для web**
- Reply / edit / delete (for all / for me)
- Голосовые (до 2 мин, webm/opus)
- Блокировка + last seen privacy
- Сессии устройств (список + revoke + revoke-all)
- Удаление аккаунта (`DELETE /users/me` + пароль)
- Username change + availability
- Settings screen (Privacy / Devices / Chats / Advanced)
- Security batch: WS membership checks, avatar magic bytes, media stream upload, REQUIRE_REDIS, docs off by default

### Sprint C — группы
- MVP: create group, members list, add, rename, leave, kick
- Groups 2.0: role admin|member, invite-link (token/expires/max_uses/revoke), лимит 50
- ACL на relay/WS по `chat_participants` (после kick — источник истины)
- MLS Remove: `propose_and_commit_remove` + leaf-map; kick/leave шлют commit + relay; kicked → `dropGroup`

### Инфраструктура
- Docker prod-compose без bind-mount / без --reload; workers=2
- Redis pub/sub multi-worker WS + presence
- QR-login: exchange_token отделён от session_id, rate limits, тесты

### Security + crypto audit (2026-08-24)
- Полный проход: auth, JWT/jti, rate-limit fail-closed, WS membership, media ACL, history_keys overwrite, storage path-traversal, recovery JWK/KDF validation, magic bytes avatar, body size limits, CSP, crypto-shred on delete.
- **Закрыто (часть 1):** rate-limit на `history_keys` / `key_packages` upload; `client_msg_id` на `POST /messages/`; статус WASM persist.
- **Закрыто (часть 2 — remaining holes):** static Tailwind + external CSS → **CSP без Tailwind CDN и без style-src unsafe-inline**; leave self-Remove commit; подтверждены outbox backoff + kick Remove (уже в коде).
- Критических P0 регрессий/дыр не найдено.
- **2026-10-03 audit follow-up:** refresh body path закрыт; session IP = `client_ip()`; HSTS gated by `COOKIE_SECURE`.

---

## 4. Чего не хватает до «полного мессенджера» (по приоритету)

### P0 — закрыть дыры ядра
1. ~~**Стабильный crypto offline после F5**~~ ✅  
2. ~~**MLS Remove для групп**~~ ✅ (kick + leave self-Remove + relay; ACL fallback)  
3. ~~**Авто-retry outbox**~~ ✅ (timer + exponential backoff 3s→2min)  
4. ~~**Offload media storage**~~ ✅ prod path (Tailscale compose + `/api/ops/media-status` + disk/pending alerts)
5. ~~**Refresh cookie-only + session client_ip + HSTS gated**~~ ✅ (2026-10-03)

### P0.5 — вывести из MVP в рабочие системы (текущий фокус)
До нативных клиентов закрыть production-качество четырёх блоков (A/B/C + D
stabilization):

**A. Медиа E2EE + blur preview**
- Стабильный encrypt/upload/download/decrypt path (ошибки, retry, лимиты)
- Blur/placeholder preview до расшифровки (без утечки plaintext в DOM/кэш)
- Прогресс загрузки + сжатие изображений на клиенте
- Offload peer: надёжный transfer + ops-мониторинг (код есть — довести UX/edge cases)

**B. Группы**
- Admin UX (roles, invite, kick, rename) без «сломанных» состояний
- MLS multi-member: Welcome/Remove/Commit consistency после F5 и на 2+ устройствах
- Membership ACL тесты (частично есть) + регрессии invite/leave
- Лимит 50 и понятные ошибки на UI

**C. Reactions / forward**
- Reactions: hydrate при открытии чата, WS sync, идемпотентность toggle
- Forward: re-encrypt всегда; в 1:1 и группы; без «пустых» пузырей
- UI: long-press / picker стабильность; тесты API где возможно

**D. Stabilization (P0 по итогам code review 2026-12-04) — ✅ закрыто 2026-12-04**
- ✅ **KeyPackage consume:** `owner_user_id` keyword-only, вызов исправлен,
  regression tests (upload → fetch → consume → second 404, wrong owner).
- ✅ **`tests/` + CI:** 35 тестов на in-memory SQLite; auth/refresh rotation,
  ACL, messages idempotency, media ACL/offload, key_packages, QR PoP,
  storage-node, security headers. CI: ruff + compileall + pytest + pip check.
- ✅ **Blocking I/O:** media upload/checksum/peer transfer, avatar write/metadata
  strip, `webpush()`, storage GET/DELETE и media maintenance — в worker threads.
- ✅ **Гигиена:** `.gitignore`/`.dockerignore` для runtime media/avatars,
  pinned-зависимости, удалены dead WS `ping`/`create_legacy_chat`/дубли
  KeyPackage API/inert MLS bridge subprocess.
- ✅ **Migrations:** `MIGRATIONS_REQUIRED=true` (compose default) останавливает
  startup при неудачном Alembic upgrade; `print()` заменён на `logging`.
- Подробности: `CODE_REVIEW.md`; changelog —
  `CHANGES-TXTs/CHANGES-stabilization-2026-12-04.md`.

### P1 — остальной web UX (✅ закрыто 2026-12-08)
5. ✅ Поиск по списку чатов (поиск в открытом чате уже был).
6. ✅ «Кто может писать первым» (`message_privacy`, поверх блоков).
7. ✅ Исчезающие / pins — TTL-бейдж, pin-chip превью/открепление, expired pins.
8. ✅ Обои чата (пресеты + цвет, локально), notification preferences.
9. ✅ Чат по @username в модалке «Новый чат» + регистронезависимый lookup.

### P2 — нативные клиенты (**только после server + web prod**)
10. **Android APK** — Kotlin/Flutter, FCM; тот же HTTP/WS API
11. **Windows exe** — Tauri/Flutter desktop
12. Shared design-token / UI kit

> Web/PWA — основной клиент до готовности нативных. APK/exe **не начинаем**, пока A/B/C не вышли из MVP.

Web + PWA остаётся как **третий** клиент (браузер), но не замена нативным APK/exe.

### P3 — аккаунты и доверие
13. 2FA и сброс пароля через Telegram-бот Aethra
17. Статус / bio / кастомные бейджи
18. Автоудаление аккаунта после 365 дней неактивности
19. Жалобы → бан на уровне сервера (без чтения plaintext)

### P4 — каналы, звонки, боты, premium
14. Каналы (broadcast, подписчики)
21. WebRTC звонки 1:1 → группы
22. Bot API (структурно как Telegram)
23. Premium: aliases, лимиты файлов, «параноик», приоритет sync
24. Post-quantum (Kyber) в premium — после стабилизации классического E2EE

**Явно вне скоупа:** Tor, relay-only zero-storage, клиентский direct-to-RPi.

---

## 5. Что из текущего кода оставляем специально

| Хранится | Зачем (не zero-storage) |
|----------|-------------------------|
| messages ciphertext + history_payload | История после F5 / нового устройства (**на VPS**) |
| media_files metadata (+ blob на storage peer) | Медиа без повторной P2P-раздачи; blob предпочтительно на RPi |
| history_key_envelopes | Offline-расшифровка истории |
| account_recovery_backup | Новый девайс без повторного ввода peer-ключей |
| mls_welcome / key packages | Рукопожатие MLS |
| users, chats, sessions, blocks | Аккаунт, ACL, privacy |
| push_subscriptions | Доставка при закрытой вкладке (web) |
| chat_invites | Groups 2.0 invite links |
| client_msg_id | Идемпотентность offline-отправки |

Удалять это «ради чистоты старой редакции ТЗ §5» не нужно.

---

## 6. Реалистичный roadmap дальше

### Актуальный план на 2026-12-08

**Сейчас: Sprint E2 P0 continuation (A/B/C), после закрытого E2.5.**

| Блок | Статус | Сделано | Осталось до production |
|------|--------|---------|------------------------|
| **A. Медиа E2EE + blur** | 🟢 prod path | thumb/w/h из payload валидируются (`media-safety.js`), hydrate retry ≤3 на frame, bounded 401 retry, лимит ciphertext, objectURL revoke, Node-тесты, decrypted-media LRU-кэш между рендерами, upload retry (transient), E2E cache-hit + rehydrate после F5 | Реальный RPi/Tailscale offload-прогон; ручная проверка на мобильном браузере |
| **B. Группы / MLS** | 🟢 prod path | Welcome per-target + 2 сессии/F5, newest-first, kick-lockout, relay Commit/application ACL, history-key policy — тесты в `tests/test_mls_groups.py`. Leaf-реестр на сервере (`mls_group_members.leaf_index`), наименьший свободный leaf (OpenMLS переиспользует), Remove только при полной карте, kick/leave со 2-го устройства в браузере | Ручной мобильный прогон; конкурентные Add двух admin'ов (эпохи MLS) — вне текущего скоупа |
| **C. Reactions / forward** | 🟢 prod path | hydrate при открытии чата + stale prune, long-press cancel/click-suppress, forward-медиа пере-загружается, каналы поддержаны, `me` per-viewer, picker-подсветка, add/remove WS-sync в E2E, API-регрессии | Ручной мобильный прогон (touch long-press на реальном устройстве) |
| **D. Stabilization** | ✅ закрыто 2026-12-04 | P0 code review: KP consume, tests/CI, async I/O, repo hygiene, migrations | P1/P2 tech debt (observability, type-check, split app.js, secret rotation docs) — ✅ закрыто в E2-4 (2026-12-08) |

**P1 web UX — ✅ сделано 2026-12-08:**
1. ✅ Поиск по списку чатов (по имени и типу чата).
2. ✅ «Кто может писать первым»: `users.message_privacy` = everyone | contacts | nobody,
   API + UI; блокировки сильнее настройки, существующие 1:1 чаты не блокируются.
3. ✅ Исчезающие / pins UX: ⏱-бейдж TTL, pin-chip с превью и откреплением,
   истёкшие pins не отдаются.
4. ✅ Обои чата: пресеты + свой цвет, сохраняются в localStorage; notification
   preferences сохраняются (push on/off и «печатает» применяются; текстовое
   превью при E2EE невозможно — сервер не видит plaintext).
5. ✅ Чат по @username в «Новый чат» (уже было) + регистронезависимый lookup.
6. ✅ ⏱ TTL-бейдж на optimistic-сообщении: ответы MLS relay (включая duplicate-replay)
   и channel `POST /api/messages/` возвращают `expires_at`, клиент обновляет пузырь
   через `_applySentMetaToUi`; `_htmlToElement` сохраняет multi-root HTML
   (forward-label + media + caption); `applyChatWallpaper()` вызывается после DOM.
   Регрессия: `tests/test_message_expiry_api.py` (2).

**Production gate перед нативными клиентами:**
- ✅ Браузерный E2E smoke (2026-12-08): F5, 2 устройства (recovery), группа 3+,
  медиа, реакции, pins/TTL, forward media; harness `tests/e2e/smoke.js`,
  16/16 шагов. Changelog — `CHANGES-TXTs/CHANGES-e2e-smoke-2026-12-08.md`.
- Offload deploy verification (RPi + Tailscale + ops-мониторинг).
- P1 observability (алерты по метрикам) и frontend type-check; split `app.js`.
  ✅ 2026-12-08 (E2-4): алерты в `/api/ops/metrics`, `tsc --checkJs` в CI,
  media-подсистема вынесена в `media-client.js`, secret-rotation docs.
- Secret rotation docs, финальный security pass.

**Потом:**
- **Спринт F:** Android APK → Windows exe → shared design-token/UI kit.
- **Спринт G:** публичные каналы, WebRTC-звонки, Bot API, Premium, post-quantum.

**Не начинаем / вне скоупа:** нативные клиенты до production gate; Tor; relay-only zero-storage; direct-to-RPi с клиента.

### Спринт D — crypto harden + groups MLS parity
- WASM persist Identity/Group **или** явная product-модель history-as-store
- MLS Remove commit при kick/leave
- Outbox exponential backoff + optional server-side pending queue visibility
- Invite-by-@username в UI «Новый чат»

### Спринт D2 — offload media storage
- `WORKER_TYPE=app|storage|auto`
- Storage HTTP API (put/get/delete/health) на RPi
- Tailscale connectivity + `STORAGE_PEER_*`
- Staging на VPS → transfer job → delete local
- Миграция `storage_location` / checksum
- Monitoring disk на VPS и RPi

### Спринт E — message UX 2.0 (MVP landed)
- ✅ Reactions / forward / search / pins / disappearing
- ✅ API-регрессии reactions/forward в восстановленном `tests/`
- 🔄 **Текущая работа:** UI-полировка groups admin / MLS multi-device
  - ✅ Сделано: 3 статических `innerHTML` в модалке участников группы заменены на `textContent`/DOM (`_setGroupInfoListStatus`); `setGroupMemberRole` теперь читает `detail` через `_apiDetail` (был пустой alert при массиве ошибок). Дальше: полный `innerHTML` hardening завершён (см. ниже).

### Спринт E2 — out of MVP (активный)
1. Медиа E2EE + blur preview → production
2. Группы → production (MLS + admin UX + ACL)
3. Reactions / forward → production
4. ✅ Security baseline + tests/CI: httpOnly refresh cookie, access in-memory,
   CSP, CORS, lifespan, auth/ACL/media/KP/QR regressions

> **2026-12-08 (P0 continuation):** A) thumb/w/h из расшифрованного payload
> валидируются, hydrate retry ≤3 на frame, bounded 401 retry, размер ciphertext
> ограничен; B) серверные MLS Welcome/Remove/relay/history-key сценарии на 2
> устройствах и после F5 покрыты тестами; C) reactions hydrate после смены
> чата, long-press cancel/click-suppress, forward-медиа пере-загружается в
> целевой чат. Подробности — `CHANGES-TXTs/CHANGES-sprint-e2-p0-2026-12-08.md`.

> **2026-12-08 (E2-1 группы → production path):** серверный реестр leaf'ов
> (`mls_group_members.leaf_index`, `GET /api/mls/group/{id}/leaves`,
> `target_leaf_index` в Welcome), наименьший свободный leaf вместо `max+1`
> (OpenMLS переиспользует освободившиеся), Remove только при полной карте,
> kick/leave со второго устройства в браузере (E2E 21/21), лимит 50 в UI.
> Changelog — `CHANGES-TXTs/CHANGES-e2-1-groups-2026-12-08.md`.

> **2026-12-08 (E2-2 reactions/forward):** `me` реакций пересчитывается на
> клиенте из `user_ids` (WS-сводка считалась для reacted user'а), picker
> подсвечивает уже поставленные реакции + крупнее tap-target, forward в
> каналы (у каналов нет `mls_group_id`), stale-render guard при быстром
> переключении чатов. E2E 26/26. Changelog —
> `CHANGES-TXTs/CHANGES-e2-2-reactions-forward-2026-12-08.md`.

> **2026-12-08 (E2-3 media E2EE):** расшифрованные вложения кэшируются между
> полными рендерами (bounded LRU; blob URL по-прежнему revoke'ятся), загрузка
> ciphertext ретраится только на transient-статусы (сеть/408/425/429/5xx,
> 401 → refresh), offload-transfer коммитит частичный батч (сбой одного put
> больше не терял уже перенесённые файлы). E2E 28/28: cache-hit и rehydrate
> после F5. Changelog — `CHANGES-TXTs/CHANGES-e2-3-media-2026-12-08.md`.

> **2026-12-08 (E2-4 P1 stabilization):** threshold-алерты в
> `/api/ops/metrics` (`alerts`/`alert_status`, env-пороги, cooldown),
> `tsc --checkJs` в CI для `media-safety.js` + `mls-client.js`, медиа-подсистема
> вынесена в `media-client.js`, `docs/SECRET_ROTATION.md` (M-8/M-7) и
> `docs/CHANGES_INDEX.md` (L-2). Changelog —
> `CHANGES-TXTs/CHANGES-e2-4-p1-2026-12-08.md`.

> **2026-12-08 (E2-5 offload verification):** два реальных процесса (app +
> storage) на loopback: браузерный E2E 28/28 проходит через peer; upload при
> offline peer → `vps_pending` + `peer_down` alert, после возврата peer →
> transfer drain → `peer`, download проксируется с peer (payload совпал).
> Найден и исправлен race: параллельные GET одного media отдавали общий
> кэш-файл, а purge в background task удалял его до отправки второго ответа
> (`RuntimeError` → 500, медиа не гидрировалось); purge теперь принадлежит
> transfer loop, temp-файлы уникальны на запрос. Deploy-ниты: +x на
> `check_media_status.sh`, актуальные aethra-имена в `MEDIA_OFFLOAD.md`,
> loopback-bind в storage example compose. Changelog —
> `CHANGES-TXTs/CHANGES-e2-5-offload-2026-12-08.md`.

> **2026-12-11 (ESM migration web-клиента):** `app.js` / `media-client.js` /
> `media-safety.js` — настоящие ES-модули (один вход в `index.html`,
> `package.json` `type: module`, `media-safety` экспортирует валидаторы вместо
> `window.AethraMediaSafety`); data-act-хендлеры явно регистрируются на
> `window`. Аудит нашёл и закрыл: (1) непроброшенные `buildMessageBodyHtml` /
> `hasRenderableBody` (runtime `ReferenceError` при рендере сообщений),
> (2) цикл `app.js ↔ media-client.js` — теперь односторонняя зависимость через
> `configureMediaClient({...})` с геттерами состояния. Новый CI-гейт
> `npm run check:esm` (TS2304-фильтр + Node-загрузка графа модулей с DOM-стабами).
> Браузерный E2E прогнан (local server + Postgres + Redis, Chromium): **28/28**
> после фикса динамических `data-act` (кнопки, собранные в JS, не были
> зарегистрированы на `window`). Changelog —
> `CHANGES-TXTs/CHANGES-esm-migration-2026-12-11.md`.

### Спринт E2.5 — stabilization gate (P0, code review 2026-12-04) — ✅ закрыт
1. ✅ `/api/key_packages/consume` исправлен + regression tests.
2. ✅ `tests/` (35) + CI восстановлены; ложные «passed» удалены.
3. ✅ Blocking disk/`webpush` I/O вынесен в `asyncio.to_thread`/`anyio`.
4. ✅ `.gitignore`/`.dockerignore`, pinned deps, dead code cleanup.
5. ✅ Changelog: `CHANGES-TXTs/CHANGES-stabilization-2026-12-04.md`.

> E2.5 был допуском к E2/F; P0 закрыт. P1/P2 из `CODE_REVIEW.md` не блокируют
> продолжение E2, но остаются в tech debt.

### Спринт F — нативные клиенты (**после E2 и стабильного web**)
- Android **APK** / Windows **exe**
- Не начинать, пока server+web не готовы как рабочие системы

### Спринт G — рост
- Каналы, WebRTC, Bot API, Premium

---

## 7. Известные ограничения / tech debt

| Тема | Детали |
|------|--------|
| Access token TTL | Короткий access + refresh 14d; сверять `.env` при деплое |
| Tokens | Access **in-memory**; refresh **httpOnly cookie** (`aethra_refresh`); COOKIE_SECURE на HTTPS |
| Fonts | System stack only; Google Fonts CDN removed (CSP style-src 'self') |
| OpenAPI | Выкл. по умолчанию (`ENABLE_DOCS=false`) — так и оставлять в проде |
| REQUIRE_REDIS | В prod-compose `true` — rate-limit/auth fail-closed без Redis |
| Sample secrets | `.env` шаблон: сменить `SECRET_KEY`, `POSTGRES_PASSWORD`, сгенерировать VAPID |
| Тесты | ✅ 64 Python tests (`pytest -q`) + 10 frontend helper tests (`node --test tests/js/*.test.mjs`) + `npm run check:esm` + ruff/compileall/pip check в CI; in-memory SQLite, без Redis/HIBP/сети |
| Media offload | Prod path: compose.storage + OPS_TOKEN + check_media_status.sh; ACL/Tailscale — на стороне деплоя |
| Blocking I/O | ✅ hot paths/media maintenance/`webpush` вынесены из event loop; inert MLS bridge subprocess удалён |
| Repo hygiene | ✅ runtime media/avatars в `.gitignore`/`.dockerignore`, deps pinned; ⚠️ каталог всё ещё не git-репозиторий |
| P1/P2 review | Frontend `innerHTML` hardening — ✅ закрыт: 57 sinks → 1 документированный `_htmlToElement()` (только для уже экранированного HTML из `buildMessageBodyHtml`/`groupSenderLabelHtml`); все user-content рендеры (сообщения, список чатов, участники групп/каналов, blocked-список, сессии, pins, reactions, forward, поиск) на DOM/`textContent`. Observability M-6 — ✅ ядро: JSON-логи + `X-Request-ID` middleware + in-process метрики (`/api/ops/metrics`, OPS_TOKEN) + threshold-алерты (`alerts`/`alert_status`, env-пороги, cooldown). Type-check L-6 — ✅ `tsc --checkJs` для `media-safety.js` + `mls-client.js` + `app.js` + `media-client.js` в CI (`npm run typecheck`) + `npm run check:esm` (TS2304-фильтр + Node-загрузка графа модулей); зелёно. Secret rotation M-8 / CSRF M-7 — ✅ `docs/SECRET_ROTATION.md`. Split app.js — ✅ ESM: `app.js` + `media-client.js` + `media-safety.js` модули, цикл `app.js ↔ media-client` убран (`configureMediaClient`) |
| Tailwind rebuild | После смены классов UI: `npx tailwindcss -c … -o app/static/aethra-tailwind.css --minify` |

---

## 8. Вывод

Полный продукт **~50%** по фичам: сильное ядро 1:1 web E2EE, auth/sessions,
QR, offline, reply/edit/delete, push, multi-worker.  
**Groups / media / reactions** — функциональны и покрыты базовыми API-регрессиями,
но UI/MLS multi-device и frontend hardening ещё доводятся в E2.
**Production-readiness:** P0-блокеры code review закрыты (tests/CI, KeyPackage
consume, async I/O, repo hygiene). Открыты P1/P2: observability, frontend sinks,
type-check, secret rotation docs — см. `CODE_REVIEW.md`.

### Порядок работ (обязательный)
1. ✅ **E2.5 — stabilization gate:** KP consume → tests + CI → async I/O → repo hygiene  
2. 🔄 **E2 — out of MVP:** медиа E2EE + blur → группы → reactions/forward  
3. Стабилизация web (UX, offload deploy, observability)  
4. **Только потом** Sprint F: нативные Android/Windows клиенты  
5. Каналы / звонки / боты / Premium — после клиентов или параллельно только если E2 закрыт  

**Клиенты (APK/exe) — последние**, при готовом сервере + web.

**Tor не делаем.** Security baseline: httpOnly refresh, memory access, CSP,
CORS, lifespan. Регрессии: `pytest -q` (64 passed) + `node --test tests/js/*.test.mjs` (10 passed) + `ruff check app tests`.

Sprint E2 (media/groups/reactions) — **hardening landed + базовые тесты**.
Дальше: UI polish groups admin / MLS multi-device → P1 observability/frontend.

---

## 9. Code review 2026-12-04 — сводка

Полный отчёт: **`CODE_REVIEW.md`**. Главное:

| Уровень | Находка | Статус 2026-12-04 |
|---|---|---|
| High | `/api/key_packages/consume` падал (`TypeError` + `NameError`) | ✅ fixed + regression tests |
| High | Нет `tests/`, ложные «8/38 passed» | ✅ 35 tests + CI, README/AGENTS обновлены |
| High | Sync disk/`webpush` I/O в async-хендлерах | ✅ offloaded to threads/anyio |
| High | `app/data/media/*.bin` в build-контексте | ✅ ignored, blobs удалены |
| Medium | Dead WS `ping` / `create_legacy_chat` / дубли KeyPackage API | ✅ removed |
| Medium | Deps unpinned; swallowed Alembic errors; `print()` logging | ✅ pinned, `MIGRATIONS_REQUIRED`, logging |
| Medium | 8k-line frontend sinks; observability; CSRF note; single SECRET_KEY | ⏳ P1/P2 |
| Low | Stale README/docs; `get_token_claims` name; no type-check | 🟡 README fixed; остальное P2 |

Сильные стороны, которые нельзя регрессировать: httpOnly refresh + rotation/reuse
kill, access in-memory, CSP без `unsafe-inline`, ACL на HTTP+WS, body limits,
path-traversal guards, EXIF strip, WASM SHA-256 pinning, fail-closed Redis,
ciphertext-only server.
