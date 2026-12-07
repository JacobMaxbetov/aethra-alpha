# AETHRA PROJECT INTELLIGENCE — MCP API

**Проект:** Aethra (`aethra-alpha`, `a0.3.x`)  
**Компонент:** MCP-сервер интеллектуальной навигации (Project Intelligence)  
**Транспорт:** `stdio` (локальный процесс, запускаемый OpenCode)  
**Статус:** Проектирование (реализация не начата)  
**Язык:** Русский  
**Базис:** `ARCHITECTURE.md`, `DATA_MODEL.md`, `IMPLEMENTATION_PLAN.md`

---

## 1. ОБЗОР

MCP-сервер — единственная точка входа для OpenCode в систему интеллектуальной навигации. Все 10 инструментов работают локально, не передают код за пределы машины, не обращаются к облачным API.

Список инструментов (окончательный, объединён где это сокращает расход контекста без потери функциональности):

| # | Инструмент | Назначение |
|---|------------|------------|
| 1 | `project_overview` | Обзор архитектуры, подсистем, статуса проекта |
| 2 | `search_code` | Гибридный поиск (векторы + BM25 + имена + пути + точные совпадения) |
| 3 | `find_symbol` | Точечный поиск символа по имени (функция, класс, эндпоинт, модель) |
| 4 | `get_symbol` | Полное определение символа (фрагмент кода + файл:строка) |
| 5 | `get_dependencies` | Прямые и транзитивные зависимости узла |
| 6 | `get_impact_analysis` | Кто затронут при изменении символа (обратные зависимости) |
| 7 | `get_relevant_context` | Сборка компактного контекста под задачу с бюджетом токенов |
| 8 | `get_architecture` | Архитектурная память: решения, правила, известные проблемы, статус |
| 9 | `update_project_memory` | Обновление архитектурной памяти (факты / гипотезы) |
| 10 | `reindex_project` | Переиндексация: полная / инкрементальная / по модулю / проверка целостности |

**Почему не объединеныさらに:** `search_code` уже объединяет 5 режимов поиска (векторы, BM25, имена, пути, точные совпадения). `get_dependencies` и `get_impact_analysis` разделены, так как OpenCode использует их в разных сценариях (навигация «вперёд» vs анализ влияния «назад»). Дальнейшее объединение снизит granularность и увеличит расход контекста.

---

## 2. ОБЩИЕ ПРАВИЛА

### 2.1 Формат запроса/ответа

Все инструменты siguen спецификации MCP: вход — JSON-объект с именованными параметрами, выход — JSON-объект с полем `result` (успех) или `error` (ошибка).

Пример успешного ответа:
```json
{
  "result": {
    "ok": true,
    ...
  }
}
```

Пример ошибки:
```json
{
  "error": {
    "code": -32603,
    "message": "Internal error",
    "data": { "detail": "..." }
  }
}
```

### 2.2 Параметры, общие для многих инструментов

| Параметр | Тип | Описание | По умолчанию |
|----------|-----|----------|--------------|
| `top_k` | integer | Максимальное количество результатов | 10 |
| `include_heuristic` | boolean | Включать heuristic-связи (неподтверждённые) | false |
| `max_depth` | integer | Максимальная глубина обхода графа | 3 |

### 2.3 Безопасность

- Файл `.env` проекта Aethra **никогда** не читается и не возвращается.
- Секреты (SECRET_KEY, VAPID ключи, пароли) не попадают в поиск, контекст или архитектурную память.
- Все ответы содержат только ссылки на файлы и фрагменты кода, никогда не полное содержимое secret-файлов.

### 2.4 Ограничение контекста

Инструменты, возвращающие фрагменты кода (`get_symbol`, `get_relevant_context`), ограничивают общий объём текста бюджетом токенов (по умолчанию 8 000 токенов, приближённая оценка `len(текст) / 4`).

---

## 3. ОПИСАНИЕ ИНСТРУМЕНТОВ

### 3.1 `project_overview`

**Назначение:** краткий обзор архитектуры кодовой базы, подсистем, статуса проекта и состояния индекса.

**Входные параметры:**
```json
{
  "detail": "brief | full"   //brief — сводка, full — с деталями по подсистемам (default: brief)
}
```

