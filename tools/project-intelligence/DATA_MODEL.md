# AETHRA PROJECT INTELLIGENCE — МОДЕЛЬ ДАННЫХ

**Проект:** Aethra (`aethra-alpha`, `a0.3.x`)  
**Компонент:** Локальная система интеллектуальной навигации (Project Intelligence)  
**Статус:** Проектирование (реализация не начата)  
**Язык:** Русский

---

## 1. ОБЗОР ХРАНИЛИЩ

Система использует три уровня хранения:

| Уровень | Хранилище | Формат | Назначение |
|---------|-----------|--------|------------|
| Метаиндекс и символы | **SQLite** (`index_store.db`) | Реляционные таблицы, WAL-режим | Файлы, хеши, символы, чанки, рёбра графа, проектная память (факты/гипотезы), настройки |
| Векторы | **Qdrant** (локальный сервер, persistent storage) | Коллекции векторов + полезная нагрузка (payload) | Эмбеддинги чанков кода и документации для семантического поиска |
| Граф зависимостей (runtime) | **NetworkX** (в памяти) | Directed graph | Загружается из SQLite при старте, используется для запросов зависимостей и影响-анализа |

Схема взаимодействия при записи:
```
Indexer (tree-sitter/ast)  →  SQLite (символы, чанки, хеши, рёбра)
                                      ↳ Qdrant (векторы чанков)
                                      ↳ NetworkX (загружается из SQLite рёбер при запросе)
```

---

## 2. SQLITE СХЕМА (`index_store.db`)

База создаётся по первому запуску. Все таблицы имеют `created_at`, `updated_at` (ISO-8601 UTC). WAL-режим включён для параллельного чтения.

### 2.1 Таблица `files` — индексируемые файлы

```sql
CREATE TABLE files (
    file_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path          TEXT NOT NULL UNIQUE,        -- относительный путь от корня репозитория
    abs_path          TEXT NOT NULL,               -- абсолютный путь на диске
    language          TEXT NOT NULL,               -- python | javascript | html | css | yaml | toml | ini | markdown | bash | wasm_metadata
    mime_type         TEXT,
    size_bytes        INTEGER NOT NULL,
    line_count        INTEGER,                     -- количество строк (для текстовых)
    sha256            TEXT NOT NULL,               -- хеш содержимого для инкрементальной индексации
    mtime_ns          INTEGER,                     -- время модификации (предварительный фильтр)
    is_binary         INTEGER NOT NULL DEFAULT 0,  -- 1 = бинарный (WASM, и т.п.)
    is_excluded       INTEGER NOT NULL DEFAULT 0,  -- 1 = исключён из индексации
    index_status      TEXT NOT NULL DEFAULT 'pending', -- pending | indexed | error | skipped
    index_error       TEXT,                        -- текст ошибки при index_status = error
    indexed_at        TEXT,                        -- timestamp последней успешной индексации
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_files_sha256 ON files(sha256);
CREATE INDEX idx_files_language ON files(language);
CREATE INDEX idx_files_status ON files(index_status);
```

### 2.2 Таблица `symbols` — извлечённые символы кода

```sql
CREATE TABLE symbols (
    symbol_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id           INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    symbol_type       TEXT NOT NULL,               -- function | method | class | interface | struct | module | import | export | endpoint | websocket | model | migration | config_var | security_boundary | doc_section
    name              TEXT NOT NULL,               -- имя символа (например, send_message, Chat, POST /api/chats/)
    qualified_name    TEXT,                        -- полное qualified имя (например, app.routers.messages.send_message)
    signature         TEXT,                        -- сигнатура (декларация) символа
    docstring         TEXT,                        -- docstring / комментарий документации
    start_line        INTEGER NOT NULL,            -- начальная строка (1-based)
    end_line          INTEGER NOT NULL,            -- конечная строка (включительно)
    column_start      INTEGER,
    column_end        INTEGER,
    is_async          INTEGER DEFAULT 0,
    is_decorated      INTEGER DEFAULT 0,
    decorators        TEXT,                        -- JSON-список декораторов
    parent_symbol_id  INTEGER REFERENCES symbols(symbol_id) ON DELETE CASCADE, -- для методов внутри класса
    language          TEXT NOT NULL,
    is_api_endpoint   INTEGER DEFAULT 0,           -- 1 для HTTP эндпоинтов
    http_method       TEXT,                        -- GET | POST | PUT | DELETE | PATCH | OPTIONS
    http_path         TEXT,                        -- путь эндпоинта
    confidence        REAL NOT NULL DEFAULT 1.0,   -- 1.0 = подтверждено статически, <1.0 = heuristic
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_symbols_file ON symbols(file_id);
CREATE INDEX idx_symbols_type ON symbols(symbol_type);
CREATE INDEX idx_symbols_name ON symbols(name);
CREATE INDEX idx_symbols_qualified ON symbols(qualified_name);
CREATE INDEX idx_symbols_parent ON symbols(parent_symbol_id);
CREATE INDEX idx_symbols_endpoint ON symbols(is_api_endpoint, http_method, http_path);
```

