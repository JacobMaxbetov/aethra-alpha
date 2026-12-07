"""Базовые типы и интерфейсы парсеров языков.

Все парсеры возвращают `ParserResult` — список извлечённых символов, текстовых
чанков (для поиска и эмбеддингов) и рёбер графа зависимостей.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Symbol:
    """Извлечённый символ кода."""

    symbol_type: str  # function | method | class | interface | struct | module | import | export | endpoint | websocket | model | migration | config_var | security_boundary | doc_section
    name: str
    qualified_name: Optional[str] = None
    signature: Optional[str] = None
    docstring: Optional[str] = None
    start_line: int = 0
    end_line: int = 0
    column_start: Optional[int] = None
    column_end: Optional[int] = None
    is_async: bool = False
    is_decorated: bool = False
    decorators: list[str] = field(default_factory=list)
    parent_symbol_id: Optional[str] = None  # qualified name родителя (метод -> класс)
    language: str = ""
    is_api_endpoint: bool = False
    http_method: Optional[str] = None
    http_path: Optional[str] = None
    confidence: float = 1.0
    attributes: dict = field(default_factory=dict)


@dataclass
class Chunk:
    """Текстовый чанк для поиска, BM25 и эмбеддинга."""

    chunk_type: str  # function | method | class | module | route | doc_section | block
    content: str
    start_line: int = 0
    end_line: int = 0
    symbol_name: Optional[str] = None  # связанный символ, если есть
    token_count: Optional[int] = None
    attributes: dict = field(default_factory=dict)


@dataclass
class Edge:
    """Ребро графа зависимостей."""

    source_type: str
    source_id: str
    target_type: str
    target_id: str
    edge_type: str  # imports | calls | uses_model | exposes_endpoint | frontend_calls | ws_event | migration_creates | config_controls | references_doc | implements | security_boundary
    confidence: float = 1.0
    confirmed: bool = True
    file_id: Optional[str] = None
    line_number: Optional[int] = None
    attributes: dict = field(default_factory=dict)


@dataclass
class ParserResult:
    """Результат парсинга одного файла."""

    language: str
    symbols: list[Symbol] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class BaseParser:
    """Базовый класс парсера."""

    language: str = ""

    def parse(self, file_path: str, content: str) -> ParserResult:
        """Разобрать содержимое файла. Подклассы должны переопределять."""
        raise NotImplementedError

    def _symbol(
        self,
        symbol_type: str,
        name: str,
        *,
        qualified_name: Optional[str] = None,
        signature: Optional[str] = None,
        docstring: Optional[str] = None,
        start_line: int = 0,
        end_line: int = 0,
        **kwargs,
    ) -> Symbol:
        return Symbol(
            symbol_type=symbol_type,
            name=name,
            qualified_name=qualified_name or name,
            signature=signature,
            docstring=docstring,
            start_line=start_line,
            end_line=end_line,
            language=self.language,
            **kwargs,
        )

    def _chunk(
        self,
        chunk_type: str,
        content: str,
        start_line: int = 0,
        end_line: int = 0,
        symbol_name: Optional[str] = None,
        **kwargs,
    ) -> Chunk:
        return Chunk(
            chunk_type=chunk_type,
            content=content,
            start_line=start_line,
            end_line=end_line,
            symbol_name=symbol_name,
            **kwargs,
        )

    def _edge(
        self,
        source_type: str,
        source_id: str,
        target_type: str,
        target_id: str,
        edge_type: str,
        *,
        confidence: float = 1.0,
        confirmed: bool = True,
        line_number: Optional[int] = None,
        **kwargs,
    ) -> Edge:
        return Edge(
            source_type=source_type,
            source_id=source_id,
            target_type=target_type,
            target_id=target_id,
            edge_type=edge_type,
            confidence=confidence,
            confirmed=confirmed,
            line_number=line_number,
            **kwargs,
        )
