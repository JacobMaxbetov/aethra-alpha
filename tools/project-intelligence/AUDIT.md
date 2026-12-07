# AETHRA — ТЕХНИЧЕСКИЙ АУДИТ КОДОВОЙ БАЗЫ

**Проект:** Aethra (ветка `aethra-alpha`, версия `a0.3.x`)  
**Дата аудита:** 2026-12-05  
**Статус репозитория:** НЕ является git-репозиторием (`.git` отсутствует)  
**Автор аудита:** агент интеллектуальной индексации (OpenCode)

---

## 1. ФАКТИЧЕСКИЙ МАСШТАБ ПРОЕКТА

### 1.1 Общий размер
| Метрика | Значение |
|---------|----------|
| Всего файлов в репозитории (без кэшей и артефактов) | ~220 |
| Python-файлов (`.py`) | ~120 |
| JS/TS/HTML-файлов | ~12 |
| CSS-файлов | ~2 |
| WASM-бинарников | 1 (`openmls_wasm_bg.wasm`) |
| Файлов миграций Alembic | 15 (`0001`…`0015`) |
| Файлов тестов | 10 (`conftest.py`, `helpers.py`, 8 `test_*.py`) |
| Файлов changelog (`CHANGES-TXTs/`) | 30 |
| Файлов changelog (корень) | 3 |
| Документация (`docs/`) | 4 |
| Конфигурационные файлы | ~10 |

### 1.2 Приблизительное количество строк кода
| Категория | Строк (приблизительно) |
|-----------|------------------------|
| Python backend (`app/`, `alembic/`, скрипты корня) | ~25 000–30 000 |
| JavaScript frontend (`app/static/app.js`, `mls-client.js`, `aethra_openmls.js`, `sw.js`, vendor) | ~12 000–14 000 |
| HTML (`index.html`) | ~1 500 |
| CSS (`aethra-app.css`, `aethra-tailwind.css`) | ~4 000 (включая сгенерированный Tailwind) |
| Документация + changelogs | ~25 000 |
| **Итого код (без docs/changelogs)** | **~40 000–45 000 строк** |

Самый большой отдельный файл — `app/static/app.js` (~8 000 строк, 57 `innerHTML`-присваиваний). Самый большой Python-файл — `app/routers/chats.py` (~870 строк), за ним `app/routers/messages.py` (~766 строк), `app/routers/users.py` (~599 строк), `app/ws_manager.py` (~590 строк).

### 1.3 Языки программирования
1. **Python 3.12** — основной язык бэкенда (FastAPI, SQLAlchemy async).
2. **JavaScript (ES modules)** — веб-клиент, логика MLS через OpenMLS-WASM, PWA service worker.
3. **HTML** — однократная страница (`index.html`) + статические ресурсы.
4. **CSS** — Tailwind (предварительно собран) + кастомные стили.
5. **WASM** — скомпилированный OpenMLS (Rust → wasm-pack target web).
6. **YAML** — Docker Compose конфигурации.
7. **TOML/INI/CFG** — pyproject.toml, alembic.ini, pytest.ini, setup.cfg.
8. **Bash** — скрипт `scripts/check_media_status.sh`, генераторы ключей.

### 1.4 Frameworks, библиотеки и инструменты (Python)

**Runtime (`requirements.txt`, зафиксированы точными версиями):**
- `fastapi==0.165.1` — веб-фреймворк
- `uvicorn[standard]==0.55.0` — ASGI-сервер
- `sqlalchemy[asyncio]==2.1.9` — ORM (async)
- `asyncpg==0.32.0` — драйвер PostgreSQL
- `python-jose[cryptography]==3.5.0` — JWT (HS256)
- `cryptography==51.0.1` — примитивы шифрования (ECDSA P-256, PBKDF2 и др.)
- `bcrypt==5.1.0` — хеширование паролей
- `pydantic==2.14.4` + `pydantic-settings==2.16.4` — валидация, настройки
- `python-multipart==0.0.34` — загрузка файлов
- `alembic==1.20.1` — миграции БД
- `redis==8.2.0` — Redis клиент ( presence, pub/sub, rate limit, revocation )
- `websockets==17.4` — (поддержка, хотя FastAPI WebSocket используется напрямую)
- `anyio==4.16.0` — асинхронный I/O в пулах потоков
- `httpx==0.29.0` — HTTP-клиент к storage-пееру + HIBP проверка паролей
- `pywebpush==2.5.0` — Web Push уведомления (VAPID)

**Тестовые (`requirements-test.txt`):**
- `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `aiosqlite==0.22.1`, `ruff==0.14.10`

**CI (`.github/workflows/ci.yml`):** `pip check`, `ruff check app tests`, `python -m compileall`, `pytest`.

**Фронтенд:** OpenMLS-WASM (собран wasm-pack), WebCrypto API, IndexedDB, Service Worker, Tailwind CSS (предварительно собранный файл, нет Node-инструментов в репозитории), vendored библиотеки (`lucide.min.js`, `qrcode.js`, `jsqr.js`, `bip39.js`, `bip39-english.js`).

### 1.5 Системы сборки и управления зависимостями
- Python: `pip` + `requirements.txt` / `requirements-test.txt` (точные версии, pinning)
- Сборка образа: `Dockerfile` (`python:3.12-slim`, `COPY requirements.txt`, `pip install`, `COPY . .`)
- Оркестрация: `docker-compose.yml` (Postgres 16 + Redis 7 + app), `docker-compose.storage.yml` (storage-узел RPi), `docker-compose.dev.yml`
- Миграции: Alembic (`alembic upgrade head` при старте, `MIGRATIONS_REQUIRED=true`)
- Фронтенд: сборка Tailwind выполняется вручную (`npx tailwindcss -c … -o app/static/aethra-tailwind.css --minify`), нет `package.json` в корне (только в `app/static/package.json` для wasm-пакета)

### 1.6 Тесты и тестовая инфраструктура
- 8 тестовых файлов, 35 тестов (по AGENTS.MD / CODE_REVIEW.md)
- In-memory SQLite (`sqlite+aiosqlite://`), Redis выключен (in-memory фолбэк), HIBP замокан, сеть не используется
- `tests/conftest.py` — общая фикстура клиента, переопределение `get_db`, изоляция медиа-директории
- `tests/helpers.py` — регистрация, создание чата, отправка сообщения, генерация ECDSA P-256 ключей и подписей для QR PoP тестов
- Покрытие: auth/refresh ротация и обнаружение повторного использования, message/group/media ACL, идемпотентность `client_msg_id`, consume KeyPackage, QR proof-of-possession, storage-node API, security headers
- CI запускает `pytest` + `ruff check app tests` + `compileall` + `pip check` на каждый push/PR

### 1.7 Конфигурационные файлы
| Файл | Назначение |
|------|------------|
| `.env` |实际 runtime-конфигурация (SECRET_KEY, VAPID ключи, Postgres, COOKIE_SECURE=true и др.) |
| `.env.example` | шаблон `.env` |
| `.env.storage.example` | пример для storage-узла |
| `genix-sprint-d2/.env.storage.example` | дубликат шаблона storage |
| `pyproject.toml` | конфигурация ruff (target py312, правила E9, F, ignore F403) |
| `requirements.txt` | pinned runtime зависимости |
| `requirements-test.txt` | pinned test + lint зависимости |
| `alembic.ini` | настройки Alembic (URL подменяется из `settings.DATABASE_URL` в `env.py`) |
| `pytest.ini` | asyncio_mode=auto, testpaths=tests |
| `setup.cfg` | пустой |
| `docker-compose.yml` | основной стек (postgres, redis, app) |
| `docker-compose.dev.yml` | dev-вариант |
| `docker-compose.storage.yml` | storage-узел (RPi) |
| `Dockerfile` | образ приложения |
| `.dockerignore` | исключения из образа |
| `.gitignore` | исключения из VCS (но репозиторий не инициализирован как git) |