### 2.3 Таблица `chunks` — текстовые чанки для поиска и эмбеддингов

```sql
CREATE TABLE chunks (
    chunk_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id           INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    symbol_id         INTEGER REFERENCES symbols(symbol_id) ON DELETE SET NULL, -- NULL для чанков уровня модуля/секции
    chunk_type        TEXT NOT NULL,               -- function | method | class | module | route | doc_section | block
    content           TEXT NOT NULL,               -- текст чанка (для BM25 и контекста)
    content_sha256    TEXT NOT NULL,               -- хеш текста чанка
    start_line        INTEGER NOT NULL,
    end_line          INTEGER NOT NULL,
    token_count       INTEGER,                     -- приближённое количество токенов
    embedding_id      TEXT,                        -- ссылка на вектор в Qdrant (point id)
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_chunks_file ON chunks(file_id);
CREATE INDEX idx_chunks_symbol ON chunks(symbol_id);
CREATE INDEX idx_chunks_type ON chunks(chunk_type);
CREATE INDEX idx_chunks_embedding ON chunks(embedding_id);
```

### 2.4 Таблица `edges` — рёбра графа зависимостей

```sql
CREATE TABLE edges (
    edge_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type       TEXT NOT NULL,               -- file | function | method | class | endpoint | websocket | model | config_var | doc_section | security_boundary
    source_id         TEXT NOT NULL,               -- идентификатор источника (qualified name или file:...)
    target_type       TEXT NOT NULL,
    target_id         TEXT NOT NULL,
    edge_type         TEXT NOT NULL,               -- imports | calls | uses_model | exposes_endpoint | frontend_calls | ws_event | migration_creates | config_controls | references_doc | implements | security_boundary
    confidence        REAL NOT NULL DEFAULT 1.0,   -- 1.0 = подтверждено статически; <1.0 = heuristic
    confirmed         INTEGER NOT NULL DEFAULT 1,  -- 1 = подтверждённая связь; 0 = предположительная (не возвращать как подтверждённую)
    file_id           INTEGER REFERENCES files(file_id) ON DELETE CASCADE, -- файл, где зафиксирована связь
    line_number       INTEGER,                     -- строка связи в исходнике
    created_at        TEXT NOT NULL
);
CREATE INDEX idx_edges_source ON edges(source_type, source_id);
CREATE INDEX idx_edges_target ON edges(target_type, target_id);
CREATE INDEX idx_edges_type ON edges(edge_type);
CREATE INDEX idx_edges_confirmed ON edges(confirmed);
CREATE INDEX idx_edges_file ON edges(file_id);
```

### 2.5 Таблица `file_hashes` — контроль инкрементальной индексации

```sql
CREATE TABLE file_hashes (
    rel_path          TEXT PRIMARY KEY,
    sha256            TEXT NOT NULL,
    mtime_ns          INTEGER,
    indexed_at        TEXT NOT NULL,
    index_status      TEXT NOT NULL
);
```

### 2.6 Таблица `project_memory_facts` — подтверждённые факты архитектурной памяти

```sql
CREATE TABLE project_memory_facts (
    fact_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    key               TEXT NOT NULL UNIQUE,        -- например "channel_key.server_held"
    value             TEXT NOT NULL,               -- текст факта
    source_file       TEXT NOT NULL,               -- файл-источник
    source_lines      TEXT,                        -- "start-end" или JSON список
    confirmed_by      TEXT,                        -- кем/чем подтверждён (audit | code | doc)
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_facts_key ON project_memory_facts(key);
```

### 2.7 Таблица `project_memory_hypotheses` — неподтверждённые предположения

```sql
CREATE TABLE project_memory_hypotheses (
    hypothesis_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    key               TEXT NOT NULL UNIQUE,
    value             TEXT NOT NULL,
    rationale         TEXT,                        -- почему появилась гипотеза
    verification_plan TEXT,                        -- как проверить
    status            TEXT NOT NULL DEFAULT 'unverified', -- unverified | verified | rejected
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX idx_hypotheses_status ON project_memory_hypotheses(status);
```

### 2.8 Таблица `index_meta` — метаинформация о состоянии индекса

