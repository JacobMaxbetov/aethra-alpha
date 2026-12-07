"""Слой доступа к SQLite метаиндексу (index_store.db).

Все таблицы по модели DATA_MODEL.md. WAL-режим. Каскадное удаление при
переиндексации файла.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS files (
    file_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path          TEXT NOT NULL UNIQUE,
    abs_path          TEXT NOT NULL,
    language          TEXT NOT NULL,
    mime_type         TEXT,
    size_bytes        INTEGER NOT NULL,
    line_count        INTEGER,
    sha256            TEXT NOT NULL,
    mtime_ns          INTEGER,
    is_binary         INTEGER NOT NULL DEFAULT 0,
    is_excluded       INTEGER NOT NULL DEFAULT 0,
    index_status      TEXT NOT NULL DEFAULT 'pending',
    index_error       TEXT,
    indexed_at        TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_files_sha256 ON files(sha256);
CREATE INDEX IF NOT EXISTS idx_files_language ON files(language);
CREATE INDEX IF NOT EXISTS idx_files_status ON files(index_status);

CREATE TABLE IF NOT EXISTS symbols (
    symbol_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id           INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    symbol_type       TEXT NOT NULL,
    name              TEXT NOT NULL,
    qualified_name    TEXT,
    signature         TEXT,
    docstring         TEXT,
    start_line        INTEGER NOT NULL,
    end_line          INTEGER NOT NULL,
    column_start      INTEGER,
    column_end        INTEGER,
    is_async          INTEGER DEFAULT 0,
    is_decorated      INTEGER DEFAULT 0,
    decorators        TEXT,
    parent_symbol_id  INTEGER REFERENCES symbols(symbol_id) ON DELETE CASCADE,
    language          TEXT NOT NULL,
    is_api_endpoint   INTEGER DEFAULT 0,
    http_method       TEXT,
    http_path         TEXT,
    confidence        REAL NOT NULL DEFAULT 1.0,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_id);
CREATE INDEX IF NOT EXISTS idx_symbols_type ON symbols(symbol_type);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_qualified ON symbols(qualified_name);
CREATE INDEX IF NOT EXISTS idx_symbols_parent ON symbols(parent_symbol_id);
CREATE INDEX IF NOT EXISTS idx_symbols_endpoint ON symbols(is_api_endpoint, http_method, http_path);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id           INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    symbol_id         INTEGER REFERENCES symbols(symbol_id) ON DELETE SET NULL,
    chunk_type        TEXT NOT NULL,
    content           TEXT NOT NULL,
    content_sha256    TEXT NOT NULL,
    start_line        INTEGER NOT NULL,
    end_line          INTEGER NOT NULL,
    token_count       INTEGER,
    embedding_id      TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_id);
CREATE INDEX IF NOT EXISTS idx_chunks_symbol ON chunks(symbol_id);
CREATE INDEX IF NOT EXISTS idx_chunks_type ON chunks(chunk_type);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding ON chunks(embedding_id);

CREATE TABLE IF NOT EXISTS edges (
    edge_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type       TEXT NOT NULL,
    source_id         TEXT NOT NULL,
    target_type       TEXT NOT NULL,
    target_id         TEXT NOT NULL,
    edge_type         TEXT NOT NULL,
    confidence        REAL NOT NULL DEFAULT 1.0,
    confirmed         INTEGER NOT NULL DEFAULT 1,
    file_id           INTEGER REFERENCES files(file_id) ON DELETE CASCADE,
    line_number       INTEGER,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_edges_type ON edges(edge_type);
CREATE INDEX IF NOT EXISTS idx_edges_confirmed ON edges(confirmed);
CREATE INDEX IF NOT EXISTS idx_edges_file ON edges(file_id);

CREATE TABLE IF NOT EXISTS file_hashes (
    rel_path          TEXT PRIMARY KEY,
    sha256            TEXT NOT NULL,
    mtime_ns          INTEGER,
    indexed_at        TEXT NOT NULL,
    index_status      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_memory_facts (
    fact_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    key               TEXT NOT NULL UNIQUE,
    value             TEXT NOT NULL,
    source_file       TEXT NOT NULL,
    source_lines      TEXT,
    confirmed_by      TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_key ON project_memory_facts(key);

CREATE TABLE IF NOT EXISTS project_memory_hypotheses (
    hypothesis_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    key               TEXT NOT NULL UNIQUE,
    value             TEXT NOT NULL,
    rationale         TEXT,
    verification_plan TEXT,
    status            TEXT NOT NULL DEFAULT 'unverified',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hypotheses_status ON project_memory_hypotheses(status);

CREATE TABLE IF NOT EXISTS index_meta (
    key               TEXT PRIMARY KEY,
    value             TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
"""