### 1.8 Документация
| Файл | Содержание |
|------|------------|
| `README.md` | Быстрый старт, архитектурный обзор, security baseline, ссылки на документацию |
| `AGENTS.MD` | Roadmap, матрица статуса ТЗ, архитектура хранения, sprint-история, tech debt, порядок работ |
| `CODE_REVIEW.md` | Полный код-ревью 2026-12-04, findings (H-1…H-4, M-1…M-8, L-1…L-6), план ремедиации, статус |
| `docs/CRYPTO_MODEL.md` | Угрозováя модель, E2EE дизайн, WASM persist, группы и Remove |
| `docs/genix-qr-login-implementation-notes.md` | Отклонения реализации QR-логина от дизайн-документа |
| `docs/MEDIA_OFFLOAD.md` | Sprint D2: offload медиа на storage-узел |
| `docs/GROUPS_REMOVE.md` | Product-решение по kick / MLS Remove |
| `CHANGES-TXTs/*.md` (30 шт.) | Исторические заметки об изменениях по спринтам и релизам |
| `CHANGES-sprint-d2.md`, `CHANGES-sprint-d-remainder.md`, `CHANGES-wasm-persist.md` | changelog в корне |
| `PATCH_MAIN.md` | 패ч для main.py |

### 1.9 Git-структура и история
**Репозиторий НЕ инициализирован как git.** Нет `.git` каталога, нет истории коммитов, нет веток. Это критический факт для индексации: нельзя восстановить историю изменений, автора строк, даты коммитов. Все `.gitignore`/`.dockerignore` правила присутствуют, но не имеют效力 без git.

### 1.10 Генерируемые, бинарные, сторонние и игнорируемые файлы
| Путь | Тип | Примечание |
|------|-----|------------|
| `app/static/openmls_wasm_bg.wasm` | бинарник (WASM) | криптографическое ядро E2EE, хеш-проверка в `mls-client.js` |
| `app/static/openmls_wasm.js` | JS glue | сгенерировано wasm-pack |
| `app/static/openmls_wasm.d.ts`, `.wasm.d.ts` | TypeScript объявления | сгенерировано wasm-pack |
| `app/static/vendor/*.js` | сторонние JS | lucide, qrcode, jsqr, bip39 (vendored, без CDN) |
| `app/data/media/.gitkeep` | заглушка | медиа-хранилище игнорируется (`.gitignore`: `app/data/media/*`) |
| `app/static/avatars/.gitkeep` | заглушка | аватары игнорируются |
| `__pycache__/`, `.pytest_cache/`, `.ruff_cache/` | кэши Python | игнорируются |
| `.env` | секрет | в `.gitignore` и `.dockerignore` |

---

## 2. СТРУКТУРА И ТЕХНОЛОГИЧЕСКИЙ СТЕК

### 2.1 Дерево каталогов (итоговое)

```
aethra-alpha/
├── app/
│   ├── main.py                    # Точка входа FastAPI: lifespan, middleware, статика, роутеры
│   ├── storage_main.py            # Точка входа для WORKER_TYPE=storage (только /storage/*)
│   ├── ws_manager.py              # WebSocket менеджер + Redis pub/sub fan-out
│   ├── core/
│   │   ├── config.py              # Pydantic Settings (SECRET_KEY, Redis, DB, CORS, куки)
│   │   ├── database.py            # SQLAlchemy async engine + get_db
│   │   ├── security.py            # JWT (access/refresh), хеширование паролей, revocation
│   │   ├── crypto_util.py         # bcrypt с SHA-256 прехешированием, P-256 JWK валидация, ECDSA verify, KDF валидация
│   │   ├── auth_cookies.py        # httpOnly refresh cookie helpers
│   │   ├── deps.py                # get_current_user (Bearer токен → User)
│   │   ├── client_ip.py           # определение клиентского IP (с TRUST_PROXY)
│   │   ├── rate_limit.py          # rate limiter + JWT revocation list (Redis, fail-closed)
│   │   ├── storage_settings.py    # WORKER_TYPE, STORAGE_PEER_*, MEDIA_LOCAL_DIR
│   │   ├── image_util.py          # stripping EXIF из аватарок (JPEG/PNG без Pillow)
│   │   ├── sessions.py            # issue_session_tokens, revoke_session_by_jti/id
│   │   └── password_check.py      # HIBP k-anonymity проверка паролей
│   ├── data/media/                # локальное медиа-хранилище (staging, игнорируется в VCS)
│   ├── models/                    # SQLAlchemy ORM модели
│   │   ├── user.py, chat.py, message.py, mls.py, mls_key_package.py
│   │   ├── media.py, session.py, recovery.py, block.py, push.py, reaction.py, chat_kick.py, qr_login.py
│   ├── routers/                   # FastAPI API роутеры
│   │   ├── auth.py                # /api/auth/{register,login,refresh,logout}
│   │   ├── qr_login.py            # /api/auth/qr/{create,scan,confirm,deny,exchange} + WS
│   │   ├── recovery.py            # /api/recovery/{setup,backup,rotate}
│   │   ├── users.py               # /api/users/{me,avatar,blocked,block,unblock,presence,by-username,by-id,sessions}
│   │   ├── chats.py               # /api/chats/{my,{id}/members,{id}/invites,…}
│   │   ├── channels.py            # /api/channels/{my,{id},{id}/key_envelopes,{id}/crypto_key,…}
│   │   ├── messages.py            # /api/messages/ (send, history, edit, delete, reactions, pins, mls/relay)
│   │   ├── mls.py                 # /api/mls/{relay,welcome,group} (deprecated)
│   │   ├── key_packages.py        # /api/key_packages/{upload,fetch,consume}
│   │   ├── history_keys.py        # /api/history_keys/ (envelopes)
│   │   ├── media.py               # /api/media/{upload,{id}}
│   │   ├── push.py                # /api/push/{vapid-public-key,subscribe,unsubscribe}
│   │   ├── ops.py                 # /api/ops/{media-status,media-transfer-once}
│   │   ├── websocket.py           # /api/ws
│   │   └── storage_worker.py      # /storage/{health,objects/{id}} (storage-узел)
│   ├── schemas/                   # Pydantic схемы запросов/ответов
│   │   ├── auth.py, chat.py, message.py, mls.py, qr_login.py, recovery.py, user.py
│   ├── services/                  # Бизнес-логика
│   │   ├── mls_service.py         # MLS группы, KeyPackage consume/fetch
│   │   ├── groups.py              # роли, лимиты, админы групп
│   │   ├── channels.py            # каналы, подписчики, ключевые конверты
│   │   ├── privacy.py             # блокировки, last_seen可见性
│   │   ├── push_service.py        # Web Push уведомления
│   │   ├── media_transfer.py      # фоновый перенос vps_pending → peer, purge
│   │   ├── media_monitor.py       # мониторинг диска/очереди/пира (ops)
│   │   ├── message_expiry.py      # crypto-shred disappearing сообщений
│   │   └── storage_peer.py        # HTTP клиент к storage-узлу (put/get/delete/health)
│   └── static/                    # статический веб-клиент
│       ├── index.html, app.js, mls-client.js, aethra_openmls.js
│       ├── aethra-app.css, aethra-tailwind.css, sw.js, manifest.webmanifest, favicon.ico
│       ├── openmls_wasm_bg.wasm, openmls_wasm.js, *.d.ts
│       ├── avatars/, vendor/
├── alembic/
│   ├── env.py                     # Alembic окружение (использует app.core.config.settings)
│   ├── script.py.mako
│   └── versions/                  # 15 миграций (0001_initial … 0015_chat_kicks)
├── tests/
│   ├── conftest.py, helpers.py
│   ├── test_auth.py, test_qr_login.py, test_groups_acl.py
│   ├── test_media_acl.py, test_messages_acl.py, test_key_packages.py
│   ├── test_storage_worker.py, test_smoke_security.py
├── docs/
│   ├── CRYPTO_MODEL.md, genix-qr-login-implementation-notes.md
│   ├── MEDIA_OFFLOAD.md, GROUPS_REMOVE.md
├── CHANGES-TXTs/                  # 30 changelog-фрагментов
├── CHANGES-sprint-d2.md, CHANGES-sprint-d-remainder.md, CHANGES-wasm-persist.md
├── scripts/check_media_status.sh
├── gen_key_256.py, gen_vapid_keys.py
├── Dockerfile, docker-compose*.yml
├── .env, .env.example, .env.storage.example
├── pyproject.toml, requirements.txt, requirements-test.txt
├── alembic.ini, pytest.ini, setup.cfg
├── README.md, AGENTS.MD, CODE_REVIEW.md, PATCH_MAIN.md
└── .gitignore, .dockerignore
```

