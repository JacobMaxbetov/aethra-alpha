"""Pарсер Python 3.12.

Парсит статически через `tree-sitter-python` с надёжным fallback на stdlib `ast`.
Не импортирует и не исполняет целевой код.

Извлекает:
  * функции / async-функции, методы, классы, декораторы
  * импорты (в т.ч. `__all__`), сигнатуры, type hints, docstrings
  * HTTP-эндпоинты FastAPI (декораторы @router.get / @app.post и т.п.)
  * рёбра импортов, обращений к ORM-моделям, вызовов (эвристика по именам)
"""

from __future__ import annotations

import ast
import re
from typing import Optional

from ..hashing import read_file_text
from .base import BaseParser, Chunk, Edge, ParserResult, Symbol

# --- Optional tree-sitter ---------------------------------------------------

_TS_AVAILABLE = False
try:
    from tree_sitter import Language, Parser  # type: ignore
    import tree_sitter_python as tspython  # type: ignore

    _TS_LANGUAGE = Language(tspython.language())  # type: ignore[attr-defined]
    _TS_AVAILABLE = True
except Exception:  # pragma: no cover - depends on environment
    _TS_LANGUAGE = None
    Parser = None  # type: ignore

# FastAPI/Starlette методы, которые размечают эндпоинт
_ROUTE_METHODS = {
    "get", "post", "put", "patch", "delete", "options", "head", "trace",
    "api_route", "include_router",
}

# Имена, по которым можно предположить обращение к ORM модели (эвристика)
_MODEL_NAME_HINTS = (
    "User", "Chat", "Message", "MediaFile", "Session", "Recovery",
    "Block", "PushSubscription", "Reaction", "ChatKick", "QrLogin",
    "KeyPackage", "HistoryKeyEnvelope", "ChannelKey",
)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _source_bytes(source: str) -> bytes:
    return source.encode("utf-8")


def _node_text(node, source: str) -> str:
    # tree-sitter узлы хранят надёжный текст в .text; source-срез по
    # start_byte/end_byte не всегда совпадает со смещениями в Python str.
    if hasattr(node, "text"):
        try:
            return node.text.decode("utf-8", errors="replace")
        except Exception:
            pass
    start = node.start_byte
    end = node.end_byte
    return source[start:end]


def _line_of(node, source: str) -> int:
    # tree-sitter start_point — надёжный источник номера строки
    if hasattr(node, "start_point"):
        return node.start_point.row + 1
    return source[: node.start_byte].count("\n") + 1


