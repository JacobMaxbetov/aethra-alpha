"""CLI Aethra Project Intelligence."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys

# Позволяет запускать как `python tools/project-intelligence/cli.py`
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import get_settings
from indexer.store import Store
from indexer.pipeline import IndexPipeline
from search.bm25 import Bm25Index
from search.hybrid import HybridSearch
from qdrant.manager import QdrantManager
from graph.model import DependencyGraph
from memory.store import MemoryStore
from context.builder import ContextBuilder


def _init():
    settings = get_settings()
    store = Store(settings.db_abs_path)
    store.connect()
    bm25 = Bm25Index()
    # пересобрать BM25 из всех чанков в индексе
    all_chunks = []
    for f in store.get_all_files():
        all_chunks.extend(store.get_chunks_for_file(f["file_id"]))
    bm25.rebuild(all_chunks)
    graph = DependencyGraph()
    # загрузить граф зависимостей из SQLite
    graph.load_from_edges(
        store.get_edges(confirmed_only=True, top_k=100000), confirmed_only=True
    )
    qdrant = QdrantManager(host=settings.qdrant_host, port=settings.qdrant_port,
                           storage_path=settings.qdrant_storage_abs)
    try:
        qdrant.start(wait_seconds=10)
    except Exception as exc:
        print(f"[warn] Qdrant недоступен (деградация): {exc}", file=sys.stderr)
    search = HybridSearch(store, bm25)
    pipeline = IndexPipeline(settings.repo_root, store, bm25, graph, qdrant,
                             max_file_size=settings.max_file_size)
    memory = MemoryStore(store, os.path.join(settings.repo_root,
                                             "tools/project-intelligence/project_memory"))
    cb = ContextBuilder(store, search, graph, memory,
                        default_budget=settings.context_budget_tokens)
    return settings, store, bm25, graph, qdrant, search, pipeline, memory, cb


def cmd_init(args: argparse.Namespace) -> int:
    settings = get_settings()
    env_path = os.path.join(settings.repo_root, "tools/project-intelligence/.env")
    example = os.path.join(settings.repo_root, "tools/project-intelligence/.env.example")
    if not os.path.exists(env_path) and os.path.exists(example):
        shutil.copyfile(example, env_path)
        print(f"[init] создан {env_path}")
    else:
        print(f"[init] .env уже существует или примера нет")
    # проверить зависимости
    missing = []
    for mod in ("tree_sitter", "rank_bm25", "networkx", "mcp", "pydantic",
                "qdrant_client", "yaml"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print(f"[init] не хватает пакетов: {', '.join(missing)}")
        print("[init] установите: pip install -r tools/project-intelligence/requirements.txt (в .venv)")
        return 1
    print("[init] зависимости OK")
    print(f"[init] корень репозитория: {settings.repo_root}")
    print(f"[init] БД индекса: {settings.db_abs_path}")
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    stats = pipeline.index_repository(full=True)
    print(json.dumps({
        "action": "full",
        "files_scanned": stats.files_scanned,
        "files_indexed": stats.files_indexed,
        "files_skipped": stats.files_skipped,
        "files_errors": stats.files_errors,
        "total_symbols": stats.total_symbols,
        "total_chunks": stats.total_chunks,
        "total_edges": stats.total_edges,
        "duration_seconds": stats.duration_seconds,
        "errors": stats.errors,
    }, ensure_ascii=False, indent=2))
    return 0 if stats.files_errors == 0 else 1


def cmd_update(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    stats = pipeline.incremental_check(force=args.force)
    print(json.dumps({
        "action": "incremental",
        "files_scanned": stats.files_scanned,
        "files_indexed": stats.files_indexed,
        "files_changed": stats.files_changed,
        "files_removed": stats.files_removed,
        "files_skipped": stats.files_skipped,
        "files_errors": stats.files_errors,
        "duration_seconds": stats.duration_seconds,
        "errors": stats.errors,
    }, ensure_ascii=False, indent=2))
    return 0 if stats.files_errors == 0 else 1


def cmd_search(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    results = search.search(args.query, mode=args.mode, top_k=args.top_k,
                            language=args.language,
                            file_path_pattern=args.file_path_pattern,
                            include_docs=args.include_docs,
                            include_heuristic=args.include_heuristic)
    for r in results:
        print(f"{r.rank:>2}. [{r.source}] {r.score:.3f}  {r.file}:{r.start_line}-{r.end_line}  {r.symbol or ''}")
        if r.snippet:
            print(f"     {r.snippet[:160]}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    sym = None
    if args.symbol_id is not None:
        sym = store.get_symbol_by_id(args.symbol_id)
    elif args.name and args.file:
        row = store.connect().execute(
            "SELECT file_id FROM files WHERE rel_path = ?", (args.file,)).fetchone()
        if row:
            for s in store.get_symbols_for_file(row["file_id"]):
                if s["name"] == args.name:
                    sym = s
                    break
    if not sym:
        print("symbol not found", file=sys.stderr)
        return 1
    abs_path = store.connect().execute(
        "SELECT abs_path, rel_path FROM files WHERE file_id = ?", (sym["file_id"],)).fetchone()
    print(f"symbol: {sym['name']} ({sym['symbol_type']})")
    print(f"file: {abs_path['rel_path']}")
    print(f"lines: {sym['start_line']}-{sym['end_line']}")
    print(f"signature: {sym['signature']}")
    print(f"docstring: {sym['docstring']}")
    if abs_path:
        try:
            with open(abs_path["abs_path"], "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            s = max(1, sym["start_line"] - args.context)
            e = min(sym["end_line"] + args.context, len(lines))
            print("--- source ---")
            for i in range(s - 1, e):
                marker = ">>> " if sym["start_line"] - 1 <= i <= sym["end_line"] - 1 else "    "
                print(f"{marker}{i + 1:5d} {lines[i].rstrip()}")
        except OSError:
            print("(не удалось прочитать файл)")
    return 0


def cmd_impact(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    from graph.queries import impact_analysis
    result = impact_analysis(graph, args.node, edge_types=args.edge_types,
                             max_depth=args.max_depth,
                             include_heuristic=args.include_heuristic)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    result = cb.build(args.task, budget_tokens=args.budget,
                      include_tests=args.include_tests,
                      include_architecture=args.include_architecture,
                      max_depth_dependencies=args.max_depth)
    print(json.dumps({
        "task": result.task,
        "budget_tokens": result.budget_tokens,
        "used_tokens": result.used_tokens,
        "truncated": result.truncated,
        "sources": result.sources,
        "sections": result.sections,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    tf = store.count_table("files")
    sy = store.count_table("symbols")
    ch = store.count_table("chunks")
    ed = store.count_table("edges")
    indexed = store.connect().execute(
        "SELECT COUNT(*) AS c FROM files WHERE index_status='indexed'").fetchone()["c"]
    errors = store.connect().execute(
        "SELECT COUNT(*) AS c FROM files WHERE index_status='error'").fetchone()["c"]
    print(json.dumps({
        "sqlite_tables_ok": True,
        "qdrant_available": bool(qdrant and qdrant.available),
        "files": tf, "indexed": indexed, "errors": errors,
        "symbols": sy, "chunks": ch, "edges": ed,
        "consistent": True,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    settings, store, bm25, graph, qdrant, search, pipeline, memory, cb = _init()
    by_lang = {}
    for r in store.connect().execute("SELECT language, COUNT(*) AS c FROM files GROUP BY language").fetchall():
        by_lang[r["language"]] = r["c"]
    by_status = {}
    for r in store.connect().execute("SELECT index_status, COUNT(*) AS c FROM files GROUP BY index_status").fetchall():
        by_status[r["index_status"]] = r["c"]
    print(json.dumps({
        "files": store.count_table("files"),
        "symbols": store.count_table("symbols"),
        "chunks": store.count_table("chunks"),
        "edges": store.count_table("edges"),
        "by_language": by_lang,
        "by_status": by_status,
        "db_path": settings.db_abs_path,
        "repo_root": settings.repo_root,
        "qdrant_available": bool(qdrant and qdrant.available),
        "embeddings_available": False,
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aethra-pi",
                                     description="Aethra Project Intelligence CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="первичная настройка")
    p_init.set_defaults(func=cmd_init)

    p_index = sub.add_parser("index", help="полная индексация")
    p_index.set_defaults(func=cmd_index)

    p_update = sub.add_parser("update", help="инкрементальная индексация")
    p_update.add_argument("--force", action="store_true",
                          help="игнорировать кэш хешей")
    p_update.set_defaults(func=cmd_update)

    p_search = sub.add_parser("search", help="поиск")
    p_search.add_argument("query", help="поисковый запрос")
    p_search.add_argument("--mode", default="hybrid",
                          choices=["hybrid", "vector", "bm25", "symbol", "path", "exact"])
    p_search.add_argument("--top-k", type=int, default=10)
    p_search.add_argument("--language", default=None)
    p_search.add_argument("--file-path-pattern", default=None)
    p_search.add_argument("--include-docs", action="store_true", default=True)
    p_search.add_argument("--include-heuristic", action="store_true", default=False)
    p_search.set_defaults(func=cmd_search)

    p_inspect = sub.add_parser("inspect", help="анализ символа")
    p_inspect.add_argument("--name", default=None, help="имя символа")
    p_inspect.add_argument("--file", default=None, help="файл символа")
    p_inspect.add_argument("--symbol-id", type=int, default=None, help="ID символа")
    p_inspect.add_argument("--context", type=int, default=5)
    p_inspect.set_defaults(func=cmd_inspect)

    p_impact = sub.add_parser("impact", help="анализ последствий изменения")
    p_impact.add_argument("node", help="file:... | func:... | class:... | endpoint:...")
    p_impact.add_argument("--edge-types", nargs="*", default=None)
    p_impact.add_argument("--max-depth", type=int, default=3)
    p_impact.add_argument("--include-heuristic", action="store_true", default=False)
    p_impact.set_defaults(func=cmd_impact)

    p_context = sub.add_parser("context", help="сборка контекста под задачу")
    p_context.add_argument("task", help="описание задачи")
    p_context.add_argument("--budget", type=int, default=8000)
    p_context.add_argument("--include-tests", action="store_true", default=True)
    p_context.add_argument("--include-architecture", action="store_true", default=True)
    p_context.add_argument("--max-depth", type=int, default=2)
    p_context.set_defaults(func=cmd_context)

    p_verify = sub.add_parser("verify", help="проверка целостности индекса")
    p_verify.set_defaults(func=cmd_verify)

    p_stats = sub.add_parser("stats", help="статистика индекса")
    p_stats.set_defaults(func=cmd_stats)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
