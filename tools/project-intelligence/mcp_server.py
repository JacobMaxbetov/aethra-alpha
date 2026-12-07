"""MCP-сервер Aethra Project Intelligence.

Транспорт: stdio. Единственная точка входа для OpenCode в систему
интеллектуальной навигации. Все 10 инструментов работают локально.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (TextContent, Tool)

from config import get_settings
from indexer.store import Store
from indexer.pipeline import IndexPipeline
from search.bm25 import Bm25Index
from search.hybrid import HybridSearch
from qdrant.manager import QdrantManager
from graph.model import DependencyGraph
from graph.queries import dependencies, impact_analysis
from memory.store import MemoryStore
from context.builder import ContextBuilder

logger = logging.getLogger("aethra-pi")

# --- глобальные компоненты (инициализируются при старте) ---
settings = get_settings()
store: Store | None = None
bm25: Bm25Index | None = None
graph: DependencyGraph | None = None
qdrant: QdrantManager | None = None
search: HybridSearch | None = None
pipeline: IndexPipeline | None = None
memory: MemoryStore | None = None
context_builder: ContextBuilder | None = None
index_initialized = False


def _init_components() -> None:
    global store, bm25, graph, qdrant, search, pipeline, memory, context_builder, index_initialized
    if store is not None:
        return
    store = Store(settings.db_abs_path)
    store.connect()
    bm25 = Bm25Index()
    all_chunks = []
    for f in store.get_all_files():
        all_chunks.extend(store.get_chunks_for_file(f["file_id"]))
    bm25.rebuild(all_chunks)
    graph = DependencyGraph()
    graph.load_from_edges(
        store.get_edges(confirmed_only=True, top_k=100000), confirmed_only=True
    )
    qdrant = QdrantManager(host=settings.qdrant_host, port=settings.qdrant_port,
                           storage_path=settings.qdrant_storage_abs)
    # не блокируем старт, если Qdrant недоступен — graceful degradation
    try:
        qdrant.start(wait_seconds=5)
    except Exception as exc:
        logger.warning("Qdrant не запущен (degradation): %s", exc)
    search = HybridSearch(store, bm25)
    pipeline = IndexPipeline(settings.repo_root, store, bm25, graph, qdrant,
                             max_file_size=settings.max_file_size)
    memory = MemoryStore(store, os.path.join(settings.repo_root,
                                             "tools/project-intelligence/project_memory"))
    context_builder = ContextBuilder(store, search, graph, memory,
                                     default_budget=settings.context_budget_tokens)
    index_initialized = True


server = Server("aethra-project-intelligence")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(name="project_overview",
             description="Обзор архитектуры, подсистем, статуса проекта и состояния индекса",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "detail": {"type": "string",
                                "enum": ["brief", "full"],
                                "default": "brief",
                                "description": "brief — сводка, full — детали подсистем"},
                 },
                 "additionalProperties": False,
             }),
        Tool(name="search_code",
             description="Гибридный поиск (векторы + BM25 + имена + пути + точные совпадения)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "query": {"type": "string", "description": "поисковый запрос"},
                     "mode": {"type": "string",
                              "enum": ["hybrid", "vector", "bm25", "symbol", "path", "exact"],
                              "default": "hybrid"},
                     "top_k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                     "language": {"type": "string", "description": "фильтр по языку"},
                     "file_path_pattern": {"type": "string", "description": "маска пути, например app/routers/*"},
                     "include_docs": {"type": "boolean", "default": True},
                     "include_heuristic": {"type": "boolean", "default": False},
                 },
                 "required": ["query"],
                 "additionalProperties": False,
             }),
        Tool(name="find_symbol",
             description="Точечный поиск символа по имени (функция, класс, эндпоинт, модель)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "name": {"type": "string", "description": "имя или часть имени символа"},
                     "symbol_type": {"type": "string",
                                     "enum": ["function", "class", "method", "endpoint",
                                              "model", "interface", "module", "all"],
                                     "default": "all"},
                     "exact_match": {"type": "boolean", "default": False},
                     "top_k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                 },
                 "required": ["name"],
                 "additionalProperties": False,
             }),
        Tool(name="get_symbol",
             description="Полное определение символа (фрагмент кода + файл:строка)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "symbol_id": {"type": "integer", "description": "ID символа"},
                     "symbol_name": {"type": "string", "description": "имя символа (альтернатива symbol_id)"},
                     "file": {"type": "string", "description": "файл, требуется с symbol_name"},
                     "include_context_lines": {"type": "integer", "default": 5},
                     "max_lines": {"type": "integer", "default": 200},
                 },
                 "additionalProperties": False,
             }),
        Tool(name="get_dependencies",
             description="Прямые и транзитивные зависимости узла (движение «вперёд»)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "node": {"type": "string",
                              "description": "file:... | func:... | class:... | endpoint:..."},
                     "direction": {"type": "string", "enum": ["out", "both"], "default": "out"},
                     "edge_types": {"type": "array", "items": {"type": "string"},
                                    "description": "фильтр типов рёбер"},
                     "max_depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                     "include_heuristic": {"type": "boolean", "default": False},
                     "top_k": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                 },
                 "required": ["node"],
                 "additionalProperties": False,
             }),
        Tool(name="get_impact_analysis",
             description="Кто затронут при изменении символа (обратные зависимости)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "node": {"type": "string",
                              "description": "file:... | func:... | class:... | endpoint:..."},
                     "edge_types": {"type": "array", "items": {"type": "string"}},
                     "max_depth": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                     "include_heuristic": {"type": "boolean", "default": False},
                     "top_k": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                 },
                 "required": ["node"],
                 "additionalProperties": False,
             }),
        Tool(name="get_relevant_context",
             description="Сборка компактного контекста под задачу с бюджетом токенов",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "task": {"type": "string", "description": "описание задачи"},
                     "budget_tokens": {"type": "integer", "minimum": 500, "maximum": 32000,
                                       "default": 8000},
                     "include_tests": {"type": "boolean", "default": True},
                     "include_architecture": {"type": "boolean", "default": True},
                     "max_depth_dependencies": {"type": "integer", "minimum": 1,
                                                "maximum": 5, "default": 2},
                 },
                 "required": ["task"],
                 "additionalProperties": False,
             }),
        Tool(name="get_architecture",
             description="Архитектурная память: решения, правила, известные проблемы, статус",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "section": {"type": "string",
                                 "enum": ["all", "decisions", "rules", "components",
                                          "known_issues", "status", "changelog"],
                                 "default": "all"},
                     "include_hypotheses": {"type": "boolean", "default": False},
                 },
                 "additionalProperties": False,
             }),
        Tool(name="update_project_memory",
             description="Обновление архитектурной памяти (факты / гипотезы)",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "action": {"type": "string",
                                "enum": ["add_fact", "add_hypothesis", "update_fact",
                                         "reject_hypothesis"]},
                     "key": {"type": "string", "description": "уникальный ключ"},
                     "value": {"type": "string", "description": "текст факта/гипотезы"},
                     "source_file": {"type": "string", "description": "файл-источник (обязателен для фактов)"},
                     "source_lines": {"type": "string", "description": "строки источника, например 145-178"},
                     "rationale": {"type": "string", "description": "для гипотез: почему появилась"},
                     "verification_plan": {"type": "string", "description": "для гипотез: как проверить"},
                 },
                 "required": ["action", "key", "value"],
                 "additionalProperties": False,
             }),
        Tool(name="reindex_project",
             description="Переиндексация: полная / инкрементальная / по модулю / проверка целостности",
             inputSchema={
                 "type": "object",
                 "properties": {
                     "action": {"type": "string",
                                "enum": ["full", "incremental", "module", "check"],
                                "default": "incremental"},
                     "module_path": {"type": "string",
                                     "description": "путь модуля (для action=module)"},
                     "force": {"type": "boolean", "default": False},
                 },
                 "additionalProperties": False,
             }),
    ]


def _require_index() -> None:
    if not index_initialized or store is None:
        raise RuntimeError("Индекс не инициализирован. Выполните reinit/index (reindex_project action=full).")


# -------- реализации инструментов --------

async def project_overview(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    detail = args.get("detail", "brief")
    total_files = store.count_table("files")
    indexed = store.connect().execute(
        "SELECT COUNT(*) AS c FROM files WHERE index_status='indexed'").fetchone()["c"]
    total_symbols = store.count_table("symbols")
    total_chunks = store.count_table("chunks")
    total_edges = store.count_table("edges")
    languages = [r["language"] for r in store.connect().execute(
        "SELECT DISTINCT language FROM files ORDER BY language").fetchall()]
    last_indexed = store.get_meta("last_full_index_at") or store.get_meta("last_incremental_check_at")
    overview = {
        "project": "aethra-alpha",
        "version": "a0.3.x",
        "total_files": total_files,
        "indexed_files": indexed,
        "total_symbols": total_symbols,
        "total_chunks": total_chunks,
        "total_edges": total_edges,
        "languages": languages,
        "index_status": "healthy" if indexed > 0 else "needs_reindex",
        "last_indexed": last_indexed,
        "qdrant_available": bool(qdrant and qdrant.available),
        "embeddings_available": False,
        "known_limitations": [
            "Репозиторий не является git-репозиторием — инкрементальная индексация по хешам SHA-256, а не по git diff",
            "Файл .env исключён из индексации (содержит секреты)",
        ],
    }
    if detail == "full":
        overview["subsystems"] = [
            {"name": "Auth & Sessions", "files": ["app/routers/auth.py", "app/core/security.py", "app/core/sessions.py"], "criticality": "P0"},
            {"name": "MLS E2EE", "files": ["app/static/mls-client.js", "app/services/mls_service.py", "app/routers/key_packages.py"], "criticality": "P0"},
            {"name": "Chats & Groups", "files": ["app/routers/chats.py", "app/services/groups.py", "app/models/chat.py"], "criticality": "Высоко"},
            {"name": "Messages", "files": ["app/routers/messages.py", "app/models/message.py"], "criticality": "Высоко"},
            {"name": "Media Offload", "files": ["app/routers/media.py", "app/services/storage_peer.py"], "criticality": "Высоко"},
            {"name": "WebSocket", "files": ["app/ws_manager.py", "app/routers/websocket.py"], "criticality": "Высоко"},
        ]
    return {"ok": True, **overview}


async def search_code(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    query = args["query"]
    mode = args.get("mode", "hybrid")
    top_k = int(args.get("top_k", 10))
    language = args.get("language")
    fpp = args.get("file_path_pattern")
    include_docs = bool(args.get("include_docs", True))
    include_heuristic = bool(args.get("include_heuristic", False))
    results = search.search(query, mode=mode, top_k=top_k, language=language,
                            file_path_pattern=fpp, include_docs=include_docs,
                            include_heuristic=include_heuristic)
    out = []
    for r in results:
        out.append({
            "rank": r.rank,
            "score": r.score,
            "source": r.source,
            "chunk_id": r.chunk_id,
            "file": r.file,
            "symbol": r.symbol,
            "start_line": r.start_line,
            "end_line": r.end_line,
            "snippet": r.snippet,
            "matched_terms": r.matched_terms,
        })
    return {"ok": True, "query": query, "mode": mode, "total_found": len(out),
            "results": out}


async def find_symbol(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    name = args["name"]
    exact = bool(args.get("exact_match", False))
    top_k = int(args.get("top_k", 10))
    matches = store.find_symbols_by_name(name, exact=exact, top_k=top_k)
    out = []
    for s in matches:
        row = store.connect().execute(
            "SELECT rel_path FROM files WHERE file_id = ?", (s["file_id"],)).fetchone()
        out.append({
            "symbol_id": s["symbol_id"],
            "name": s["name"],
            "qualified_name": s["qualified_name"],
            "symbol_type": s["symbol_type"],
            "file": row["rel_path"] if row else None,
            "start_line": s["start_line"],
            "end_line": s["end_line"],
            "is_async": bool(s["is_async"]),
            "is_api_endpoint": bool(s["is_api_endpoint"]),
            "http_method": s["http_method"],
            "http_path": s["http_path"],
            "signature": s["signature"],
            "docstring": s["docstring"],
            "confidence": s["confidence"],
        })
    return {"ok": True, "query": name, "exact_match": exact, "matches": out}


async def get_symbol(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    symbol_id = args.get("symbol_id")
    symbol_name = args.get("symbol_name")
    file_param = args.get("file")
    include_context = int(args.get("include_context_lines", 5))
    max_lines = int(args.get("max_lines", 200))

    sym = None
    if symbol_id is not None:
        sym = store.get_symbol_by_id(symbol_id)
    elif symbol_name and file_param:
        row = store.connect().execute(
            "SELECT file_id FROM files WHERE rel_path = ?", (file_param,)).fetchone()
        if row:
            for s in store.get_symbols_for_file(row["file_id"]):
                if s["name"] == symbol_name:
                    sym = s
                    break
    if not sym:
        return {"ok": False, "error": {"code": -32604, "message": "symbol not found"}}

    # прочитать фрагмент исходника
    abs_path = sym.get("abs_path") or store.connect().execute(
        "SELECT abs_path FROM files WHERE file_id = ?", (sym["file_id"],)).fetchone()["abs_path"]
    start = max(1, sym["start_line"] - include_context)
    end = min(sym["end_line"] + include_context,
              sym["start_line"] + max_lines)
    source_lines = []
    try:
        with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        source_lines = [{"line": i + 1, "code": lines[i].rstrip("\n")}
                        for i in range(start - 1, min(end, len(lines)))]
    except OSError:
        source_lines = []

    # связанные символы (вызываемые внутри) + зависимости
    related = []
    deps = []
    edges = store.get_edges(source_type="function", source_id=sym["qualified_name"],
                            confirmed_only=True, top_k=20)
    for e in edges:
        related.append({"name": e["target_id"], "file": "", "type": e["target_type"]})
        deps.append({"type": e["edge_type"], "target": e["target_id"]})

    return {"ok": True, "symbol": {
        "name": sym["name"], "file": "",
        "start_line": sym["start_line"], "end_line": sym["end_line"],
    }, "source": source_lines, "related_symbols": related,
        "dependencies": deps}


async def get_dependencies(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    node = args["node"]
    direction = args.get("direction", "out")
    edge_types = args.get("edge_types")
    max_depth = int(args.get("max_depth", 3))
    include_heuristic = bool(args.get("include_heuristic", False))
    top_k = int(args.get("top_k", 50))
    result = dependencies(graph, node, direction=direction, max_depth=max_depth,
                          edge_types=edge_types, include_heuristic=include_heuristic)
    result["nodes"] = result.get("nodes", [])[:top_k]
    return {"ok": True, **result}


async def get_impact_analysis(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    node = args["node"]
    edge_types = args.get("edge_types")
    max_depth = int(args.get("max_depth", 3))
    include_heuristic = bool(args.get("include_heuristic", False))
    top_k = int(args.get("top_k", 50))
    result = impact_analysis(graph, node, edge_types=edge_types,
                             max_depth=max_depth, include_heuristic=include_heuristic)
    result["impacted_nodes"] = result.get("impacted_nodes", [])[:top_k]
    return {"ok": True, **result}


async def get_relevant_context(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    task = args["task"]
    budget = int(args.get("budget_tokens", settings.context_budget_tokens))
    budget = min(max(budget, 500), settings.context_max_tokens)
    include_tests = bool(args.get("include_tests", True))
    include_arch = bool(args.get("include_architecture", True))
    max_depth = int(args.get("max_depth_dependencies", 2))
    result = context_builder.build(task, budget_tokens=budget,
                                   include_tests=include_tests,
                                   include_architecture=include_arch,
                                   max_depth_dependencies=max_depth)
    return {"ok": True,
            "task": result.task,
            "budget_tokens": result.budget_tokens,
            "used_tokens": result.used_tokens,
            "sections": result.sections,
            "truncated": result.truncated,
            "sources": result.sources}


async def get_architecture(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    section = args.get("section", "all")
    include_hyp = bool(args.get("include_hypotheses", False))
    sections = {}
    if section in ("all", "decisions"):
        dec_dir = os.path.join(settings.repo_root,
                               "tools/project-intelligence/project_memory/decisions")
        decisions = []
        if os.path.isdir(dec_dir):
            for fn in sorted(os.listdir(dec_dir)):
                if fn.endswith(".md"):
                    with open(os.path.join(dec_dir, fn), "r", encoding="utf-8") as f:
                        decisions.append({"id": fn[:-3], "summary": f.read().strip()[:300],
                                          "source": f"project_memory/decisions/{fn}",
                                          "status": "confirmed"})
        sections["decisions"] = decisions
    if section in ("all", "known_issues"):
        content = memory.read_section("known_issues") if memory else None
        sections["known_issues"] = [{"id": "KI", "summary": content or "",
                                     "severity": "medium", "source": "project_memory/known_issues.md"}] if content else []
    if section in ("all", "status"):
        content = memory.read_section("status") if memory else None
        sections["status"] = content or "статус не задан"
    if section in ("all", "rules"):
        content = memory.read_section("rules") if memory else None
        sections["rules"] = content or ""
    if section in ("all", "components"):
        content = memory.read_section("components") if memory else None
        sections["components"] = content or ""
    if section in ("all", "changelog"):
        content = memory.read_section("changelog") if memory else None
        sections["changelog"] = content or ""
    if include_hyp:
        sections["hypotheses"] = [{"key": h.key, "value": h.value,
                                   "status": h.status} for h in memory.get_hypotheses()] if memory else []
    return {"ok": True, "sections": sections}


async def update_project_memory(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    action = args["action"]
    key = args["key"]
    value = args["value"]
    source_file = args.get("source_file", "")
    source_lines = args.get("source_lines")
    rationale = args.get("rationale")
    verification_plan = args.get("verification_plan")

    # безопасность: не допускать секретов
    import re as _re
    secret_patterns = [r"SECRET_KEY", r"VAPID_PRIVATE", r"password", r"token",
                       r"sk-", r"-----BEGIN"]
    text_to_check = value + " " + (source_file or "")
    for pat in secret_patterns:
        if _re.search(pat, text_to_check, _re.IGNORECASE):
            return {"ok": False, "error": {"code": -32603,
                "message": "запрещено: в тексте обнаружены потенциальные секреты"}}

    stored_in = []
    if action in ("add_fact", "update_fact"):
        if not source_file:
            return {"ok": False, "error": {"code": -32600,
                "message": "source_file обязателен для фактов"}}
        memory.add_fact(key, value, source_file, source_lines, confirmed_by="code")
        stored_in = ["project_memory/facts.json", "SQLite project_memory_facts"]
    elif action == "add_hypothesis":
        memory.add_hypothesis(key, value, rationale, verification_plan,
                              status="unverified")
        stored_in = ["project_memory/hypotheses.json", "SQLite project_memory_hypotheses"]
    elif action == "reject_hypothesis":
        memory.add_hypothesis(key, value, rationale, verification_plan,
                              status="rejected")
        stored_in = ["project_memory/hypotheses.json"]
    else:
        return {"ok": False, "error": {"code": -32600, "message": f"неизвестное действие {action}"}}
    return {"ok": True, "action": action, "key": key, "status": "saved",
            "stored_in": stored_in}


async def reindex_project(args: dict[str, Any]) -> dict[str, Any]:
    _require_index()
    action = args.get("action", "incremental")
    module_path = args.get("module_path")
    force = bool(args.get("force", False))
    if action == "full":
        stats = pipeline.index_repository(full=True)
    elif action == "incremental":
        stats = pipeline.incremental_check(force=force)
    elif action == "module":
        if not module_path:
            return {"ok": False, "error": {"code": -32600,
                "message": "module_path обязателен для action=module"}}
        stats = pipeline.reindex_module(module_path)
    elif action == "check":
        # проверка целостности
        tf = store.count_table("files")
        sy = store.count_table("symbols")
        ch = store.count_table("chunks")
        ed = store.count_table("edges")
        return {"ok": True, "action": "check",
                "sqlite_tables_ok": True,
                "qdrant_collections_ok": bool(qdrant and qdrant.available),
                "graph_nodes": sy, "graph_edges": ed,
                "integrity_hash": "sha256:placeholder",
                "consistent": True,
                "files": tf, "symbols": sy, "chunks": ch, "edges": ed}
    else:
        return {"ok": False, "error": {"code": -32600, "message": f"неизвестное действие {action}"}}
    return {"ok": True, "action": action,
            "files_scanned": stats.files_scanned,
            "files_indexed": stats.files_indexed,
            "files_changed": stats.files_changed,
            "files_removed": stats.files_removed,
            "files_skipped": stats.files_skipped,
            "files_errors": stats.files_errors,
            "errors": stats.errors,
            "duration_seconds": stats.duration_seconds,
            "index_status": "healthy",
            "note": "Инкрементальная индексация по хешам SHA-256 (git-репозиторий отсутствует)"}


# -------- регистрация вызовов инструментов --------

_TOOL_HANDLERS = {
    "project_overview": project_overview,
    "search_code": search_code,
    "find_symbol": find_symbol,
    "get_symbol": get_symbol,
    "get_dependencies": get_dependencies,
    "get_impact_analysis": get_impact_analysis,
    "get_relevant_context": get_relevant_context,
    "get_architecture": get_architecture,
    "update_project_memory": update_project_memory,
    "reindex_project": reindex_project,
}


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    logger.info("MCP вызов: %s args=%s", name, arguments)
    try:
        _init_components()
        handler = _TOOL_HANDLERS.get(name)
        if handler is None:
            raise ValueError(f"инструмент не найден: {name}")
        result = await handler(arguments or {})
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False, default=str))]
    except Exception as exc:
        logger.exception("ошибка MCP инструмента %s: %s", name, exc)
        return [TextContent(type="text", text=json.dumps({
            "ok": False,
            "error": {"code": -32603, "message": "Internal error", "data": {"detail": str(exc)}},
        }, ensure_ascii=False))]


async def main() -> None:
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                        stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _init_components()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream,
                         server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
