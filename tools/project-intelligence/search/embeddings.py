"""Эмбеддинги с graceful degradation.

Предпочитает `sentence-transformers` (мультиязычная модель, CPU).
Если модель/библиотека недоступна (нет сети, нет torch), возвращает None —
поиск деградирует на BM25 + поиск по именам, система остаётся рабочей.
"""

from __future__ import annotations

from typing import Optional

_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
_DEFAULT_DIM = 384

_model = None
_model_error: Optional[str] = None


def available() -> bool:
    """True если эмбеддинг-модель загружена и готова."""
    return _model is not None


def error() -> Optional[str]:
    return _model_error


def dimension() -> int:
    return _DEFAULT_DIM


def _load() -> None:
    global _model, _model_error
    if _model is not None or _model_error is not None:
        return
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
        import os
        cache_dir = os.environ.get("PI_EMBEDDING_CACHE_DIR")
        kwargs = {}
        if cache_dir:
            kwargs["cache_folder"] = cache_dir
        _model = SentenceTransformer(_MODEL_NAME, **kwargs)
    except Exception as exc:  # pragma: no cover - depends on environment
        _model = None
        _model_error = f"{type(exc).__name__}: {exc}"


def embed(texts: list[str]) -> Optional[list[list[float]]]:
    """Вернуть эмбеддинги для списка текстов, или None при недоступности модели."""
    _load()
    if _model is None:
        return None
    if not texts:
        return []
    vectors = _model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return [v.tolist() for v in vectors]


def embed_query(text: str) -> Optional[list[float]]:
    _load()
    if _model is None:
        return None
    v = _model.encode([text], convert_to_numpy=True, normalize_embeddings=True)
    return v[0].tolist()