### 2.2 Стек технологий (сводка)

**Бэкенд:**
- Язык: Python 3.12
- Фреймворк: FastAPI 0.165.1
- ASGI-сервер: Uvicorn
- ORM: SQLAlchemy 2.1.9 (asyncio)
- БД: PostgreSQL 16 (asyncpg)
- Кэш/очередь/присутствие: Redis 7
- Миграции: Alembic 1.20.1
- Аутентификация: JWT (HS256, python-jose), httpOnly rotating refresh cookie
- Хеширование паролей: bcrypt (с SHA-256 прехешированием)
- Web Push: pywebpush (VAPID)
- HTTP-клиент: httpx
- Асинхронность: anyio, asyncio

**Фронтенд:**
- Язык: JavaScript (ES modules)
- Стиль: Tailwind CSS (предварительно собран), кастомный CSS
- E2EE криптография: OpenMLS-WASM (WASM, из Rust), WebCrypto API
- Хранение на клиенте: IndexedDB (WASM persist, outbox)
- PWA: Service Worker (`sw.js`), Web App Manifest
- Иконки: Lucide (vendored)
- QR: qrcode.js, jsqr.js (vendored)
- BIP39: bip39.js (vendored)

**Инфраструктура/Деплой:**
- Docker Compose (Postgres + Redis + App)
- Storage-узел: отдельный контейнер `app.storage_main:app` (RPi, Tailscale)
- OPS-мониторинг: `/api/ops/media-status` + cron-скрипт
- Обратный прокси: ожидается за пределами контейнера (HTTPS termination)

---

## 3. АРХИТЕКТУРНАЯ КАРТА

### 3.1 Подсистемы и границы ответственности

#### A. Authentication & Sessions (Аутентификация и сессии)
**Файлы:** `app/routers/auth.py`, `app/core/security.py`, `app/core/sessions.py`, `app/core/auth_cookies.py`, `app/core/rate_limit.py`, `app/models/user.py`, `app/models/session.py`
- Регистрация/логин по username+password (без телефона)
- Хеширование паролей: bcrypt(SHA-256(password)), timing-safe проверка для несуществующих пользователей
- HIBP проверка паролей при регистрации (k-anonymity, fail-open)
- Access token (JWT, память клиента, 30 мин, HS256, `iss`/`aud`/`typ` claims)
- Refresh token (httpOnly cookie `aethra_refresh`, 14 дней, ротация при каждом использовании)
- Обнаружение повторного использования refresh → отзыв всей семьи сессий (`sid`)
- Таблица `user_sessions` — источник правды для UI "Устройства", отзыв одной/всех сессий
- Rate limiting на register/login/refresh (IP-бакетирование, Redis, fail-closed)
- Logout: отзыв access jti + refresh jti + очистка cookie

#### B. Chats & Groups (Чаты и группы)
**Файлы:** `app/routers/chats.py`, `app/services/groups.py`, `app/models/chat.py`, `app/models/mls.py`, `app/models/mls_key_package.py`, `app/models/chat_kick.py`
- Создание 1:1 приватных чатов и групп (до 50 участников)
- Роли admin/member, защита последнего админа
- Приглашения по токену (срок действия, max_uses, отзыв)
- Kick/leave с серверным ACL-источником истины (`chat_participants`)
- MLS-группа создаётся вместе с чатом (`mls_service.create_group`)
- MLS Remove: пока только server ACL (WASM `propose_and_commit_remove` существует на клиенте, но листовой индекс не всегда доступен)
- disappearing TTL (0/30/60/300/3600/86400/604800 секунд)

#### C. Messages (Сообщения)
**Файлы:** `app/routers/messages.py`, `app/models/message.py`, `app/models/reaction.py`
- Отправка зашифрованных сообщений (MLS шифрование на клиенте, сервер хранит ciphertext)
- История с пагинацией (`after_id`/`before_id`, limit 1-200)
- Редактирование (только автор, crypto-shred ciphertext заменяется на новый)
- Удаление для всех (soft-delete + crypto-shred: `encrypted_payload=""`)
- Реакции (toggle, 10 разрешённых эмодзи, агрегирование)
- Закрепление сообщений (max 5 на чат, каналы: только админ)
- Пересылка (метаданные `forwarded_from_*`, plaintext в ciphertext)
- Идемпотентность через `client_msg_id` (outbox offline)
- Статусы доставки/прочтения (delivered/read) через WS broadcast

#### D. Media Offload (Медиа и offload на storage-пеер)
**Файлы:** `app/routers/media.py`, `app/models/media.py`, `app/services/storage_peer.py`, `app/services/media_transfer.py`, `app/services/media_monitor.py`, `app/routers/ops.py`, `app/core/storage_settings.py`
- Загрузка AES-GCM-зашифрованных медиа (до 25 MiB), стрим запись на диск
- storage_location: `local` / `vps_pending` / `peer` / `missing`
- Если peer настроен и здоров → сразу PUT на peer, иначе `vps_pending` (staging на VPS)
- Фоновый цикл `transfer_loop` переносит pending → peer, удаляет staging
- Скачивание: локальный файл → отдать; иначе с peer → кэш → отдать (purge after если canonical на peer)
- Path-traversal защита (`_local_path`)
- OPS API: `/api/ops/media-status` (диск, очередь, алерты), `/api/ops/media-transfer-once`
- Avas: 2 MiB, magic-bytes валидация (JPEG/PNG/WebP), EXIF strip без Pillow

#### E. MLS & Key Packages (MLS протокол и ключевые пакеты)
**Файлы:** `app/routers/mls.py`, `app/routers/key_packages.py`, `app/services/mls_service.py`, `app/models/mls.py`, `app/models/mls_key_package.py`, `app/static/mls-client.js`, `app/static/aethra_openmls.js`, `app/static/openmls_wasm_bg.wasm`
- Client-side MLS через OpenMLS-WASM (в браузере)
- Сервер: слепой релей для KeyPackage, Welcome-сообщения, RatchetTree
- `/api/key_packages/` — upload/fetch/consume (one-time KeyPackages, SELECT FOR UPDATE защита от гонок)
- `/api/mls/relay` — ретрансляция MLS-сообщений в группе (проверка членства)
- `/api/mls/welcome` — хранение/получение Welcome-сообщений для новых участников
- `/api/mls/group` — закрыт (410), группы создаются через `/api/chats/`
- WASM persist: зашифрованный снимок в IndexedDB, SHA-256 хеш-проверка бинарника

