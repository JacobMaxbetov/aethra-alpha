"""Гибридный поиск: векторный + BM25 + имена символов + пути + точные совпадения.

Результаты объединяются по Reciprocal Rank Fusion (RRF, k=60).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from indexer.store import Store
from .bm25 import Bm25Index
from .embeddings import embed_query


@dataclass
class SearchResult:
    rank: int
    score: float
    source: str  # vector | bm25 | symbol | path | exact
    chunk_id: Optional[int] = None
    file: Optional[str] = None
    symbol: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    snippet: str = ""
    matched_terms: list[str] = field(default_factory=list)


def _rrf(rank: int, k: int = 60) -> float:
    return 1.0 / (k + rank)


class HybridSearch:
    def __init__(self, store: Store, bm25: Bm25Index) -> None:
        self.store = store
        self.bm25 = bm25

    # ---------------- основной вход ----------------

    def search(self, query: str, *, mode: str = "hybrid", top_k: int = 10,
               language: Optional[str] = None,
               file_path_pattern: Optional[str] = None,
               include_docs: bool = True,
               include_heuristic: bool = False) -> list[SearchResult]:
        if mode == "hybrid":
            return self._hybrid(query, top_k, language, file_path_pattern,
                                include_docs, include_heuristic)
        if mode == "vector":
            return self._vector(query, top_k, language, file_path_pattern,
                                include_docs)
        if mode == "bm25":
            return self._bm25(query, top_k, language, file_path_pattern,
                              include_docs)
        if mode == "symbol":
            return self._symbol(query, top_k, language, file_path_pattern,
                                include_heuristic)
        if mode == "path":
            return self._path(query, top_k, language, include_docs)
        if mode == "exact":
            return self._exact(query, top_k, language, file_path_pattern,
                               include_docs)
        raise ValueError(f"unknown mode: {mode}")

    # ---------------- режимы ----------------

    def _hybrid(self, query: str, top_k: int, language: Optional[str],
                file_path_pattern: Optional[str], include_docs: bool,
                include_heuristic: bool) -> list[SearchResult]:
        # веса по ARCHITECTURE.md §3.2
        weights = {"vector": 0.35, "bm25": 0.25, "symbol": 0.20,
                   "path": 0.10, "exact": 0.10}

        scored: dict[int, dict] = {}  # chunk_id -> {score, sources}
        order: list[int] = []

        def add(results: list[SearchResult], source: str, weight: float) -> None:
            for rank, r in enumerate(results, start=1):
                cid = r.chunk_id
                if cid is None:
                    continue
                entry = scored.setdefault(cid, {"score": 0.0,
                                                 "sources": [],
                                                 "result": r})
                entry["score"] += weight * _rrf(rank)
                if source not in entry["sources"]:
                    entry["sources"].append(source)
                if cid not in [x["result"].chunk_id for x in []]:
                    pass
                order.append(cid)

        # gather component results
        comp_results: dict[str, list[SearchResult]] = {}
        comp_results["vector"] = self._vector(query, top_k * 3, language,
                                              file_path_pattern, include_docs)
        comp_results["bm25"] = self._bm25(query, top_k * 3, language,
                                          file_path_pattern, include_docs)
        comp_results["symbol"] = self._symbol(query, top_k * 3, language,
                                              file_path_pattern,
                                              include_heuristic)
        comp_results["path"] = self._path(query, top_k * 3, language,
                                          include_docs)
        comp_results["exact"] = self._exact(query, top_k * 3, language,
                                            file_path_pattern, include_docs)

        for source, weight in weights.items():
            for rank, r in enumerate(comp_results[source], start=1):
                cid = r.chunk_id
                if cid is None:
                    continue
                entry = scored.setdefault(cid, {"score": 0.0,
                                                 "sources": [],
                                                 "result": r})
                entry["score"] += weight * _rrf(rank)
                if source not in entry["sources"]:
                    entry["sources"].append(source)

        merged = sorted(scored.values(), key=lambda e: e["score"], reverse=True)
        out: list[SearchResult] = []
        seen = set()
        for entry in merged:
            cid = None
            # найти chunk_id по result
            res = entry["result"]
            if res.chunk_id is not None and res.chunk_id not in seen:
                seen.add(res.chunk_id)
                out.append(SearchResult(
                    rank=len(out) + 1,
                    score=round(entry["score"], 4),
                    source="+".join(entry["sources"]),
                    chunk_id=res.chunk_id,
                    file=res.file,
                    symbol=res.symbol,
                    start_line=res.start_line,
                    end_line=res.end_line,
                    snippet=res.snippet,
                    matched_terms=res.matched_terms,
                ))
            if len(out) >= top_k:
                break
        return out

    def _vector(self, query: str, top_k: int, language: Optional[str],
                file_path_pattern: Optional[str], include_docs: bool) -> list[SearchResult]:
        # Векторный поиск через Qdrant (если доступен и есть модель).
        # Если нет — пустой результат (degradation).
        from qdrant.manager import QdrantManager  # lazy
        from .embeddings import embed_query as eq

        qvec = eq(query)
        if qvec is None:
            return []
        # попробуем найти запущенный Qdrant
        qm = QdrantManager()
        if not qm.available:
            return []
        qm.ensure_collection()
        hits = qm.search("code_chunks", qvec, top_k=top_k)
        out: list[SearchResult] = []
        for rank, h in enumerate(hits, start=1):
            payload = h.get("payload", {})
            out.append(SearchResult(
                rank=rank, score=round(float(h.get("score", 0.0)), 4),
                source="vector", chunk_id=payload.get("chunk_id"),
                file=payload.get("rel_path"),
                symbol=payload.get("symbol_name"),
                start_line=payload.get("start_line"),
                end_line=payload.get("end_line"),
                snippet=self._snippet_for_chunk(payload.get("chunk_id")),
                matched_terms=[],
            ))
        return out

    def _bm25(self, query: str, top_k: int, language: Optional[str],
              file_path_pattern: Optional[str], include_docs: bool) -> list[SearchResult]:
        results = self.bm25.search(query, top_k=top_k)
        out: list[SearchResult] = []
        for rank, (chunk, score) in enumerate(results, start=1):
            out.append(SearchResult(
                rank=rank, score=round(float(score), 4), source="bm25",
                chunk_id=int(chunk.get("chunk_id", -1) or -1),
                file=self._file_for_chunk(chunk),
                symbol=chunk.get("symbol_name"),
                start_line=chunk.get("start_line"),
                end_line=chunk.get("end_line"),
                snippet=chunk.get("content", "")[:200],
                matched_terms=self._terms(query, chunk.get("content", "")),
            ))
        return out

    def _symbol(self, query: str, top_k: int, language: Optional[str],
                file_path_pattern: Optional[str], include_heuristic: bool) -> list[SearchResult]:
        exact = self.store.find_symbols_by_name(query, exact=True, top_k=top_k)
        if not exact:
            exact = self.store.find_symbols_by_name(query, exact=False, top_k=top_k)
        out: list[SearchResult] = []
        for rank, s in enumerate(exact, start=1):
            file = self._rel_path_for_file_id(s.get("file_id"))
            out.append(SearchResult(
                rank=rank, score=1.0 - (rank - 1) * 0.05, source="symbol",
                chunk_id=None, file=file, symbol=s.get("name"),
                start_line=s.get("start_line"), end_line=s.get("end_line"),
                snippet=s.get("signature") or "",
                matched_terms=[query],
            ))
        return out

    def _path(self, query: str, top_k: int, language: Optional[str],
              include_docs: bool) -> list[SearchResult]:
        files = self.store.get_all_files()
        term = query.lower()
        matched = []
        for f in files:
            rp = f.get("rel_path", "")
            if term in rp.lower():
                matched.append(f)
        out: list[SearchResult] = []
        for rank, f in enumerate(matched[:top_k], start=1):
            out.append(SearchResult(
                rank=rank, score=1.0 - (rank - 1) * 0.05, source="path",
                chunk_id=None, file=f.get("rel_path"), symbol=None,
                start_line=None, end_line=None, snippet="",
                matched_terms=[query],
            ))
        return out

    def _exact(self, query: str, top_k: int, language: Optional[str],
               file_path_pattern: Optional[str], include_docs: bool) -> list[SearchResult]:
        # точное вхождение в содержимое чанков
        rows = self.store.search_chunks_text(query, top_k=top_k)
        out: list[SearchResult] = []
        for rank, r in enumerate(rows, start=1):
            out.append(SearchResult(
                rank=rank, score=1.0 - (rank - 1) * 0.05, source="exact",
                chunk_id=int(r.get("chunk_id", -1) or -1),
                file=self._rel_path_for_file_id(r.get("file_id")),
                symbol=r.get("symbol_name"),
                start_line=r.get("start_line"), end_line=r.get("end_line"),
                snippet=r.get("content", "")[:200],
                matched_terms=[query],
            ))
        return out

    # ---------------- helpers ----------------

    def _snippet_for_chunk(self, chunk_id: Optional[int]) -> str:
        if chunk_id is None:
            return ""
        row = self.store.get_chunk_by_id(chunk_id)
        if not row:
            return ""
        return row.get("content", "")[:200]

    def _file_for_chunk(self, chunk: dict) -> Optional[str]:
        fid = chunk.get("file_id")
        if fid is None:
            return None
        return self._rel_path_for_file_id(fid)

    def _rel_path_for_file_id(self, file_id) -> Optional[str]:
        if file_id is None:
            return None
        row = self.store.connect().execute(
            "SELECT rel_path FROM files WHERE file_id = ?", (file_id,)
        ).fetchone()
        return row["rel_path"] if row else None

    @staticmethod
    def _terms(query: str, content: str) -> list[str]:
        q = set(t.lower() for t in __import__("re").findall(r"[A-Za-zА-Яа-яЁё0-9_]+", query))
        c = content.lower()
        return [t for t in q if t in c]