**Выходные данные:**
```json
{
  "project": "aethra-alpha",
  "version": "a0.3.x",
  "total_files": 220,
  "indexed_files": 195,
  "total_symbols": 4200,
  "total_chunks": 6100,
  "languages": ["python", "javascript", "html", "css", "yaml", "toml", "markdown"],
  "subsystems": [
    { "name": "Auth & Sessions", "files": [...], "criticality": "P0" },
    { "name": "MLS E2EE", "files": [...], "criticality": "P0" },
    ...
  ],
  "index_status": "healthy | degraded | needs_reindex",
  "last_indexed": "2026-12-05T12:00:00Z",
  "known_limitations": [
    "Репозиторий не является git-репозиторием — инкрементальная индексация по хешам файлов, а не по git diff",
    "Файл .env исключён из индексации (содержит секреты)"
  ]
}
```

**Сценарий использования OpenCode:** первый вызов при начале работы с проектом, чтобы понять структуру и состояние индекса.

---

### 3.2 `search_code`

**Назначение:** единая точка входа для гибридного поиска. Объединяет векторный поиск, BM25, поиск по именам символов, поиск по путям и точные совпадения с ранжированием RRF.

**Входные параметры:**
```json
{
  "query": "string",                      // поисковый запрос (русский или английский)
  "mode": "hybrid | vector | bm25 | symbol | path | exact",  // default: hybrid
  "top_k": 10,                            // 1..50
  "language": "python | javascript | ...", // опциональная фильтрация по языку
  "file_path_pattern": "string",          // опциональная маска пути, например "app/routers/*"
  "include_docs": true,                   // включать ли документацию в результаты (default: true)
  "include_heuristic": false              // включать heuristic-связи (для mode=symbol/path)
}
```

**Выходные данные:**
```json
{
  "query": "KeyPackage consume",
  "mode": "hybrid",
  "total_found": 23,
  "results": [
    {
      "rank": 1,
      "score": 0.87,
      "source": "vector",                 // vector | bm25 | symbol | path | exact
      "chunk_id": 412,
      "file": "app/routers/key_packages.py",
      "symbol": "consume_key_package",
      "start_line": 145,
      "end_line": 178,
      "snippet": "async def consume_key_package(...): ...",
      "matched_terms": ["key_package", "consume"]
    },
    ...
  ]
}
```

**Примечание:** при `mode=hybrid` результаты от всех компонентов объединяются по RRF (Reciprocal Rank Fusion, k=60).

**Сценарий использования:** «Найти всё, что относится к шифрованию медиа», «Где определяется проверка размера аватара?».

---

### 3.3 `find_symbol`

**Назначение:** точечный поиск символа по имени. Быстрее и точнее `search_code` с `mode=symbol`, когда нужно найти конкретную функцию, класс, эндпоинт или модель.

**Входные параметры:**
```json
{
  "name": "string",                       // имя или часть имени символа
  "symbol_type": "function | class | method | endpoint | model | interface | module | all",  // default: all
  "exact_match": false,                   // true — только точные совпадения имени
  "top_k": 10
}
```

**Выходные данные:**
```json
{
  "query": "send_message",
  "exact_match": false,
  "matches": [
    {
      "symbol_id": 284,
      "name": "send_message",
      "qualified_name": "app.routers.messages.send_message",
      "symbol_type": "function",
      "file": "app/routers/messages.py",
      "start_line": 62,
      "end_line": 130,
      "is_async": true,
      "is_api_endpoint": true,
      "http_method": "POST",
      "http_path": "/api/messages/",
      "signature": "async def send_message(...) -> MessageResponse:",
      "docstring": "Отправка зашифрованного сообщения...",
      "confidence": 1.0
    }
  ]
}
```

**Сценарий использования:** «Где функция send_message?», «Покажи класс Chat».

---

### 3.4 `get_symbol`

**Назначение:** получить полное определение символа — фрагмент исходного кода с файлом и строками. Возвращает не целый файл, а только релевантный фрагмент (тело функции, класс, декоратор роутера).

**Входные параметры:**
```json
{
  "symbol_id": 284,                       // или symbol_name + file для поиска по имени
  "symbol_name": "send_message",          // альтернатива symbol_id
  "file": "app/routers/messages.py",      // требуется если задан symbol_name
  "include_context_lines": 5,             // строк контекста до/после (default: 5)
  "max_lines": 200                        // обрезать если фрагмент больше (default: 200)
}
```