#### F. History Keys (Конверты ключей истории)
**Файлы:** `app/routers/history_keys.py`, `app/models/mls.py` (`HistoryKeyEnvelope`)
- Зашифрованные конверты с AES-ключом истории для каждого участника группы
- Сервер хранит непрозрачный ciphertext, не видит ключ истории
- Политика записи: владелец конверта может заменить; создатель группы может создать чужой только если отсутствует

#### G. Recovery (Восстановление аккаунта)
**Файлы:** `app/routers/recovery.py`, `app/models/recovery.py`, `app/core/crypto_util.py` (KDF валидация)
- BIP39 recovery-фраза (12 слов) на клиенте
- Account-level ECDH keypair, обёрнутый под ключ из PBKDF2-SHA256 (600k итераций)
- Сервер хранит только зашифрованную копию приватного ключа
- Эндпоинты: setup (209 конликт если уже есть), backup (получить), rotate (требует пароль)

#### H. QR Login (Вход по QR-коду)
**Файлы:** `app/routers/qr_login.py`, `app/models/qr_login.py`, `app/core/crypto_util.py` (P-256 JWK, ECDSA verify)
- Device A: эфемерная ECDH P-256 пара, `/qr/create` → session_id (в QR) + exchange_token (только в HTTP ответе)
- Device B: сканирует QR, `/scan`, сверяет fingerprint, `/confirm` (сохраняет ciphertext, `confirmed_user_id`)
- Device A: `/exchange` требует exchange_token + ECDSA proof-of-possession (подпись `aethra-qr-exchange-v1|session_id|exchange_token`)
- issue_session_tokens → access + refresh cookie
- Статусы: pending → scanned → confirmed → consumed (одноразово) / denied / expired
- Отдельный in-memory WS-фанаут для QR-сессий (неавторизованный Device A)

#### I. Channels (Каналы)
**Файлы:** `app/routers/channels.py`, `app/services/channels.py`, `app/models/chat.py` (`ChannelKeyEnvelope`, `ChannelKey`)
- Приватные каналы (публичные не реализованы в UI)
- Админ публикует, подписчики читают
- Channel Key Envelopes (зашифрованный ключ канала на подписчика)
- Server-held channel key (AES-256, админ загружает, подписчики получают без онлайна админа)
- Ротация ключа канала с bump `key_version`, WS уведомление подписчикам

#### J. Push & Presence (Уведомления и присутствие)
**Файлы:** `app/routers/push.py`, `app/services/push_service.py`, `app/models/push.py`, `app/models/user.py` (last_seen), `app/ws_manager.py`
- Web Push (VAPID), data-only тело "Новое сообщение", chat_id в payload
- Presence: Redis `aethra:online:{uid}` TTL 90с + локальные WebSocket соединения
- `is_online_async` проверяет Redis для мульти-воркера
- Блокировки скрывают last_seen

#### K. WebSocket (Реальное время)
**Файлы:** `app/routers/websocket.py`, `app/ws_manager.py`
- Аутентификация по access токену (первое сообщение после connect)
- Server подписывает пользователя на все его чаты при подключении
- Redis pub/sub канал `aethra:ws` для мульти-воркерファン-авта
- Rate limit 80 событий/10с на пользователя (Redis)
- 64KiB лимит на текстовый фрейм
- События: message (mls_message), typing, read, reaction, pin, chat_members_updated, force_leave, mls_signal

#### L. Ops & Monitoring
**Файлы:** `app/routers/ops.py`, `app/services/media_monitor.py`, `app/services/media_transfer.py`
- `/api/ops/media-status` — диск, peer health, очередь, алерты (требует OPS_TOKEN, fail-closed 503)
- `/api/ops/media-transfer-once` — ручной перенос pending → peer
- Фоновый `transfer_loop` (каждые 60с по умолчанию)

#### M. Storage Worker (отдельный узел)
**Файлы:** `app/storage_main.py`, `app/routers/storage_worker.py`
- WORKER_TYPE=storage: только `/storage/*` API
- Аутентификация: Bearer STORAGE_PEER_TOKEN (shared secret, только внутри Tailscale)
- put/get/delete объектов с checksum валидацией, path-traversal защита, idempotent dedup

### 3.2 Точки входа
| Точка входа | Описание |
|-------------|----------|
| `app/main.py:app` | Основной FastAPI приложение (API + WS + статика) |
| `app/storage_main.py:app` | Storage-узел (WORKER_TYPE=storage) |
| `app/ws_manager.py:manager` | Глобальный менеджер WebSocket подключений |
| `app/lifespan` | Запуск: alembic upgrade, WS manager, media transfer loop, message expiry loop |
| `alembic/env.py` | Точка входа для миграций (использует app.core.config.settings) |

### 3.3 Потоки данных

1. **Регистрация/логин:** Клиент → `POST /api/auth/register|login` → валидация + rate limit → bcrypt verify → `issue_session_tokens` (создаёт `user_sessions` строку) → JWT access в теле + refresh в httpOnly cookie → клиент сохраняет access в память, подключается к WS.

2. **Отправка сообщения (1:1):** Клиент шифрует локально (MLS или history AES-GCM) → `POST /api/messages/` (Bearer) → ACL проверка (`_require_chat_member`, блокировки) → rate limit → идемпотентность `client_msg_id` → INSERT `Message` (ciphertext) → `manager.broadcast_mls_message` (local + Redis pub/sub) → Web Push уведомление (без plaintext) → ответ клиенту.

3. **Отправка сообщения (группа/MLS):** Клиент шифрует через OpenMLS-WASM → `POST /api/messages/mls/relay` → проверка членства в MLS-группе и чате → INSERT → broadcast участникам чата → синхронизация через `/api/mls/relay`.

4. **Загрузка медиа:** Клиент шифрует AES-GCM → `POST /api/media/upload` → запись на диск → при настроенном peer: PUT на storage, иначе `vps_pending` → INSERT `MediaFile` → ответ с `storage_location`.

5. **QR вход:** Device A генерирует эмергенерную ECDH пару → `/qr/create` (session_id в QR, exchange_token в ответе) → Device B сканирует → `/scan` → `/confirm` (ciphertext с recovery keypair) → Device A `/exchange` (exchange_token + ECDSA PoP подпись) → issue_session_tokens → Device A получает токены + recovery keypair из ciphertext.

6. **WASM persist (после F5):** `Provider.import_storage` восстанавливает группы/epoch из IndexedDB (зашифрованный снимок, ключ из account ECDH) → `Group.load` → liveReady → шифрование без re-Welcome.

### 3.4 Криптографические границы доверия

| Граница | Что сервер видит | Что НЕ видит |
|---------|-----------------|--------------|
| Сообщения | ciphertext (`encrypted_payload`), метаданные (chat_id, from, timestamps, client_msg_id) | plaintext, MLS ключи, history ключи |
| Медиа | ciphertext blob, метаданные (size, checksum, storage_location) | plaintext медиа |
| История | `history_key_envelopes` (ciphertext), метаданные | AES-ключ истории |
| Recovery | `wrapped_private_key` (ciphertext), public JWk | recovery-фразу, приватный ключ |
| QR | `payload_ciphertext`, `client_pubkey_jwk`, `exchange_token_hash` | plaintext payload, exchange_token (в открытом виде), приватные ключи |
| Каналы | `ChannelKey.key_b64` (server-held AES ключ!) — компромисс для офлайн-дистрибуции | plaintext сообщений канала (если клиент не использует серверный ключ) |

**Критический момент:** `ChannelKey` хранит AES-ключ канала на сервере в открытом виде (base64). Это документированный компромисс ("server can decrypt channel messages if it uses this key"), но это криптографическая граница доверия, которую агент индексации должен учитывать.