```sql
CREATE TABLE index_meta (
    key               TEXT PRIMARY KEY,
    value             TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
-- Примеры ключей:
-- "index_version" = "1"
-- "last_full_index_at" = ISO timestamp
-- "last_incremental_check_at" = ISO timestamp
-- "embedding_model" = "paraphrase-multilingual-MiniLM-L12-v2"
-- "total_files" = 120
-- "total_symbols" = 3400
-- "total_chunks" = 5200
-- "integrity_hash" = SHA-256 над выборочными контрольными суммами таблиц
```

---

## 3. QDRANT — ВЕКТОРНЫЕ КОЛЛЕКЦИИ

Qdrant запускается локально с persistent storage в `tools/project-intelligence/qdrant_storage/`. Дистанция: cosine. Векторы: плотные, размерность зависит от модели (например, 384 для `paraphrase-multilingual-MiniLM-L12-v2`).

### 3.1 Коллекция `code_chunks`

Эмбеддинги текстовых чанков кода и документации.

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | UUID (int64) | внутренний id Qdrant, сопоставляется с `chunks.embedding_id` |
| `vector` | float[] | эмбеддинг текста чанка |
| `payload.chunk_id` | integer | ссылка на `chunks.chunk_id` |
| `payload.file_id` | integer | ссылка на `files.file_id` |
| `payload.symbol_id` | integer | ссылка на `symbols.symbol_id` (nullable) |
| `payload.rel_path` | string | относительный путь файла |
| `payload.language` | string | язык файла |
| `payload.chunk_type` | string | тип чанка |
| `payload.start_line` | integer | начальная строка |
| `payload.end_line` | integer | конечная строка |
| `payload.content_sha256` | string | хеш текста (для проверки актуальности) |

**Фильтры при поиске:** по `language`, `chunk_type`, `rel_path` (префикс), `file_id`.

### 3.2 Коллекция `doc_chunks` (опционально, может быть объединена с `code_chunks`)

Эмбеддинги разделов документации (Markdown, AGENTS.MD, CODE_REVIEW.md, changelogs). Атрибуты payload аналогичны `code_chunks` с добавлением `payload.section_title`.

**Решение:** одна коллекция `code_chunks` используется для обоих типов чанков (код + документация), различие по `payload.chunk_type` (`doc_section` vs `function` и т.д.). Это уменьшает количество коллекций и упрощает MCP API.

### 3.3 Точка velhoсти векторов

При инкрементальной переиндексации файла:
1. Удаляются все векторы из Qdrant с `payload.file_id = <изменённый файл>`.
2. Создаются новые чанки и векторы для обновлённого содержимого.

---

## 4. NETWORKX — ГРАФ ЗАВИСИМОСТИ (RUNTIME)

Граф не хранится как отдельный файл; он **строится в памяти из таблицы `edges` SQLite** при старте MCP-сервера или по требованию.

### 4.1 Модель графа

- Граф направленный (`networkx.DiGraph`).
- Узлы: идентификаторы из `symbols.qualified_name` или `files.rel_path`, атрибуты узла берутся из таблиц `files`/`symbols`.
- Рёбра: из таблицы `edges`, только те, где `confirmed = 1` (для подтверждённых запросов); при запросе с флагом `include_heuristic=True` добавляются и `confirmed = 0`.

### 4.2 Атрибуты узла

| Атрибут | Источник |
|---------|----------|
| `type` | `symbols.symbol_type` или `files.language` |
| `file` | `files.rel_path` |
| `start_line` / `end_line` | `symbols` |
| `name` | `symbols.name` |
| `language` | `files.language` |

### 4.3 Атрибуты ребра

| Атрибут | Источник |
|---------|----------|
| `edge_type` | `edges.edge_type` |
| `confidence` | `edges.confidence` |
| `confirmed` | `edges.confirmed` |
| `line_number` | `edges.line_number` |

### 4.3 Поддерживаемые обходы (запросы)

- `neighbors(node, direction='out'/'both', edge_types=[...], depth=1)` — прямые/обратные зависимости.
- `shortest_path(source, target)` — кратчайшая цепочка связей.
- `subgraph(nodes, depth=2)` — induced подграф для контекста.
- `cycles()` — обнаружение циклических импортов.

---

## 5. ФОРМАТЫ ФАЙЛОВ ПРОЕКТНОЙ ПАМЯТИ (`project_memory/`)

Хранятся как файлы на диске (JSON + Markdown), дублируются в SQLite таблицах `project_memory_facts` / `project_memory_hypotheses` для запросов через MCP.

### 5.1 `facts.json`