**Выходные данные:**
```json
{
  "symbol": {
    "name": "send_message",
    "file": "app/routers/messages.py",
    "start_line": 62,
    "end_line": 130
  },
  "source": [
    { "line": 62, "code": "async def send_message(...):" },
    { "line": 63, "code": "    ..." },
    ...
  ],
  "related_symbols": [                    // символы, вызываемые внутри (из графа)
    { "name": "manager.broadcast_mls_message", "file": "app/ws_manager.py" }
  ],
  "dependencies": [                       // прямые зависимости символа
    { "type": "uses_model", "target": "app.models.message.Message" }
  ]
}
```

**Сценарий использования:** «Покажи код функции send_message целиком (фрагмент, не весь файл)».

---

### 3.5 `get_dependencies`

**Назначение:** прямые и транзитивные зависимости узла (файл, функция, класс, эндпоинт). Двигается «вперёд» — от символа к тому, от чего он зависит.

**Входные параметры:**
```json
{
  "node": "file:app/routers/messages.py | func:app.routers.messages.send_message | class:app.models.chat.Chat",
  "direction": "out | both",              // out — зависимости узла, both — и прямые, и обратные (default: out)
  "edge_types": ["imports", "calls", "uses_model", "exposes_endpoint"],  // опциональная фильтрация
  "max_depth": 3,                         // 1..5 (default: 3)
  "include_heuristic": false,             // включать heuristic-связи (default: false)
  "top_k": 50
}
```

**Выходные данные:**
```json
{
  "node": "func:app.routers.messages.send_message",
  "direction": "out",
  "max_depth": 3,
  "nodes": [
    { "id": "func:...send_message", "type": "function", "file": "app/routers/messages.py" },
    { "id": "model:app.models.message.Message", "type": "model", "file": "app/models/message.py" },
    { "id": "func:app.ws_manager.broadcast_mls_message", "type": "function", "file": "app/ws_manager.py" }
  ],
  "edges": [
    { "source": "...send_message", "target": "...Message", "type": "uses_model", "confirmed": true },
    { "source": "...send_message", "target": "...broadcast_mls_message", "type": "calls", "confirmed": true }
  ],
  "cycles": [],                           // обнаруженные циклы (если есть)
  "note": "Все связи статически подтверждены (confirmed=true)"
}
```

**Сценарий использования:** «От чего зависит функция отправки сообщения?»

---

### 3.6 `get_impact_analysis`

**Назначение:** обратные зависимости — кто и что затронуто при изменении данного символа. Двигается «назад» — от символа к его потребителям.

**Входные параметры:**
```json
{
  "node": "file:app/models/message.py | func:... | class:...",
  "edge_types": ["calls", "uses_model", "imports", "frontend_calls"],
  "max_depth": 3,
  "include_heuristic": false,
  "top_k": 50
}
```

**Выходные данные:**
```json
{
  "node": "model:app.models.message.Message",
  "impacted_nodes": [
    { "id": "func:app.routers.messages.send_message", "type": "function", "via": "uses_model", "depth": 1 },
    { "id": "func:app.routers.messages.edit_message", "type": "function", "via": "uses_model", "depth": 1 },
    { "id": "file:app/static/app.js", "type": "file", "via": "frontend_calls", "confirmed": false, "depth": 2 }
  ],
  "summary": "Изменение модели Message затрагивает 3 функции роутера и, по heuristic, frontend (app.js)",
  "recommendation": "Проверить тесты: tests/test_messages_acl.py"
}
```

**Сценарий использования:** «Что сломается, если я изменю модель Message?»

---

### 3.7 `get_relevant_context`

**Назначение:** ключевой инструмент для OpenCode. По задаче агента формирует компактный контекст с источниками и строками, укладывающийся в бюджет токенов.

**Входные параметры:**
```json
{
  "task": "string",                       // описание задачи на русском или английском
  "budget_tokens": 8000,                  // лимит токенов (default: 8000, max: 32000)
  "include_tests": true,                  // включать ли связанные тесты (default: true)
  "include_architecture": true,           // включать ли архитектурные решения (default: true)
  "max_depth_dependencies": 2             // глубина зависимостей для контекста (default: 2)
}
```