---

## 4. ОСНОВНЫЕ ПОДСИСТЕМЫ (сводная таблица)

| Подсистема | Файлы | Роль | Критичность |
|------------|-------|------|-------------|
| Auth & Sessions | `app/routers/auth.py`, `app/core/security.py`, `app/core/sessions.py`, `app/core/auth_cookies.py`, `app/core/rate_limit.py` | Вход, JWT, ротация refresh, блокировка повторного использования | Критично (P0) |
| MLS E2EE | `app/static/mls-client.js`, `app/static/openmls_wasm_bg.wasm`, `app/services/mls_service.py`, `app/routers/key_packages.py`, `app/routers/mls.py` | Клиентское шифрование, KeyPackages, Welcome | Критично (P0) |
| History Keys | `app/routers/history_keys.py`, `app/models/mls.py` | Офлайн-доступ к истории на новых устройствах | Критично (P0) |
| Recovery | `app/routers/recovery.py`, `app/models/recovery.py` | Восстановление аккаунта по фразе | Критично (P0) |
| QR Login | `app/routers/qr_login.py`, `app/models/qr_login.py`, `app/core/crypto_util.py` | Вход на новое устройство через QR + ECDSA PoP | Высоко |
| Chats & Groups | `app/routers/chats.py`, `app/services/groups.py`, `app/models/chat.py`, `app/models/mls.py` | Создание чатов, роли, приглашения, kick | Высоко |
| Messages | `app/routers/messages.py`, `app/models/message.py`, `app/models/reaction.py` | Отправка, история, редактирование, удаление, реакции, пины | Высоко |
| Media Offload | `app/routers/media.py`, `app/services/storage_peer.py`, `app/services/media_transfer.py`, `app/services/media_monitor.py` | Загрузка/скачивание медиа, offload на RPi | Высоко (Sprint D2) |
| Channels | `app/routers/channels.py`, `app/services/channels.py` | Приватные каналы, server-held ключ | Средне |
| WebSocket | `app/routers/websocket.py`, `app/ws_manager.py` | Реальное время,ファン-авт, присутствие | Высоко |
| Push & Presence | `app/routers/push.py`, `app/services/push_service.py` | Web Push уведомления, онлайн-статус | Средне |
| Ops & Monitoring | `app/routers/ops.py`, `app/services/media_monitor.py` | Мониторинг медиа-отгрузки, алерты | Средне |
| Storage Worker | `app/storage_main.py`, `app/routers/storage_worker.py` | Отдельный узел для медиа-блобов | Средне |
| Message Expiry | `app/services/message_expiry.py` | Crypto-shred disappearing сообщений | Средне |

---

## 5. МЕЖМОДУЛЬНЫЕ ЗАВИСИМОСТИ

### 5.1 Граф зависимостей Python (основные)

```
app/main.py
├── app/core/config (settings)
├── app/core/database (engine, get_db)
├── app/core/storage_settings
├── app/ws_manager (manager) → app/core/config, redis.asyncio
├── app/services/media_transfer → app/services/storage_peer, app/services/media_monitor
├── app/services/message_expiry → app/ws_manager
└── routers/* → app/core/deps (get_current_user) → app/core.security → app/core.rate_limit → redis

app/routers/auth.py → app/core/security, app/core/sessions, app/core/auth_cookies, app/core/client_ip, app/core/rate_limit, app/core/crypto_util, app/core/password_check, app/models/user, app/models/session
app/routers/chats.py → app/services.mls_service, app/services.groups, app.services.privacy, app.ws_manager, app.models.chat, app.models.mls, app.models.user, app.models.chat_kick
app/routers/messages.py → app.services.mls_service, app.services.push_service, app.services.privacy, app.ws_manager, app.models.message, app.models.reaction, app.models.chat
app/routers/media.py → app.services.storage_peer, app.core.storage_settings, app.models.media, app.models.chat
app/routers/qr_login.py → app.core.crypto_util, app.core.client_ip, app.core.rate_limit, app.core.sessions, app.core.auth_cookies, app.models.qr_login
app/routers/recovery.py → app.core.crypto_util, app.core.security, app.core.rate_limit, app.models.recovery
app/routers/users.py → app.core.security, app.core.rate_limit, app.ws_manager, app.services.privacy, app.models.*
app/services/mls_service.py → app.models.mls, app.models.mls_key_package
app/services/groups.py → app.models.chat, app.models.mls
app/services/channels.py → app.models.chat
app/services/push_service.py → app.core.config, app.models.push, pywebpush
app/services/storage_peer.py → app.core.storage_settings, httpx
app/services/media_transfer.py → app.services.storage_peer, app.models.media
app/services/media_monitor.py → app.services.storage_peer, app.models.media
app/services/message_expiry.py → app.models.message, app.ws_manager
app/core/security.py → app.core.rate_limit, app.core.crypto_util, python-jose
app/core/rate_limit.py → app.core.config, redis.asyncio
app/core/crypto_util.py → bcrypt, cryptography (прямые импорты внутри функций)
```

### 5.2 Критические связи (замечаются для индексатора)

1. **`app/core/config.py` → `app/core/crypto_util.py`** — импорт на уровне модуля (`is_weak_secret_key`), циклическая зависимость возможна при изменениях.
2. **`app/ws_manager.py`** — singleton `manager`, импортируется во многих роутерах (`chats`, `messages`, `users`, `channels`), состояние per-worker (не shared между процессами).
3. **`app/core/database.py`** — единственный источник `engine` и `Base`, все модели импортируют `Base` отсюда, Alembic `env.py` импортирует все модели для autogenerate.
4. **`app/core/security.py` → `app/core/rate_limit.py`** — `is_token_revoked`/`revoke_token` используют Redis, fail-closed при `REQUIRE_REDIS=true`.
5. **Фронтенд ↔ Бэкенд:** `app/static/app.js` вызывает HTTP эндпоинты по строкам (склеенные URL), `mls-client.js` импортирует из `/static/openmls_wasm.js`, хеш WASM жёстко задан в коде.

### 5.3 Связи frontend/backend (контракты API)

Все HTTP-маршруты находятся в `app/main.py` (регистрация роутеров с префиксами `/api` и `/api/auth`). Фронтенд (`app.js`) формирует URL вручную, нет общих типов/контрактов между Python и JS. Это проблема для индексации: изменения в роутерах не отслеживаются автоматически на стороне клиента.

---

## 6. СЛОЖНЫЕ УЧАСТКИ

### 6.1 Файлы с высокой сложностью

| Файл | Строк | Сложность | Причина |
|------|-------|-----------|---------|
| `app/static/app.js` | ~8 000 | Очень высокая | Единственный файл всего фронтенда, 57 `innerHTML`, événements делегирование, все модальные окна, логика MLS, crypto, media, UI |
| `app/routers/chats.py` | ~870 | Высокая | CRUD чатов, группы, роли, приглашения, kick/leave, MLS интеграция, WS уведомления |
| `app/routers/messages.py` | ~766 | Высокая | Отправка, история, редактирование, удаление, реакции, пины, MLS relay, ACL, rate limit |
| `app/routers/users.py` | ~599 | Высокая | Профиль, аватары (EXIF strip), сессии, блокировка, удаление аккаунта (многошаговая очистка) |
| `app/ws_manager.py` | ~590 | Высокая | Redis pub/sub,ファン-авт, присутствие, мульти-воркер, force_leave через Redis |
| `app/main.py` | ~411 | Средне-высокая | Lifespan, middleware (body limit, CSP, безопасность), статические роуты, alembic subprocess, background задачи |
| `app/routers/qr_login.py` | ~400 | Высокая | QR-сессии, состояния, ECDSA PoP, отдельный WS-фанаут, race conditions между состояниями |
| `app/services/media_transfer.py` | ~217 | Средне | Фоновый перенос, purge, orphan cleanup, race conditions с диском |
| `app/core/crypto_util.py` | ~192 | Средне | Криптографические примитивы, P-256 JWK, ECDSA verify, KDF валидация |

