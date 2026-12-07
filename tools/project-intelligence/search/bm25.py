"""BM25-индекс над текстовыми чанками (в памяти, без сервера).

Пересобирается из SQLite при изменении чанков. Использует `rank_bm25`.
"""

from __future__ import annotations

import math
import re
from typing import Optional

from rank_bm25 import BM25Okapi


def _tokenize(text: str) -> list[str]:
    # разбиваем на слова, включая разделение по нижнему подчёркиванию и
    # camelCase, чтобы "send_message" находился по запросу "send message"
    tokens: list[str] = []
    for chunk in re.findall(r"[A-Za-zА-Яа-яЁё0-9_]+", text.lower()):
        # разделить snake_case и простые camelCase
        part = re.sub(r"([a-z])([A-Z])", r"\1 \2", chunk)
        for sub in part.split("_"):
            sub = sub.strip()
            if sub:
                tokens.append(sub)
    return tokens


class Bm25Index:
    """BM25 над чанками кода/документации."""

    def __init__(self) -> None:
        self._bm25: Optional[BM25Okapi] = None
        self._chunks: list[dict] = []  # parallel to bm25 corpus
        self._corpus: list[list[str]] = []

    def build(self, chunks: list[dict]) -> None:
        """Построить индекс со списка чанков (каждый с полем 'content')."""
        self._chunks = list(chunks)
        self._corpus = [_tokenize(c.get("content", "")) for c in self._chunks]
        if self._corpus:
            self._bm25 = BM25Okapi(self._corpus)
        else:
            self._bm25 = None

    def add(self, chunk: dict) -> None:
        self._chunks.append(chunk)
        self._corpus.append(_tokenize(chunk.get("content", "")))
        if self._bm25 is None:
            self._bm25 = BM25Okapi(self._corpus)
        else:
            # BM25Okapi не поддерживает инкрементальное добавление — пересобираем
            self._bm25 = BM25Okapi(self._corpus)

    def remove(self, chunk_id: int) -> None:
        self._chunks = [c for c in self._chunks if int(c.get("chunk_id", -1)) != chunk_id]
        self._corpus = [_tokenize(c.get("content", "")) for c in self._chunks]
        if self._corpus:
            self._bm25 = BM25Okapi(self._corpus)
        else:
            self._bm25 = None

    def rebuild(self, chunks: list[dict]) -> None:
        self.build(chunks)

    def search(self, query: str, top_k: int = 20) -> list[tuple[dict, float]]:
        if self._bm25 is None or not self._chunks:
            return []
        tokens = _tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        # индексы с ненулевым скором
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        results: list[tuple[dict, float]] = []
        for i in ranked:
            if scores[i] <= 0:
                break
            if len(results) >= top_k:
                break
            results.append((self._chunks[i], float(scores[i])))
        return results

    def __len__(self) -> int:
        return len(self._chunks)