**Выходные данные:**
```json
{
  "task": "добавить валидацию размера аватара при загрузке",
  "budget_tokens": 8000,
  "used_tokens": 3150,
  "sections": [
    {
      "title": "Затронутые подсистемы",
      "content": "Пользователи, медиа, безопасность (PROFILE, AVATAR)"
    },
    {
      "title": "Исходные фрагменты",
      "entries": [
        {
          "source": "app/core/image_util.py:45-60",
          "snippet": "def strip_exif(...): ...\nMAX_AVATAR_SIZE = 2 * 1024 * 1024",
          "relevance": 0.94
        },
        {
          "source": "app/routers/users.py:210-230",
          "snippet": "@router.patch(\"/me/avatar\")\nasync def upload_avatar(...): ...",
          "relevance": 0.91
        }
      ]
    },
    {
      "title": "Связанные зависимости",
      "entries": [
        { "source": "app/core/config.py", "symbol": "MAX_AVATAR_SIZE", "via": "config_controls" }
      ]
    },
    {
      "title": "Тесты",
      "entries": [
        { "source": "tests/test_media_acl.py:100-115", "description": "тест загрузки аватара, magic bytes" }
      ]
    },
    {
      "title": "Архитектурные решения",
      "entries": [
        { "source": "decisions/0002-ciphertext-only-server.md", "summary": "сервер хранит только ciphertext" }
      ]
    }
  ],
  "truncated": false,                     // true если контекст был обрезан под бюджет
  "sources": [                            // список всех уникальных файлов в контексте
    "app/core/image_util.py",
    "app/routers/users.py",
    "tests/test_media_acl.py"
  ]
}
```

**Алгоритм сборки (8 шагов):**
1. Определение затрагиваемых подсистем по ключевым словам задачи.
2. Поиск символов (`search_code`, `find_symbol`).
3. Получение исходных фрагментов (`get_symbol`).
4. Поиск прямых и транзитивных зависимостей (`get_dependencies`, глубина ≤ max_depth_dependencies).
5. Поиск интерфейсов и контрактов (эндпоинты, Pydantic-схемы, ORM-модели, WS-события).
6. Поиск связанных тестов (таблица покрытия тестами).
7. Поиск архитектурных решений (Project Memory).
8. Формирование компактного контекста с источниками и строками, обрезка под `budget_tokens`.

**Сценарий использования:** «Подготовь контекст для задачи: добавить проверку размера аватара 2 MiB».

---

### 3.8 `get_architecture`

**Назначение:** вернуть архитектурную память — подтверждённые факты, технические решения, правила разработки, известные проблемы, статус проекта.

**Входные параметры:**
```json
{
  "section": "all | decisions | rules | components | known_issues | status | changelog",  // default: all
  "include_hypotheses": false            // включать ли неподтверждённые гипотезы (default: false)
}
```

**Выходные данные:**
```json
{
  "sections": {
    "decisions": [
      {
        "id": "0001",
        "title": "HTTP-only refresh cookie с ротацией",
        "summary": "Refresh token только в httpOnly cookie, ротация при использовании, обнаружение повторного использования отзывает всю семью сессий.",
        "source": "AGENTS.MD, app/core/auth_cookies.py",
        "status": "confirmed"
      },
      {
        "id": "0003",
        "title": "Server-held Channel Key (компромисс)",
        "summary": "AES-ключ канала хранится на сервере в base64 (ChannelKey.key_b64) для офлайн-дистрибуции подписчикам. Сервер может расшифровать сообщения канала — документированный компромисс.",
        "source": "app/models/chat.py, AUDIT.md §3.4",
        "status": "confirmed"
      }
    ],
    "known_issues": [
      { "id": "P1", "title": "Frontend innerHTML sinks", "severity": "medium", "file": "app/static/app.js" },
      { "id": "P2", "title": "Отсутствует type-check", "severity": "low" }
    ],
    "status": "E2 в работе, E2.5 закрыт, нативные клиенты запланированы после E2"
  }
}
```

**Сценарий использования:** «Как принимаются решения по безопасности?», «Какие известные проблемы в проекте?»

---

### 3.9 `update_project_memory`

**Назначение:** обновить архитектурную память (добавить/скорректировать факт или гипотезу). Доступно только для подтверждённых фактов с ссылками на источник; гипотезы помечаются как `unverified`.

**Входные параметры:**
```json
{
  "action": "add_fact | add_hypothesis | update_fact | reject_hypothesis",
  "key": "string",                        // уникальный ключ, например "channel_key.server_held"
  "value": "string",                      // текст факта/гипотезы
  "source_file": "string",                // файл-источник (обязательно для фактов)
  "source_lines": "string",               // строки источника, например "145-178"
  "rationale": "string",                  // для гипотез: почему появилась
  "verification_plan": "string"           // для гипотез: как проверить
}
```