### 6.2 Модули с множественными зависимостями (трудно изучать изолированно)

| Модуль | Зависимости | Почему сложно |
|--------|-------------|---------------|
| `app/routers/chats.py` | mls_service, groups, privacy, ws_manager, chat_kick, mls | Требует понимания MLS, БД, ACL, WS |
| `app/routers/messages.py` | mls_service, push_service, privacy, ws_manager, reaction | Требует понимания шифрования, push, ACL, WS |
| `app/ws_manager.py` | redis, config | Per-worker состояние, Redis fan-out, сложно тестировать без Redis |
| `app/main.py` | все роутеры, alembic, ws_manager, storage_settings | Точка входа, требует понимания всей системы |
| `app/services/mls_service.py` | mls, mls_key_package | Одновременно DB-слой и бизнес-логика MLS |
| `app/static/app.js` | mls-client.js, openmls_wasm.js | Смешивает UI, crypto, сетевой слой, нет модульного разделения |

### 6.3 Компоненты, требующие знания нескольких языков

| Компонент | Языки | Связь |
|-----------|-------|-------|
| MLS E2EE | Python + JavaScript + WASM (Rust) | Сервер хранит/транслирует блобы, клиент шифрует через WASM, хеш WASM проверяется в JS |
| Media offload | Python + bash (cron) + Tailscale | Python API, bash скрипт мониторинга, сетевой tunnels |
| Web Push | Python + JavaScript (SW) | pywebpush на бэкенде, Service Worker на клиенте |
| QR Login | Python + JavaScript (WebCrypto) | ECDSA P-256 на обеих сторонах, сервер верифицирует подпись клиента |
| Миграции | Python + SQL | Alembic миграции, SQLAlchemy модели должны быть синхронизированы |

### 6.4 Участки с отсутствующей или устаревшей документацией

| Проблема | Файлы | Детали |
|----------|-------|--------|
| Нет единого архитектурного описания API | `app/routers/*.py` | Документация разрознена (AGENTS.MD, CODE_REVIEW.md, changelogs), нет OpenAPI (docs отключены), нет списка эндпоинтов с примерами |
| QR-дизайн документ отсутствует | `docs/genix-qr-login-implementation-notes.md` | Ссылается на несуществующий `genix-qr-login-design.md` |
| Recovery дизайн документ отсутствует | `docs/`, `app/routers/recovery.py` | Ссылается на несуществующий `aethra-recovery-design.md` |
| WASM persist план отсутствует | `docs/CRYPTO_MODEL.md` | Ссылается на несуществующий `docs/WASM_PERSIST_PLAN.md` |
| Disappearing/pins — сервер есть, UX не доведён | `AGENTS.MD` §4 | Серверная часть реализована, клиентская UX частично |
| Фронтенд рендеринг (innerHTML) | CODE_REVIEW.md M-5 | 57 innerHTML sinks, потенциальные XSS, не задокументировано как угроза |
| Секрет ротация | CODE_REVIEW.md M-8 | Один SECRET_KEY, нет kid/мульти-ключ, процедура ротации не задокументирована |
| CSRF для refresh куки | CODE_REVIEW.md M-7 | Implicit SameSite=Lax, нет явного CSRF токена, не задокументировано |

---

## 7. ПРОБЛЕМЫ ТЕКУЩЕЙ ДОКУМЕНТАЦИИ

1. **Разрозненность:** Документация размазана по `README.md`, `AGENTS.MD`, `CODE_REVIEW.md`, `docs/*.md`, `CHANGES-TXTs/*.md` (30 файлов), `CHANGES-*.md` (3 файла). Нет единого индекса или оглавления.
2. **Отсутствующие ссылки:** Документы ссылаются на несуществующие файлы (`genix-qr-login-design.md`, `aethra-recovery-design.md`, `docs/WASM_PERSIST_PLAN.md`, `aethra-design-description.md`, `aethra-design-prototype.html`).
3. **Не актуализировано:** В CODE_REVIEW.md и AGENTS.MD есть отметки о выполнении, но некоторые разделы всё ещё помечены как "открытые" (P1/P2: frontend sinks, observability, type-check, secret rotation docs).
4. **Нет API-спецификации:** OpenAPI/Swagger отключены по умолчанию (`ENABLE_DOCS=false`). Нет какого-либо формального описания контрактов API между бэкендом и фронтендом.
5. **Нет архитектурных диаграмм:** Нет визуального представления потоков данных, границ доверия, компонентов.
6. **Глубина:** В документации хорошо описано "что сделано", но слабо описано "как работает внутри" для новых разработчиков/агентов.

---

## 8. ТРЕБОВАНИЯ К БУДУЩЕМУ ИНДЕКСАТОРУ

На основе аудита, индексатор для OpenCode должен уметь:

### 8.1 Поддерживаемые языки и форматы
- Python (основной) — парсинг импортов, классов, функций, декораторов роутеров
- JavaScript/ES modules — парсинг импортов, констант (например, `EXPECTED_WASM_SHA256`), маршрутов fetch/XHR
- HTML — извлечение ссылок на статику, data-act атрибуты (связь UI ↔ функции в app.js)
- CSS — понимание классов Tailwind (опционально)
- YAML — Docker Compose конфигурации (связи сервисов, переменные окружения)
- TOML/INI — pyproject.toml, alembic.ini, pytest.ini
- Markdown — документация, changelogs, AGENTS.MD, CODE_REVIEW.md
- WASM — бинарник (только метаданные: хеш, размер, не декомпилировать)

### 8.2 Что нужно индексировать

**Критические файлы (обязательно):**
- Все `app/core/*.py` — конфигурация, безопасность, БД, ключевые утилиты
- Все `app/routers/*.py` — API контракты, эндпоинты, ACL
- Все `app/models/*.py` — ORM модели, схема БД
- Все `app/services/*.py` — бизнес-логика
- `app/main.py`, `app/ws_manager.py`, `app/storage_main.py` — точки входа
- `app/static/app.js`, `app/static/mls-client.js`, `app/static/aethra_openmls.js` — фронтенд логика
- `app/static/openmls_wasm_bg.wasm` — метаданные (хеш)
- `alembic/env.py`, `alembic/versions/*.py` — схема БД и миграции
- `tests/*.py` — понимание ожидаемого поведения
- `README.md`, `AGENTS.MD`, `CODE_REVIEW.md`, `docs/*.md` — контекст и архитектура
- `pyproject.toml`, `requirements.txt`, `requirements-test.txt` — зависимости
- `docker-compose*.yml`, `Dockerfile` — инфраструктура

### 8.3 Что нужно исключить из индекса

| Путь | Причина |
|------|---------|
| `__pycache__/`, `.pytest_cache/`, `.ruff_cache/` | кэши, генерируемые артефакты |
| `.env` | содержит реальные секреты (SECRET_KEY, VAPID приватный ключ) — НЕ индексировать |
| `app/data/media/*.bin` | пользовательские зашифрованные блобы (runtime данные) |
| `app/static/avatars/*` | загруженные пользователем аватары |
| `app/static/vendor/*.js` | сторонние vendored библиотеки (не проектный код) |
| `node_modules/` | если появятся |
| `.git/` | отсутствует, но если появится — исключить |
| `CHANGES-TXTs/*.md` | исторические фрагменты, низкая ценность для индексации (опционально) |
| `*.pyc`, `*.pyo` | скомпилированный Python |

