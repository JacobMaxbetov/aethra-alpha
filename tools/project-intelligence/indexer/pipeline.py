"""Конвейер индексации: обход файлов, парсинг, запись в SQLite, Qdrant и BM25.

Поддерживает полную и инкрементальную индексацию по хешам SHA-256
(репозиторий не является git-репозиторием, см. ARCHITECTURE.md §7 T1).
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .hashing import (compute_sha256, file_stats, is_binary,
                               read_file_bytes)
from .registry import detect_language, parse_file
from .store import Store
from qdrant.manager import QdrantManager
from search.bm25 import Bm25Index
from search.embeddings import available as embeddings_available, embed
from graph.model import DependencyGraph


@dataclass
class FileResult:
    rel_path: str
    language: str
    status: str  # indexed | skipped | error | excluded
    symbols: int = 0
    chunks: int = 0
    edges: int = 0
    error: Optional[str] = None


@dataclass
class PipelineStats:
    files_scanned: int = 0
    files_indexed: int = 0
    files_changed: int = 0
    files_removed: int = 0
    files_skipped: int = 0
    files_errors: int = 0
    total_symbols: int = 0
    total_chunks: int = 0
    total_edges: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _edge_type(et: str) -> str:
    allowed = {"imports", "calls", "uses_model", "exposes_endpoint",
               "frontend_calls", "ws_event", "migration_creates",
               "config_controls", "references_doc", "implements",
               "security_boundary", "references", "exports"}
    return et if et in allowed else "references"


class IndexPipeline:
    def __init__(self, repo_root: str, store: Store,
                 bm25: Bm25Index, graph: DependencyGraph,
                 qdrant: Optional[QdrantManager] = None,
                 max_file_size: int = 2 * 1024 * 1024) -> None:
        self.repo_root = repo_root
        self.store = store
        self.bm25 = bm25
        self.graph = graph
        self.qdrant = qdrant
        self.max_file_size = max_file_size

    # ---------------- основные сценарии ----------------

    def index_repository(self, include_paths: Optional[list[str]] = None,
                         full: bool = False) -> PipelineStats:
        """Полная индексация репозитория."""
        start = time.time()
        stats = PipelineStats()
        all_files = self._discover_files(include_paths)
        stats.files_scanned = len(all_files)

        for rel_path in all_files:
            res = self._index_single(rel_path, force=full)
            if res.status == "indexed":
                stats.files_indexed += 1
            elif res.status == "skipped":
                stats.files_skipped += 1
            elif res.status == "error":
                stats.files_errors += 1
            stats.total_symbols += res.symbols
            stats.total_chunks += res.chunks
            stats.total_edges += res.edges
            if res.error:
                stats.errors.append(f"{res.rel_path}: {res.error}")

        self._rebuild_search_indexes()
        stats.duration_seconds = round(time.time() - start, 2)
        self.store.set_meta("last_full_index_at", _now())
        self.store.set_meta("total_files", str(stats.files_scanned))
        self.store.set_meta("total_symbols", str(stats.total_symbols))
        self.store.set_meta("total_chunks", str(stats.total_chunks))
        self.store.set_meta("total_edges", str(stats.total_edges))
        return stats

    def incremental_check(self, include_paths: Optional[list[str]] = None,
                          force: bool = False) -> PipelineStats:
        """Инкрементальная проверка по хешам SHA-256."""
        start = time.time()
        stats = PipelineStats()
        all_files = self._discover_files(include_paths)
        stats.files_scanned = len(all_files)

        current_rel = set(all_files)
        known = {f["rel_path"] for f in self.store.get_all_files()}

        for rel in sorted(known - current_rel):
            self._remove_file(rel)
            stats.files_removed += 1

        for rel_path in all_files:
            res = self._index_single(rel_path, force=force)
            if res.status == "indexed":
                stats.files_changed += 1
                stats.files_indexed += 1
            elif res.status == "skipped":
                stats.files_skipped += 1
            elif res.status == "error":
                stats.files_errors += 1
                stats.errors.append(f"{res.rel_path}: {res.error}")
            stats.total_symbols += res.symbols
            stats.total_chunks += res.chunks
            stats.total_edges += res.edges

        self._rebuild_search_indexes()
        stats.duration_seconds = round(time.time() - start, 2)
        self.store.set_meta("last_incremental_check_at", _now())
        return stats

    def reindex_module(self, module_path: str) -> PipelineStats:
        """Переиндексация отдельного модуля (путь относительно repo_root)."""
        return self.index_repository(include_paths=[module_path], full=True)

    # ---------------- однофайловая индексация ----------------

    def _index_single(self, rel_path: str, force: bool = False) -> FileResult:
        abs_path = os.path.join(self.repo_root, rel_path)
        if not os.path.isfile(abs_path):
            return FileResult(rel_path=rel_path, language="unknown",
                              status="skipped")

        language = detect_language(rel_path)
        if language is None:
            return FileResult(rel_path=rel_path, language="unknown",
                              status="skipped")

        try:
            binary = is_binary(abs_path)
        except OSError:
            return FileResult(rel_path=rel_path, language=language,
                              status="skipped")

        size = os.path.getsize(abs_path)
        if size > self.max_file_size:
            return FileResult(rel_path=rel_path, language=language,
                              status="skipped")

        stats = file_stats(abs_path)

        try:
            sha = compute_sha256(abs_path)
        except OSError as exc:
            return FileResult(rel_path=rel_path, language=language,
                              status="error", error=str(exc))

        existing = self.store.get_file_by_rel_path(rel_path)
        if not force and existing and existing.get("sha256") == sha:
            return FileResult(rel_path=rel_path, language=language,
                              status="skipped")

        try:
            content = read_file_bytes(abs_path, max_size=self.max_file_size)
            if binary:
                text_content = ""
            else:
                text_content = content.decode("utf-8", errors="replace")
        except (OSError, ValueError) as exc:
            return FileResult(rel_path=rel_path, language=language,
                              status="error", error=str(exc))

        line_count = text_content.count("\n") + 1 if text_content else 0

        if existing:
            file_id = existing["file_id"]
            self.store.delete_symbols_for_file(file_id)
            self.store.delete_chunks_for_file(file_id)
            self.store.delete_edges_for_file(file_id)
            if self.qdrant and self.qdrant.available:
                self.qdrant.delete_points_by_file("code_chunks", file_id)
        else:
            file_id = None

        status = "indexed"
        file_id = self.store.upsert_file(
            rel_path=rel_path, abs_path=abs_path, language=language,
            size_bytes=size, line_count=line_count, sha256=sha,
            mtime_ns=stats.mtime_ns, is_binary=1 if binary else 0,
            index_status=status,
        )
        self.store.upsert_file_hash(rel_path, sha, stats.mtime_ns, status)

        result = FileResult(rel_path=rel_path, language=language,
                            status="indexed")
        if not binary and text_content:
            try:
                parsed = parse_file(abs_path, rel_path, text_content, language)
            except Exception as exc:
                parsed = None
                result.status = "error"
                result.error = str(exc)
                self.store.set_indexed(file_id, status="error", error=str(exc))

            if parsed and result.status != "error":
                parent_symbol_id_map: dict[str, int] = {}
                for sym in parsed.symbols:
                    pid = None
                    if sym.parent_symbol_id:
                        pid = parent_symbol_id_map.get(sym.parent_symbol_id)
                    sid = self.store.insert_symbol(
                        file_id=file_id, symbol_type=sym.symbol_type,
                        name=sym.name, qualified_name=sym.qualified_name,
                        signature=sym.signature, docstring=sym.docstring,
                        start_line=sym.start_line, end_line=sym.end_line,
                        column_start=sym.column_start,
                        column_end=sym.column_end,
                        is_async=1 if sym.is_async else 0,
                        is_decorated=1 if sym.is_decorated else 0,
                        decorators=",".join(sym.decorators),
                        parent_symbol_id=pid, language=sym.language,
                        is_api_endpoint=1 if sym.is_api_endpoint else 0,
                        http_method=sym.http_method,
                        http_path=sym.http_path, confidence=sym.confidence,
                    )
                    parent_symbol_id_map[sym.qualified_name] = sid
                    result.symbols += 1

                # --- рёбра uses_model (функция использует ORM-модель) ---
                class_names = {
                    s.name: s.qualified_name
                    for s in parsed.symbols
                    if s.symbol_type == "class"
                }
                # известные модели Aethra (по имени класса)
                known_models = {
                    "User", "Chat", "Message", "MediaFile", "Session", "Recovery",
                    "Block", "PushSubscription", "Reaction", "ChatKick", "QrLogin",
                    "KeyPackage", "HistoryKeyEnvelope", "ChannelKey",
                }
                all_models = dict(class_names)
                for m in known_models:
                    all_models.setdefault(m, m)
                # المحتوى чанков функций, ключевой по qualified_name
                func_chunks: dict[str, str] = {}
                for ch in parsed.chunks:
                    if ch.symbol_name and ch.chunk_type in ("function", "method"):
                        func_chunks[ch.symbol_name] = ch.content
                import re as _re
                for sym in parsed.symbols:
                    if sym.symbol_type not in ("function", "method"):
                        continue
                    content = func_chunks.get(sym.name, "")
                    for mname, mqual in all_models.items():
                        if _re.search(r"\b" + _re.escape(mname) + r"\b", content):
                            self.store.insert_edge(
                                source_type="function", source_id=sym.qualified_name,
                                target_type="model", target_id=mname,
                                edge_type="uses_model",
                                confidence=0.8, confirmed=True,
                                file_id=file_id, line_number=sym.start_line,
                            )
                            result.edges += 1

                points = []
                for ch in parsed.chunks:
                    content_sha = self._sha(ch.content)
                    tokens = max(1, len(ch.content) // 4)
                    cid = self.store.insert_chunk(
                        file_id=file_id, symbol_id=None,
                        chunk_type=ch.chunk_type, content=ch.content,
                        content_sha256=content_sha, start_line=ch.start_line,
                        end_line=ch.end_line, token_count=tokens,
                    )
                    self.bm25.add({
                        "chunk_id": cid, "content": ch.content,
                        "symbol_name": ch.symbol_name,
                        "start_line": ch.start_line, "end_line": ch.end_line,
                    })
                    result.chunks += 1

                    if embeddings_available() and self.qdrant and self.qdrant.available:
                        vecs = embed([ch.content])
                        if vecs:
                            points.append({
                                "id": cid,
                                "vector": vecs[0],
                                "payload": {
                                    "chunk_id": cid, "file_id": file_id,
                                    "symbol_id": None,
                                    "rel_path": rel_path, "language": language,
                                    "chunk_type": ch.chunk_type,
                                    "start_line": ch.start_line,
                                    "end_line": ch.end_line,
                                    "content_sha256": content_sha,
                                    "symbol_name": ch.symbol_name,
                                },
                            })
                if points:
                    self.qdrant.upsert_points("code_chunks", points)

                for ed in parsed.edges:
                    self.store.insert_edge(
                        source_type=ed.source_type, source_id=ed.source_id,
                        target_type=ed.target_type, target_id=ed.target_id,
                        edge_type=_edge_type(ed.edge_type),
                        confidence=ed.confidence, confirmed=ed.confirmed,
                        file_id=file_id, line_number=ed.line_number,
                    )
                    result.edges += 1

                self.store.set_indexed(file_id, status="indexed")
        else:
            self.store.set_indexed(file_id, status="indexed")

        return result

    # ---------------- удаление ----------------

    def _remove_file(self, rel_path: str) -> None:
        existing = self.store.get_file_by_rel_path(rel_path)
        if not existing:
            return
        file_id = existing["file_id"]
        self.store.delete_symbols_for_file(file_id)
        self.store.delete_chunks_for_file(file_id)
        self.store.delete_edges_for_file(file_id)
        if self.qdrant and self.qdrant.available:
            self.qdrant.delete_points_by_file("code_chunks", file_id)
        self.store.delete_file_hash(rel_path)
        conn = self.store.connect()
        conn.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
        conn.commit()

    # ---------------- пересборка вспомогательных индексов ----------------

    def _rebuild_search_indexes(self) -> None:
        all_chunks = []
        for f in self.store.get_all_files():
            for c in self.store.get_chunks_for_file(f["file_id"]):
                all_chunks.append(c)
        self.bm25.rebuild(all_chunks)
        edges = self.store.get_edges(confirmed_only=True, top_k=100000)
        self.graph.load_from_edges(edges, confirmed_only=True)

    # ---------------- обнаружение файлов ----------------

    EXCLUDE_PATTERNS = (
        ".env", ".env.example", ".env.storage.",
        "__pycache__", ".pytest_cache", ".ruff_cache",
        ".git", "node_modules", ".venv",
        "app/static/vendor/",
        "app/data/media/",
        "app/static/avatars/",
        "CHANGES-TXTs/",
    )
    EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".wasm.d.ts", ".wasm.js", ".wasm.bg.wasm.d.ts")

    def _is_excluded(self, rel_path: str) -> bool:
        p = rel_path.replace("\\", "/")
        # wasm бинарник — только метаданные, парсим отдельно; исключаем из текстового обхода
        if p.endswith(".wasm"):
            return False  # индексируем как wasm_metadata (метаданные)
        for pat in self.EXCLUDE_PATTERNS:
            if pat in p:
                return True
        for suf in self.EXCLUDE_SUFFIXES:
            if p.endswith(suf):
                return True
        # точный файл .env в корне
        if p == ".env" or p.startswith(".env."):
            return True
        return False

    def _discover_files(self, include_paths: Optional[list[str]]) -> list[str]:
        found = []
        for root, dirs, files in os.walk(self.repo_root):
            dirs[:] = [d for d in dirs if d not in (
                "__pycache__", ".pytest_cache", ".ruff_cache", ".git",
                "node_modules", ".venv",
            )]
            for name in files:
                abs_path = os.path.join(root, name)
                rel_path = os.path.relpath(abs_path, self.repo_root)
                if self._is_excluded(rel_path):
                    continue
                if include_paths:
                    if not any(rel_path == p or rel_path.startswith(p + os.sep)
                               or rel_path.startswith(p.replace(os.sep, "/") + "/")
                               for p in include_paths):
                        continue
                found.append(rel_path)
        return sorted(found)

    def _sha(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