INSERT_FILE = """
INSERT INTO files (rel_path, abs_path, language, mime_type, size_bytes, line_count,
                   sha256, mtime_ns, is_binary, is_excluded, index_status,
                   index_error, indexed_at, created_at, updated_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

UPDATE_FILE = """
UPDATE files SET abs_path=?, language=?, mime_type=?, size_bytes=?, line_count=?,
    sha256=?, mtime_ns=?, is_binary=?, is_excluded=?, index_status=?,
    index_error=?, indexed_at=?, updated_at=?
WHERE rel_path=?
"""

DELETE_FILE_AND_DEPENDENTS = "DELETE FROM files WHERE rel_path = ?"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    """Обёртка над SQLite с удобными методами для индексатора."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @contextmanager
    def transaction(self):
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    # ---------------- files ----------------

    def upsert_file(self, rel_path: str, abs_path: str, language: str,
                    size_bytes: int, line_count: Optional[int], sha256: str,
                    mtime_ns: Optional[int], is_binary: int,
                    index_status: str, index_error: Optional[str] = None) -> int:
        conn = self.connect()
        now = _now()
        row = conn.execute("SELECT file_id FROM files WHERE rel_path = ?", (rel_path,)).fetchone()
        if row:
            file_id = row["file_id"]
            conn.execute(UPDATE_FILE, (
                abs_path, language, None, size_bytes, line_count,
                sha256, mtime_ns, is_binary, 0, index_status,
                index_error, now, now, rel_path,
            ))
        else:
            conn.execute(INSERT_FILE, (
                rel_path, abs_path, language, None, size_bytes, line_count,
                sha256, mtime_ns, is_binary, 0, index_status,
                index_error, now, now, now,
            ))
            file_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.commit()
        return file_id

    def set_indexed(self, file_id: int, status: str = "indexed",
                    error: Optional[str] = None) -> None:
        conn = self.connect()
        conn.execute(
            "UPDATE files SET index_status=?, index_error=?, indexed_at=?, updated_at=? WHERE file_id=?",
            (status, error, _now(), _now(), file_id),
        )
        conn.commit()

    def get_file_by_rel_path(self, rel_path: str) -> Optional[dict]:
        conn = self.connect()
        row = conn.execute("SELECT * FROM files WHERE rel_path = ?", (rel_path,)).fetchone()
        return dict(row) if row else None

    def get_all_files(self) -> list[dict]:
        conn = self.connect()
        rows = conn.execute("SELECT * FROM files ORDER BY rel_path").fetchall()
        return [dict(r) for r in rows]

    def get_file_hash(self, rel_path: str) -> Optional[dict]:
        conn = self.connect()
        row = conn.execute("SELECT * FROM file_hashes WHERE rel_path = ?", (rel_path,)).fetchone()
        return dict(row) if row else None

    def upsert_file_hash(self, rel_path: str, sha256: str,
                         mtime_ns: Optional[int], status: str) -> None:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO file_hashes (rel_path, sha256, mtime_ns, indexed_at, index_status)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(rel_path) DO UPDATE SET sha256=excluded.sha256,
                   mtime_ns=excluded.mtime_ns, indexed_at=excluded.indexed_at,
                   index_status=excluded.index_status""",
            (rel_path, sha256, mtime_ns, now, status),
        )
        conn.commit()

    def delete_file_hash(self, rel_path: str) -> None:
        conn = self.connect()
        conn.execute("DELETE FROM file_hashes WHERE rel_path = ?", (rel_path,))
        conn.commit()

    # ---------------- symbols ----------------

    def delete_symbols_for_file(self, file_id: int) -> None:
        conn = self.connect()
        conn.execute("DELETE FROM symbols WHERE file_id = ?", (file_id,))
        conn.commit()

    def insert_symbol(self, file_id: int, symbol_type: str, name: str,
                      qualified_name: str, signature: Optional[str],
                      docstring: Optional[str], start_line: int, end_line: int,
                      column_start: Optional[int], column_end: Optional[int],
                      is_async: int, is_decorated: int, decorators: str,
                      parent_symbol_id: Optional[int], language: str,
                      is_api_endpoint: int, http_method: Optional[str],
                      http_path: Optional[str], confidence: float) -> int:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO symbols (file_id, symbol_type, name, qualified_name,
                signature, docstring, start_line, end_line, column_start,
                column_end, is_async, is_decorated, decorators, parent_symbol_id,
                language, is_api_endpoint, http_method, http_path, confidence,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (file_id, symbol_type, name, qualified_name, signature, docstring,
             start_line, end_line, column_start, column_end, is_async,
             is_decorated, decorators, parent_symbol_id, language,
             is_api_endpoint, http_method, http_path, confidence, now, now),
        )
        conn.commit()
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def get_symbol_by_id(self, symbol_id: int) -> Optional[dict]:
        conn = self.connect()
        row = conn.execute("SELECT * FROM symbols WHERE symbol_id = ?", (symbol_id,)).fetchone()
        return dict(row) if row else None

    def find_symbols_by_name(self, name: str, exact: bool = False,
                             top_k: int = 10) -> list[dict]:
        conn = self.connect()
        if exact:
            rows = conn.execute(
                "SELECT * FROM symbols WHERE name = ? ORDER BY symbol_id LIMIT ?",
                (name, top_k),
            ).fetchall()
        else:
            like = f"%{name}%"
            rows = conn.execute(
                "SELECT * FROM symbols WHERE name LIKE ? ORDER BY symbol_id LIMIT ?",
                (like, top_k),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_symbols_for_file(self, file_id: int) -> list[dict]:
        conn = self.connect()
        rows = conn.execute(
            "SELECT * FROM symbols WHERE file_id = ? ORDER BY start_line",
            (file_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- chunks ----------------

    def delete_chunks_for_file(self, file_id: int) -> None:
        conn = self.connect()
        conn.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))
        conn.commit()

    def insert_chunk(self, file_id: int, symbol_id: Optional[int], chunk_type: str,
                     content: str, content_sha256: str, start_line: int,
                     end_line: int, token_count: Optional[int],
                     embedding_id: Optional[str] = None) -> int:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO chunks (file_id, symbol_id, chunk_type, content,
                content_sha256, start_line, end_line, token_count,
                embedding_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (file_id, symbol_id, chunk_type, content, content_sha256,
             start_line, end_line, token_count, embedding_id, now, now),
        )
        conn.commit()
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def get_chunk_by_id(self, chunk_id: int) -> Optional[dict]:
        conn = self.connect()
        row = conn.execute("SELECT * FROM chunks WHERE chunk_id = ?", (chunk_id,)).fetchone()
        return dict(row) if row else None

    def get_chunks_for_file(self, file_id: int) -> list[dict]:
        conn = self.connect()
        rows = conn.execute(
            "SELECT * FROM chunks WHERE file_id = ? ORDER BY start_line",
            (file_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_chunks_text(self, term: str, top_k: int = 20) -> list[dict]:
        conn = self.connect()
        like = f"%{term}%"
        rows = conn.execute(
            "SELECT * FROM chunks WHERE content LIKE ? ORDER BY chunk_id LIMIT ?",
            (like, top_k),
        ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- edges ----------------

    def delete_edges_for_file(self, file_id: int) -> None:
        conn = self.connect()
        conn.execute("DELETE FROM edges WHERE file_id = ?", (file_id,))
        conn.commit()

    def insert_edge(self, source_type: str, source_id: str, target_type: str,
                    target_id: str, edge_type: str, confidence: float,
                    confirmed: bool, file_id: Optional[int],
                    line_number: Optional[int]) -> int:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO edges (source_type, source_id, target_type, target_id,
                edge_type, confidence, confirmed, file_id, line_number, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (source_type, source_id, target_type, target_id, edge_type,
             confidence, 1 if confirmed else 0, file_id, line_number, now),
        )
        conn.commit()
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def get_edges(self, source_type: Optional[str] = None,
                  source_id: Optional[str] = None,
                  target_type: Optional[str] = None,
                  target_id: Optional[str] = None,
                  edge_type: Optional[str] = None,
                  confirmed_only: bool = True,
                  top_k: int = 100) -> list[dict]:
        conn = self.connect()
        query = "SELECT * FROM edges WHERE 1=1"
        params: list = []
        if source_type is not None:
            query += " AND source_type = ?"; params.append(source_type)
        if source_id is not None:
            query += " AND source_id = ?"; params.append(source_id)
        if target_type is not None:
            query += " AND target_type = ?"; params.append(target_type)
        if target_id is not None:
            query += " AND target_id = ?"; params.append(target_id)
        if edge_type is not None:
            query += " AND edge_type = ?"; params.append(edge_type)
        if confirmed_only:
            query += " AND confirmed = 1"
        query += " ORDER BY edge_id LIMIT ?"; params.append(top_k)
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def count_table(self, table: str) -> int:
        conn = self.connect()
        row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
        return int(row["c"])

    # ---------------- meta ----------------

    def set_meta(self, key: str, value: str) -> None:
        conn = self.connect()
        now = _now()
        conn.execute(
            "INSERT INTO index_meta (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, now),
        )
        conn.commit()

    def get_meta(self, key: str) -> Optional[str]:
        conn = self.connect()
        row = conn.execute("SELECT value FROM index_meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    # ---------------- project memory ----------------

    def upsert_fact(self, key: str, value: str, source_file: str,
                    source_lines: Optional[str], confirmed_by: str) -> None:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO project_memory_facts (key, value, source_file, source_lines,
                confirmed_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                   source_file=excluded.source_file, source_lines=excluded.source_lines,
                   confirmed_by=excluded.confirmed_by, updated_at=excluded.updated_at""",
            (key, value, source_file, source_lines, confirmed_by, now, now),
        )
        conn.commit()

    def get_facts(self) -> list[dict]:
        conn = self.connect()
        rows = conn.execute("SELECT * FROM project_memory_facts ORDER BY key").fetchall()
        return [dict(r) for r in rows]

    def upsert_hypothesis(self, key: str, value: str, rationale: Optional[str],
                          verification_plan: Optional[str], status: str) -> None:
        conn = self.connect()
        now = _now()
        conn.execute(
            """INSERT INTO project_memory_hypotheses (key, value, rationale,
                verification_plan, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                   rationale=excluded.rationale,
                   verification_plan=excluded.verification_plan,
                   status=excluded.status, updated_at=excluded.updated_at""",
            (key, value, rationale, verification_plan, status, now, now),
        )
        conn.commit()

    def get_hypotheses(self) -> list[dict]:
        conn = self.connect()
        rows = conn.execute("SELECT * FROM project_memory_hypotheses ORDER BY key").fetchall()
        return [dict(r) for r in rows]