### 8.4 Связи, которые нужно отслеживать для индексации

1. **Роутер → Модель:** Какие модели использует каждый роутер (для понимания доступа к данным)
2. **Роутер → Сервис:** Какие сервисы вызываются (бизнес-логика)
3. **Роутер → WS manager:** Какие эндпоинты发送 через WebSocket
4. **Эндпоинт → Frontend:** Какие JS-функции вызывают какой HTTP эндпоинт (по строкам в app.js — требует heuristic анализа)
5. **Миграция → Модель:** Какие таблицы создаются/изменяются (для понимания схемы БД)
6. **Frontend → WASM:** Как фронтенд взаимодействует с OpenMLS-WASM
7. **Конфигурация → Поведение:** Как переменные окружения влияют на поведение (WORKER_TYPE, REQUIRE_REDIS, COOKIE_SECURE и др.)

### 8.5 Специфика для интеллектуальной навигации

- **Многофайловые функции:** Одна функция (например, отправка сообщения) затрагивает роутер, модель, сервис, WS менеджер, сервис push. Индексатор должен показывать все связанные файлы.
- **Состояние per-worker:** `ws_manager` состояние локально для воркера, Redis для меж-воркерного взаимодействия — важно для понимания масштабируемости.
- **Безопасность:** Rate limit ключи, fail-closed поведение, revocation список — критично для понимания угроз.
- **Зависимость от переменных окружения:** Поведение изменяется в зависимости от `WORKER_TYPE`, `REQUIRE_REDIS`, `COOKIE_SECURE`, `ENABLE_DOCS`, `MIGRATIONS_REQUIRED`, `TRUST_PROXY`.

---

## 9. РИСКИ ВНЕдрения ИНДЕКСАТОРА

| Риск | Описание | Митигация |
|------|----------|-----------|
| Отсутствие git-репозитория | Нет истории коммитов, нельзя отслеживать изменения во времени | Индексировать только текущее состояние, пометить как "базовый снимок" |
| Секреты в `.env` | Реальные SECRET_KEY, VAPID ключи в рабочем каталоге | Строго исключить `.env` из индексации, никогда не выводить содержимое |
| Один огромный JS-файл (app.js ~8000 строк) | Трудно разобрать на отдельные функции, 57 innerHTML | Индексировать на уровне модуля + выделять секции по data-act / комментариям |
| WASM бинарник | Нельзя проанализировать статически, хеш задан в JS | Индексировать только метаданные (хеш, размер, путь), ссылаться на `mls-client.js` |
| Разрозненная документация | Знания размазаны по множеству файлов | Создать сквозной индекс документации с перекрёстными ссылками |
| Неявные контракты API | Фронтенд формирует URL вручную, нет общей типизации | Индексировать строки URL в app.js и сопоставлять с роутерами Python |
| Cycles/순환ные импорты | `config.py` ← `crypto_util.py` и т.д. | Осторожный порядок обхода, обработка ошибок импорта |
| Russian language | Комментарии и документация на русском | Индексатор должен поддерживать многоязычный контент |

---

## 10. РЕКОМЕНДУЕМАЯ АРХИТЕКТУРА ИНТЕЛЛЕКТУАЛЬНОЙ НАВИГАЦИИ

### 10.1 Компоненты индексатора

```
┌─────────────────────────────────────────────────────────────┐
│                    Индексатор Aethra                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐ │
│  │ Парсер Python│  │ Парсер JS   │  │ Парсер Markdown/YAML│ │
│  │ (ast, imports)│  │ (ES modules)│  │ (документация)      │ │
│  └──────┬──────┘  └──────┬──────┘  └──────────┬──────────┘ │
│         │                │                     │             │
│         └────────────────┴─────────────────────┘             │
│                    │                                          │
│              ┌─────▼────────┐                                 │
│              │   Граф знаний │                                 │
│              │ (узлы+ребра)  │                                 │
│              └─────┬────────┘                                 │
│                    │                                          │
│        ┌───────────┴───────────┐                             │
│        │                       │                             │
│  ┌─────▼─────┐         ┌──────▼──────┐                      │
│  │ Поиск     │         │ Навигация   │                      │
│  │ (сémantic)  │         │ по коду   │                      │
│  └─────┬─────┘         └──────┬──────┘                      │
│        │                       │                             │
│        └───────────┬───────────┘                             │
│                    │                                          │
│              ┌─────▼────────┐                                 │
│              │  OpenCode    │                                 │
│              │  контекст    │                                 │
│              └──────────────┘                                 │
└─────────────────────────────────────────────────────────────┘
```

### 10.2 Узлы графа знаний

**Типы узлов:**
- `file` — файл репозитория (путь, язык, размер, строки)
- `class` — Python класс или JS класс
- `function` — функция/метод (сигнатура, файл, строка)
- `endpoint` — HTTP эндпоинт (метод, путь, роутер, проверки авторизации)
- `websocket` — WS обработчик (тип сообщения, проверки)
- `model` — ORM модель (таблица, поля, связи)
- `migration` — Alembic миграция (ревизия, создаваемые таблицы)
- `config_var` — переменная окружения (влияние на поведение)
- `security_boundary` — криптографическая граница доверия
- `doc_section` — раздел документации

**Типы рёбер:**
- `imports` — импорт модуля
- `calls` — вызов функции/сервиса
- `uses_model` — роутер/сервис использует ORM модель
- `exposes_endpoint` — роутер предоставляет эндпоинт
- `frontend_calls` — JS вызывает HTTP эндпоинт (heuristic по строкам)
- `ws_event` — WS обрабатывает тип события
- `migration_creates` — миграция создаёт таблицу
- `config_controls` — переменная окружения контролирует поведение
- `references_doc` — код ссылается на документацию
- `security_boundary` — данные пересекают криптографическую границу

### 10.3 Рекомендуемые возможности для агента

1. **Обзор архитектуры:** "Покажи все подсистемы и их связи" → обзор из §3.1
2. **Поиск по эндпоинту:** "Где реализован POST /api/messages/mls/relay?" → `app/routers/messages.py` + связанные сервисы + WS broadcast
3. **След за данными:** "Откуда берётся client_ip в rate limit?" → `app/core/client_ip.py` → `app/routers/auth.py` → `app/core/rate_limit.py`
4. **Криптографические границы:** "Что сервер может расшифровать?" → ответ: только ChannelKey (документированный компромисс), всё остальное — ciphertext
5. **Влияние переменной окружения:** "Что меняет REQUIRE_REDIS=true?" → `app/core/rate_limit.py` (fail-closed), `app/main.py` (MIGRATIONS_REQUIRED), `app/core/auth_cookies.py` (COOKIE_SECURE)
6. **Тестовое покрытие:** "Какие тесты покрывают KeyPackage consume?" → `tests/test_key_packages.py`
7. **Документация по теме:** "Как работает QR вход?" → `app/routers/qr_login.py` + `docs/genix-qr-login-implementation-notes.md` + `tests/test_qr_login.py`

### 10.4 Приоритеты индексации (порядок)

1. **P0:** `app/core/` (конфиг, безопасность, БД), `app/routers/` (API), `app/models/` (ORM), `app/main.py`, `app/ws_manager.py`
2. **P1:** `app/services/` (бизнес-логика), `app/static/mls-client.js`, `app/static/app.js` (фронтенд), `tests/` (покрытие)
3. **P2:** `docs/`, `README.md`, `AGENTS.MD`, `CODE_REVIEW.md`, `alembic/` (миграции), конфигурационные файлы
4. **P3:** `CHANGES-TXTs/` (история), скрипты, генераторы ключей