**Выходные данные:**
```json
{
  "action": "add_fact",
  "key": "channel_key.server_held",
  "status": "saved",
  "stored_in": ["project_memory/facts.json", "SQLite project_memory_facts"]
}
```

**Безопасность:** нельзя обновить память так, чтобы в неё попали секреты из `.env` — сервер валидирует входящий текст на отсутствие шаблонов секретов.

**Сценарий использования:** Агент обнаружил новую архитектурную связь и фиксирует её в памяти как факт со ссылкой на файл:строку.

---

### 3.10 `reindex_project`

**Назначение:** управление индексацией — полная переиндексация, инкрементальная проверка, переиндексация отдельного модуля, проверка целостности.

**Входные параметры:**
```json
{
  "action": "full | incremental | module | check",
  "module_path": "app/routers/",          // требуется для action=module
  "force": false                          // force=true игнорирует кеш хешей (для full/incremental)
}
```

**Выходные данные:**
```json
{
  "action": "incremental",
  "files_scanned": 220,
  "files_changed": 3,
  "files_indexed": 3,
  "files_removed": 0,
  "errors": [],
  "duration_seconds": 4.2,
  "index_status": "healthy",
  "note": "Инкрементальная индексация по хешам SHA-256 (git-репозиторий отсутствует, git diff недоступен)"
}
```

При `action=check`:
```json
{
  "action": "check",
  "sqlite_tables_ok": true,
  "qdrant_collections_ok": true,
  "graph_nodes": 4200,
  "graph_edges": 9800,
  "integrity_hash": "sha256:ab12cd34...",
  "consistent": true
}
```

**Примечание (противоречие T1):** репозиторий Aethra не инициализирован как git (нет `.git`). Инкрементальная индексация реализуется по хешам содержимого файлов, а не по `git diff`. Это зафиксировано в документации и в ответе инструмента.

**Сценарий использования:** «Переиндексируй только `app/routers/` после изменений», «Проверь целостность индекса».

---

## 4. ПРИМЕРЫ ВЗАИМОДЕЙСТВИЯ OpenCode → MCP

### Пример 1: Найти и изучить функцию

1. `find_symbol` { "name": "consume_key_package", "exact_match": true } → получаем `symbol_id`, файл, строку.
2. `get_symbol` { "symbol_id": <id> } → получаем фрагмент кода с `app/routers/key_packages.py:145-178`.
3. `get_dependencies` { "node": "func:...consume_key_package", "max_depth": 2 } → видим зависимости от моделей `mls_key_package`, сервиса `mls_service`.

### Пример 2: Подготовить контекст для задачи

`get_relevant_context` { "task": "исправить обработку ошибки при consume KeyPackage, добавить тест", "budget_tokens": 8000 } → получает компактный контекст: фрагмент функции, связанные модели, файл теста `tests/test_key_packages.py`, архитектурное решение про KeyPackage.

### Пример 3: Анализ влияния изменения

`get_impact_analysis` { "node": "model:app.models.message.Message", "max_depth": 3 } → видит все роутеры и сервисы, использующие модель Message, плюс frontend-связи через heuristic `frontend_calls` из `app.js`.

---

## 5. ОБРАБОТКА ОШИБОК

Все инструменты возвращают MCP-ошибки со стандартными кодами:
- `-32600` — неверный запрос (отсутствуют обязательные параметры).
- `-32601` — метод не найден (инструмент не реализован).
- `-32603` — внутренняя ошибка (с деталями в `data`).
- `-32800` — превышен бюджет токенов (для `get_relevant_context`).
- `-32801` — индекс не инициализирован (требуется `reindex_project --full`).

Логирование всех вызовов ведётся через `logging` с уровнем `LOG_LEVEL`.

---

## 6. ТРАНСПОРТ И ЗАПУск

MCP-сервер запускается как локальный процесс на `stdio`. OpenCode подключается к нему как к локальному MCP-серверу. Сетевого доступа нет, облачных API нет. Конфигурация сервера (путь к репозиторию, путь к Qdrant storage, бюджет токенов по умолчанию, модель эмбеддингов) задаётся через `.env` самого индексатора (не путать с `.env` проекта Aethra, который никогда не читается).