```json
{
  "version": 1,
  "updated_at": "2026-12-05T12:00:00Z",
  "facts": [
    {
      "key": "channel_key.server_held_aes_key",
      "value": "Сервер хранит AES-ключ канала (ChannelKey.key_b64) в base64 — документированный компромисс, сервер может расшифровать сообщения канала.",
      "source_file": "app/models/chat.py",
      "source_lines": "ChannelKey.key_b64",
      "confirmed_by": "audit",
      "verified_at": "2026-12-05"
    },
    {
      "key": "server.ciphertext_only_messages",
      "value": "Сервер не видит plaintext сообщений и медиа — хранит только ciphertext + минимум метаданных.",
      "source_file": "app/models/message.py, app/routers/messages.py",
      "confirmed_by": "code"
    }
  ]
}
```

### 5.2 `hypotheses.json`

```json
{
  "version": 1,
  "hypotheses": [
    {
      "key": "config_crypto_util_circular_import",
      "value": "Возможен циклический импорт между app/core/config.py и app/core/crypto_util.py при изменении порядка импортов.",
      "rationale": "config.py импортирует is_weak_secret_key из crypto_util.py на уровне модуля.",
      "verification_plan": "Проверить граф импортов после изменений в этих двух файлах.",
      "status": "unverified"
    }
  ]
}
```

### 5.3 Markdown-файлы памяти

| Файл | Содержание |
|------|------------|
| `architecture.md` | Подтверждённое описание подсистем и границ (из §3.1 аудита) |
| `decisions/NNNN-<slug>.md` | Architectural Decision Records (по одному на решение) |
| `rules.md` | Правила разработки (нет облачных API, локальный только, статический парсинг) |
| `components.md` | Взаимосвязи компонентов (ссылки на граф, не дублирующий граф полностью) |
| `known_issues.md` | Известные проблемы (P1/P2 tech debt из CODE_REVIEW.md) |
| `status.md` | Текущий статус проекта (спринты, AGENTS.MD) |
| `changelog.md` | История значимых изменений (CHANGES-*.md) |

---

## 6. ПОТОК ЗАПИСИ ЧАНКА (пример)

Индексация функции `send_message` в `app/routers/messages.py`:

1. **SQLite `files`:** запись/обновление строки с `rel_path='app/routers/messages.py'`, `sha256=<хеш файла>`.
2. **SQLite `symbols`:** запись символа `function:send_message`, `start_line=45`, `end_line=120`, `is_api_endpoint=1`, `http_method=POST`, `http_path=/api/messages/`.
3. **SQLite `chunks`:** чанк с телом функции, `embedding_id` временно NULL.
4. **Embedding:** `sentence-transformers` переводит текст чанка в вектор (384 dim).
5. **Qdrant:** upsert точки в коллекцию `code_chunks` с payload (`chunk_id`, `file_id`, `rel_path`, ...). Возвращённый `point id` записывается в `chunks.embedding_id`.
6. **SQLite `edges`:** рёбра `uses_model` (→ Message), `calls` (→ manager.broadcast), `exposes_endpoint` (→ endpoint).
7. **NetworkX:** при следующем запросе граф перезагружается из `edges`.

---

## 7. ОЦЕНКА РАЗМЕРОВ (для оборудования 12 ядер / 31 ГБ RAM)

| Сущность | Приблизительное количество | Размер на диске |
|----------|---------------------------|-----------------|
| Файлы (`files`) | ~220 | ~20 KB |
| Символы (`symbols`) | ~3 000–5 000 | ~1–2 MB |
| Чанки (`chunks`) | ~5 000–8 000 | ~2–4 MB |
| Рёбра (`edges`) | ~8 000–15 000 | ~1–3 MB |
| Векторы Qdrant (`code_chunks`) | ~5 000–8 000 × 384 float32 | ~8–15 MB |
| SQLite база всего | — | ~10–30 MB |
| Эмбеддинг-модель (веса) | 1 шт. | ~80–230 MB |

Итого: индекс занимает не более **100–300 МБ** на диске, что 잘 вписывается в ограничения ресурсов.

---

## 8. РЕЗЕРВНОЕ КОПИРОВАНИЕ И ВОССТАНОВЛЕНИЕ

- **Полное резервное копирование:** архивация `index_store.db`, `project_memory/`, `qdrant_storage/`.
- **Восстановление:** распаковка архива, проверка целостности (`index_meta.integrity_hash`), при несовпадении — полная переиндексация (`reindex_project --full`).
- **Проверка целостности:** supervizory control sum — сравнение количества строк в `files`, `symbols`, `chunks`, `edges` с valeurs в `index_meta`, а также пересчёт хеша отдельных файлов.