---

## ПРЕДВАРИТЕЛЬНЫЙ СПИСОК ФАЙЛОВ ДЛЯ ИНДЕКСАЦИИ

### Включить (обязательно):

```
app/main.py
app/storage_main.py
app/ws_manager.py
app/core/config.py
app/core/database.py
app/core/security.py
app/core/crypto_util.py
app/core/auth_cookies.py
app/core/deps.py
app/core/client_ip.py
app/core/rate_limit.py
app/core/storage_settings.py
app/core/image_util.py
app/core/sessions.py
app/core/password_check.py
app/models/user.py
app/models/chat.py
app/models/message.py
app/models/mls.py
app/models/mls_key_package.py
app/models/media.py
app/models/session.py
app/models/recovery.py
app/models/block.py
app/models/push.py
app/models/reaction.py
app/models/chat_kick.py
app/models/qr_login.py
app/routers/auth.py
app/routers/chats.py
app/routers/channels.py
app/routers/messages.py
app/routers/media.py
app/routers/mls.py
app/routers/key_packages.py
app/routers/history_keys.py
app/routers/recovery.py
app/routers/qr_login.py
app/routers/push.py
app/routers/users.py
app/routers/websocket.py
app/routers/ops.py
app/routers/storage_worker.py
app/schemas/auth.py
app/schemas/chat.py
app/schemas/message.py
app/schemas/mls.py
app/schemas/qr_login.py
app/schemas/recovery.py
app/schemas/user.py
app/services/mls_service.py
app/services/groups.py
app/services/channels.py
app/services/privacy.py
app/services/push_service.py
app/services/media_transfer.py
app/services/media_monitor.py
app/services/message_expiry.py
app/services/storage_peer.py
app/static/app.js
app/static/mls-client.js
app/static/aethra_openmls.js
app/static/aethra-app.css
app/static/aethra-tailwind.css
app/static/index.html
app/static/sw.js
app/static/manifest.webmanifest
alembic/env.py
alembic/versions/0001_initial_schema.py
alembic/versions/0002_user_sessions.py
alembic/versions/0003_media_files.py
alembic/versions/0004_message_actions.py
alembic/versions/0005_push_subscriptions.py
alembic/versions/0006_blocks_last_seen.py
alembic/versions/0007_client_msg_id.py
alembic/versions/0008_refresh_jti.py
alembic/versions/0009_group_roles_invites.py
alembic/versions/0010_media_storage_location.py
alembic/versions/0011_reactions_forward.py
alembic/versions/0012_pins_disappearing.py
alembic/versions/0013_channels.py
alembic/versions/0014_channel_server_key.py
alembic/versions/0015_chat_kicks.py
tests/conftest.py
tests/helpers.py
tests/test_auth.py
test_groups_acl.py
tests/test_media_acl.py
tests/test_messages_acl.py
tests/test_key_packages.py
tests/test_qr_login.py
tests/test_storage_worker.py
tests/test_smoke_security.py
README.md
AGENTS.MD
CODE_REVIEW.md
docs/CRYPTO_MODEL.md
docs/genix-qr-login-implementation-notes.md
docs/MEDIA_OFFLOAD.md
docs/GROUPS_REMOVE.md
pyproject.toml
requirements.txt
requirements-test.txt
alembic.ini
pytest.ini
docker-compose.yml
docker-compose.dev.yml
docker-compose.storage.yml
Dockerfile
scripts/check_media_status.sh
gen_vapid_keys.py
```

### Исключить из индексации:

```
.env                          # СЕКРЕТЫ — никогда не индексировать
app/data/media/*.bin          # пользовательские зашифрованные блобы (runtime)
app/static/avatars/*          # загруженные пользователем аватары
__pycache__/                  # кэш Python
.pytest_cache/                # кэш pytest
.ruff_cache/                  # кэш ruff
*.pyc, *.pyo                  # скомпилированный Python
app/static/vendor/*.js        # сторонние vendored библиотеки
node_modules/                 # если появятся
CHANGES-TXTs/*.md             # исторические фрагменты (опционально, низкий приоритет)
.openmls_wasm.d.ts            # сгенерированные TypeScript объявления WASM
.openmls_wasm.js              # WASM glue (сгенерировано wasm-pack)
app/static/openmls_wasm_bg.wasm # бинарник — только метаданные (хеш), не декомпилировать
```

---

## ИТОГОВАЯ СВОДКА

### Что удалось исследовать (оценка полноты)

**Оценка полноты исследования: ~95%**

Исследовано и прочитано:
- ✅ Полная структура репозитория (все каталоги и файлы)
- ✅ Все Python-файлы бэкенда (роутеры, модели, сервисы, ядро, схемы)
- ✅ Все тестовые файлы (8 тестовых модулей + conftest + helpers)
- ✅ Все миграции Alembic (15 версий) + env.py
- ✅ Фронтенд: app.js, mls-client.js, aethra_openmls.js, index.html, sw.js, manifest, CSS, WASM (метаданные), vendor библиотеки
- ✅ Конфигурация: .env, .env.example, pyproject.toml, requirements, alembic.ini, pytest.ini, Dockerfile, docker-compose
- ✅ Документация: README.md, AGENTS.MD, CODE_REVIEW.md, docs/*.md, changelogs
- ✅ Скрипты и генераторы ключей
- ✅ Архитектура, потоки данных, зависимости, криптографические границы
- ✅ Проблемы навигации и документации
- ✅ Требования к индексатору и рекомендуемая архитектура

Не удалось (ограничения среды):
- ⚠️ Репозиторий не является git-репозиторием — нет истории коммитов, авторства, дат изменений
- ⚠️ Тесты не были запущены (среда не имеет установленных зависимостей, и запуск pytest не требуется по условию задачи — это только аудит, не изменение)
- ⚠️ WASM бинарник не декомпилирован (и не требуется — достаточно метаданных и хеша из JS)
- ⚠️ Некоторые документ-ссылки указывают на несуществующие файлы (указано в разделе 7)

### Ключевые выводы для будущего индексатора

1. **Это зрелый прототип с сильной криптографической базой** (E2EE через OpenMLS-WASM, httpOnly refresh с ротацией, Rate limiting fail-closed, WASM хеш-проверка, ciphertext-only сервер), но с инженерным долгом на фронтенде (один 8k-строчный файл, 57 innerHTML) и отсутствием'observability.

2. **Самая сложная область для изучения изолированно:** `app/static/app.js` (всё смешано), `app/routers/chats.py` + `messages.py` (многоскопная бизнес-логика), `app/ws_manager.py` (зависимость от Redis, per-worker состояние).

3. **Самая важная связь для индексации:** роутеры → модели → сервисы → WS менеджер, и фронтенд → HTTP эндпоинты (через строки URL в app.js).

4. **Секреты:** `.env` содержит реальные ключи — строго исключить из индексации и никогда не выводить их содержимое.

5. **Языки:** Python (бэкенд), JavaScript (фронтенд), HTML/CSS, WASM — индексатор должен поддерживать все четыре плюс YAML/TOML/Markdown.

### Рекомендуемые следующие шаги

1. Создать сквозной индекс всех файлов из списка "Включить"
2. Построить граф зависимостей (импорты, вызовы, модели, эндпоинты)
3. Сопоставить фронтенд URL-строки с бэкенд роутерами
4. Прописать криптографические границы доверия как особые узлы графа
5. Исключить `.env` и пользовательские данные из индекса на уровне конфигурации
6. Создать точки входа для агента: "обзор архитектуры", "поиск по эндпоинту", "след за данными", "криптографические границы", "тестовое покрытие"

Отчёт создан: `tools/project-intelligence/AUDIT.md`