class PythonParser(BaseParser):
    language = "python"

    def __init__(self) -> None:
        self._use_ts = _TS_AVAILABLE
        self._source = ""
        self._file_path = ""

    def parse(self, file_path: str, content: str) -> ParserResult:
        self._file_path = file_path
        self._source = content
        result = ParserResult(language=self.language)
        try:
            if self._use_ts:
                self._parse_tree_sitter(result)
            else:
                self._parse_ast(result)
        except Exception as exc:  # never break the whole pipeline
            result.errors.append(f"python parse error: {exc!s}")
            # последняя надежда — ast
            try:
                result = ParserResult(language=self.language)
                self._parse_ast(result)
            except Exception as exc2:  # pragma: no cover
                result.errors.append(f"ast fallback failed: {exc2!s}")
        return result

    def _parse_ast(self, result: ParserResult) -> None:
        """Fallback на stdlib ast (когда tree-sitter недоступен или упал)."""
        module_name = self._module_name_from_path(self._file_path)
        fallback = _python_ast_fallback(self._source, self._file_path, module_name)
        result.symbols.extend(fallback.symbols)
        result.chunks.extend(fallback.chunks)
        result.edges.extend(fallback.edges)

    # ===================== tree-sitter path =====================

    def _parse_tree_sitter(self, result: ParserResult) -> None:
        assert Parser is not None
        parser = Parser(_TS_LANGUAGE)  # type: ignore[arg-type]
        tree = parser.parse(_source_bytes(self._source))
        root = tree.root_node

        module_name = self._module_name_from_path(self._file_path)

        # 1. Модуль как символ
        mod_symbol = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=self._source.count("\n") + 1,
        )
        result.symbols.append(mod_symbol)
        result.chunks.append(self._chunk("module", self._source, 1, mod_symbol.end_line, symbol_name=module_name))

        # 2. Обход дерева: функции, классы, импорты, декорированные определения
        for child in root.children:
            if child.type in ("function_definition", "async_function_definition"):
                sym = self._parse_function(child, module_name, is_method=False)
                if sym:
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("function", self._extract_lines(sym.start_line, sym.end_line), sym.start_line, sym.end_line, symbol_name=sym.name))
            elif child.type == "decorated_definition":
                # декорированная функция/метод (@router.post и т.п.)
                sym = self._parse_function(child, module_name, is_method=False)
                if sym:
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("function", self._extract_lines(sym.start_line, sym.end_line), sym.start_line, sym.end_line, symbol_name=sym.name))
            elif child.type == "class_definition":
                sym = self._parse_class(child, module_name)
                if sym:
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("class", self._extract_lines(sym.start_line, sym.end_line), sym.start_line, sym.end_line, symbol_name=sym.name))
                    for msym in getattr(self, "_last_class_methods", []):
                        result.symbols.append(msym)
                        result.chunks.append(self._chunk("method", self._extract_lines(msym.start_line, msym.end_line), msym.start_line, msym.end_line, symbol_name=msym.name))
                    self._last_class_methods = []
            elif child.type == "import_from_statement":
                result.edges.extend(self._parse_import_from(child, module_name))
            elif child.type == "import_statement":
                result.edges.extend(self._parse_import(child, module_name))
            elif child.type == "expression_statement":
                # __all__ = [...]
                result.edges.extend(self._parse_all_assignment(child, module_name))

        # 3. Чанк на уровне модуля (импорты, константы верхнего уровня) — уже добавлен module chunk
        result.symbols[0].end_line = mod_symbol.end_line

    def _parse_function(self, node, module_name: str, is_method: bool = False, parent_class: Optional[str] = None) -> Optional[Symbol]:
        # decorated_definition оборачивает function_definition
        actual = node
        decorator_list = []
        decorator_start_line = None
        decorators_node = None
        is_async = False
        name = None
        body_start = None
        for child in node.children:
            if child.type == "decorator":
                decorator_list.append(_node_text(child, self._source).strip())
                if decorator_start_line is None:
                    decorator_start_line = _line_of(child, self._source)
                    decorators_node = child
            elif child.type in ("function_definition", "async_function_definition"):
                actual = child
                if child.type == "async_function_definition":
                    is_async = True
        # async может быть отдельным токеном внутри function_definition
        if not is_async:
            is_async = any(c.type == "async" for c in actual.children)

        for child in actual.children:
            if child.type == "identifier" and name is None:
                name = _node_text(child, self._source)
            elif child.type == "block" and body_start is None:
                body_start = _line_of(child, self._source)

        if not name:
            return None

        start_line = decorator_start_line if decorator_start_line else _line_of(actual, self._source)
        if hasattr(node, "end_point"):
            end_line = node.end_point.row + 1
        else:
            end_line = _line_of(actual, self._source)

        signature = self._extract_signature(actual)
        docstring = self._extract_docstring(actual)
        decorators_text = decorator_list

        qualified = f"{module_name}.{name}"
        if parent_class:
            qualified = f"{module_name}.{parent_class}.{name}"

        sym = self._symbol(
            "method" if is_method else "function",
            name,
            qualified_name=qualified,
            signature=signature,
            docstring=docstring,
            start_line=start_line,
            end_line=end_line,
            is_async=is_async,
            is_decorated=bool(decorator_list),
            decorators=decorators_text,
            parent_symbol_id=parent_class,
        )

        # API-эндпоинт?
        for dec in decorator_list:
            m = re.search(r"@(?:app|router)\.(" + "|".join(_ROUTE_METHODS) + r")\s*\((.*)", dec)
            if m:
                method = m.group(1).upper()
                args = m.group(2)
                path = self._extract_route_path(args)
                sym.is_api_endpoint = True
                sym.http_method = method
                sym.http_path = path
                sym.symbol_type = "endpoint"
                sym.attributes["route"] = f"{method} {path}"
                break

        return sym

    def _parse_class(self, node, module_name: str) -> Optional[Symbol]:
        name = None
        bases = []
        start_line = _line_of(node, self._source)
        for child in node.children:
            if child.type == "identifier" and name is None:
                name = _node_text(child, self._source)
            elif child.type == "arglist":  # базовые классы
                bases = [b.strip() for b in _node_text(child, self._source).strip("() ").split(",") if b.strip()]
            elif child.type == "block":
                # методы внутри класса
                pass
        if not name:
            return None
        end_line = self._source[: node.end_byte].count("\n") + 1

        # методы
        methods = []
        block_node = None
        for child in node.children:
            if child.type == "block":
                block_node = child
                break
        if block_node is not None:
            for mchild in block_node.children:
                if mchild.type in ("function_definition", "async_function_definition",
                                   "decorated_definition"):
                    msym = self._parse_function(mchild, module_name, is_method=True, parent_class=name)
                    if msym:
                        methods.append(msym)

        signature = f"class {name}" + (f"({', '.join(bases)})" if bases else "")
        docstring = self._extract_docstring(node)

        qualified = f"{module_name}.{name}"
        sym = self._symbol(
            "class", name,
            qualified_name=qualified,
            signature=signature,
            docstring=docstring,
            start_line=start_line,
            end_line=end_line,
            decorators=[d.strip() for d in []],
            attributes={"bases": bases},
        )
        result_syms = [sym] + methods
        # Возвращаем класс; методы будут добавлены вызывающим через отдельный список — см. _parse_tree_sitter
        # Чтобы не дублировать, методы возвращаются через атрибут
        self._last_class_methods = methods
        return sym

    # Вспомогательные извлечения ------------------------------------------------

    def _extract_signature(self, node) -> str:
        text = _node_text(node, self._source)
        # только первая строка сигнатуры
        first = text.split("\n", 1)[0]
        return first.strip()

    def _extract_docstring(self, node) -> Optional[str]:
        # docstring — первое строковое выражение в block
        for child in node.children:
            if child.type == "block":
                for stmt in child.children:
                    if stmt.type == "expression_statement":
                        for expr in stmt.children:
                            if expr.type == "string":
                                raw = _node_text(expr, self._source)
                                return raw.strip().strip('"').strip("'")
                break
        return None

    def _extract_lines(self, start_line: int, end_line: int) -> str:
        lines = self._source.splitlines()
        return "\n".join(lines[start_line - 1:end_line])

    def _extract_route_path(self, args: str) -> Optional[str]:
        # ищем первый строковый аргумент
        m = re.search(r"[\"']([^\"']+)[\"']", args)
        if m:
            return m.group(1)
        return None

    def _module_name_from_path(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.startswith("app/"):
            rel = rel[4:]
        if rel.endswith(".py"):
            rel = rel[:-3]
        return rel.replace("/", ".")

    # --- импорты ---

    def _parse_import_from(self, node, module_name: str) -> list[Edge]:
        edges: list[Edge] = []
        module = None
        names = []
        for child in node.children:
            if child.type == "dotted_name":
                module = _node_text(child, self._source)
            elif child.type == "import_list":
                for alias in child.children:
                    if alias.type == "alias":
                        names.append(_node_text(alias, self._source).split(" as ")[0].strip())
                    elif alias.type == "alias" and False:
                        pass
                    elif alias.type == "import_list":
                        pass
            elif child.type == "alias":
                names.append(_node_text(child, self._source).split(" as ")[0].strip())
        if module:
            target = f"module:{module}"
            edges.append(self._edge("file:" + self._module_name_from_path(self._file_path), "file", target, "module", "imports", line_number=_line_of(node, self._source), attributes={"names": names}))
        return edges

    def _parse_import(self, node, module_name: str) -> list[Edge]:
        edges: list[Edge] = []
        for child in node.children:
            if child.type == "dotted_name":
                module = _node_text(child, self._source)
                edges.append(self._edge("file:" + self._module_name_from_path(self._file_path), "file", f"module:{module}", "module", "imports", line_number=_line_of(node, self._source)))
        return edges

    def _parse_all_assignment(self, node, module_name: str) -> list[Edge]:
        edges: list[Edge] = []
        text = _node_text(node, self._source)
        if "__all__" in text:
            edges.append(self._edge("file:" + self._module_name_from_path(self._file_path), "file", f"module:{module_name}.__all__", "module", "exports", line_number=_line_of(node, self._source)))
        return edges


# ===================== AST fallback =====================

class _AstExtractor(ast.NodeVisitor):
    """Извлечение символов через stdlib ast (fallback)."""

    def __init__(self, source: str, file_path: str, module_name: str):
        self.source = source
        self.lines = source.splitlines()
        self.file_path = file_path
        self.module_name = module_name
        self.symbols: list[Symbol] = []
        self.chunks: list[Chunk] = []
        self.edges: list[Edge] = []
        self._class_stack: list[str] = []

    def _add_symbol(self, **kw) -> Symbol:
        kw.setdefault("language", "python")
        kw.setdefault("confidence", 1.0)
        sym = Symbol(**kw)
        self.symbols.append(sym)
        return sym

    def _add_chunk(self, chunk_type: str, node: ast.AST, symbol_name: Optional[str] = None) -> None:
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start)
        content = "\n".join(self.lines[start - 1:end])
        self.chunks.append(Chunk(chunk_type=chunk_type, content=content, start_line=start, end_line=end, symbol_name=symbol_name))

    def _decorator_names(self, node) -> list[str]:
        out = []
        for dec in node.decorator_list:
            out.append(self._dec_name(dec))
        return out

    def _dec_name(self, dec) -> str:
        if isinstance(dec, ast.Attribute):
            return f"{self._dec_name(dec.value)}.{dec.attr}"
        if isinstance(dec, ast.Name):
            return dec.id
        return ast.dump(dec)

    def _route_from_decorator(self, dec_name: str) -> Optional[tuple[str, Optional[str]]]:
        m = re.match(r"(?:app|router)\.(" + "|".join(_ROUTE_METHODS) + r")", dec_name)
        if m:
            method = m.group(1).upper()
            return method, None
        return None

    def visit_Module(self, node) -> None:
        mod = self._add_symbol(
            symbol_type="module", name=self.module_name,
            qualified_name=self.module_name,
            signature=f"module {self.module_name}",
            start_line=1, end_line=len(self.lines),
        )
        self._add_chunk("module", node, symbol_name=self.module_name)
        self.generic_visit(node)

    def visit_ClassDef(self, node) -> None:
        bases = [self._expr_name(b) for b in node.bases]
        parent = self._class_stack[-1] if self._class_stack else None
        qualified = f"{self.module_name}.{node.name}"
        if parent:
            qualified = f"{self.module_name}.{parent}.{node.name}"
        start_line = node.lineno
        end_line = node.end_lineno or start_line
        decs = self._decorator_names(node)
        sym = self._add_symbol(
            symbol_type="class", name=node.name,
            qualified_name=qualified,
            signature=f"class {node.name}" + (f"({', '.join(bases)})" if bases else ""),
            docstring=ast.get_docstring(node),
            start_line=start_line, end_line=end_line,
            decorators=decs,
            attributes={"bases": bases},
        )
        self._add_chunk("class", node, symbol_name=node.name)
        self._class_stack.append(node.name)
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.visit(item)
        self._class_stack.pop()
        # рёбра наследования
        for b in bases:
            self.edges.append(self._edge("class", qualified, "class", b, "implements", confidence=0.9, confirmed=False))

    def visit_FunctionDef(self, node) -> None:
        self._visit_function(node, is_async=False)

    def visit_AsyncFunctionDef(self, node) -> None:
        self._visit_function(node, is_async=True)

    def _visit_function(self, node, is_async: bool) -> None:
        parent = self._class_stack[-1] if self._class_stack else None
        qualified = f"{self.module_name}.{node.name}"
        if parent:
            qualified = f"{self.module_name}.{parent}.{node.name}"
        decs = self._decorator_names(node)
        sig = f"{'async ' if is_async else ''}def {node.name}(...)"  # упрощённо
        start_line = node.lineno
        end_line = node.end_lineno or start_line
        sym_type = "endpoint"
        is_endpoint = False
        method = None
        path = None
        for dec in decs:
            r = self._route_from_decorator(dec)
            if r:
                is_endpoint = True
                method = r[0]
                path = r[1]
                break
        if not is_endpoint:
            sym_type = "method" if parent else "function"
        sym = self._add_symbol(
            symbol_type=sym_type, name=node.name,
            qualified_name=qualified,
            signature=sig,
            docstring=ast.get_docstring(node),
            start_line=start_line, end_line=end_line,
            is_async=is_async, is_decorated=bool(decs), decorators=decs,
            parent_symbol_id=parent,
            is_api_endpoint=is_endpoint,
            http_method=method, http_path=path,
            attributes={"route": f"{method} {path}"} if method else {},
        )
        self._add_chunk("function" if not parent else "method", node, symbol_name=node.name)
        # вызовы внутри функции (эвристика по именам) — собираем как ребра calls
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func_name = self._expr_name(child.func)
                if func_name:
                    target = f"{self.module_name}.{func_name}" if not parent else f"{self.module_name}.{parent}.{func_name}"
                    self.edges.append(self._edge("function", qualified, "function", target, "calls", confidence=0.7, confirmed=False))
        self.generic_visit(node)

    def visit_Import(self, node) -> None:
        for alias in node.names:
            self.edges.append(self._edge("file:" + self.module_name, "file", f"module:{alias.name}", "module", "imports", line_number=node.lineno))

    def visit_ImportFrom(self, node) -> None:
        if node.module:
            self.edges.append(self._edge("file:" + self.module_name, "file", f"module:{node.module}", "module", "imports", line_number=node.lineno))

    @staticmethod
    def _expr_name(expr) -> Optional[str]:
        if isinstance(expr, ast.Name):
            return expr.id
        if isinstance(expr, ast.Attribute):
            return expr.attr
        return None

    def _edge(self, source_type: str, source_id: str, target_type: str,
              target_id: str, edge_type: str, *, confidence: float = 1.0,
              confirmed: bool = True, line_number: Optional[int] = None) -> Edge:
        return Edge(
            source_type=source_type, source_id=source_id,
            target_type=target_type, target_id=target_id,
            edge_type=edge_type, confidence=confidence, confirmed=confirmed,
            line_number=line_number,
        )


def _python_ast_fallback(source: str, file_path: str, module_name: str) -> ParserResult:
    tree = ast.parse(source, filename=file_path)
    extractor = _AstExtractor(source, file_path, module_name)
    extractor.visit(tree)
    result = ParserResult(language="python")
    result.symbols = extractor.symbols
    result.chunks = extractor.chunks
    result.edges = extractor.edges
    return result
