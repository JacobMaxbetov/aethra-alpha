"""Pарсер JavaScript (ES modules).

Парсит статически через `tree-sitter-javascript`.
Не импортирует и не исполняет целевой код.

Извлекает:
  * функции, стрелочные функции, классы, методы
  * import / export (в т.ч. export default, named, re-export)
  * константы верхнего уровня (const / let / var)
  * строковые константы URL (эвристика для frontend_calls -> backend endpoints)
  * chunking: функция/метод/класс = чанк, модуль = чанк
"""

from __future__ import annotations

import re
from typing import Optional

from ..hashing import read_file_text
from .base import BaseParser, Chunk, Edge, ParserResult, Symbol

_TS_AVAILABLE = False
try:
    from tree_sitter import Language, Parser  # type: ignore
    import tree_sitter_javascript as tsjavascript  # type: ignore

    _TS_LANGUAGE = Language(tsjavascript.language())  # type: ignore[attr-defined]
    _TS_AVAILABLE = True
except Exception:  # pragma: no cover
    _TS_LANGUAGE = None
    Parser = None  # type: ignore


_URL_RE = re.compile(r'["\']([^"\']*(?:/(?:api|storage|auth|mls|ws|ops|channels|media|key_packages|history_keys|recovery|qr)[^"\']*))["\']')


def _node_text(node, source: str) -> str:
    if hasattr(node, "text"):
        try:
            return node.text.decode("utf-8", errors="replace")
        except Exception:
            pass
    return source[node.start_byte:node.end_byte]


def _line_of(node, source: str) -> int:
    if hasattr(node, "start_point"):
        return node.start_point.row + 1
    return source[: node.start_byte].count("\n") + 1


class JavascriptParser(BaseParser):
    language = "javascript"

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
                self._parse_regex_fallback(result)
        except Exception as exc:  # never break pipeline
            result.errors.append(f"javascript parse error: {exc!s}")
            try:
                result = ParserResult(language=self.language)
                self._parse_regex_fallback(result)
            except Exception as exc2:  # pragma: no cover
                result.errors.append(f"js fallback failed: {exc2!s}")
        return result

    def _parse_tree_sitter(self, result: ParserResult) -> None:
        assert Parser is not None
        parser = Parser(_TS_LANGUAGE)  # type: ignore[arg-type]
        tree = parser.parse(self._source.encode("utf-8"))
        root = tree.root_node

        module_name = self._module_name_from_path(self._file_path)

        # module symbol
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=self._source.count("\n") + 1,
        )
        result.symbols.append(mod_sym)

        # collect URL string literals for frontend_calls heuristic
        url_literals = []

        for child in root.children:
            t = child.type
            if t == "function_declaration":
                sym = self._parse_function(child, module_name, is_method=False)
                if sym:
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("function", self._extract_lines(sym.start_line, sym.end_line), sym.start_line, sym.end_line, symbol_name=sym.name))
                    url_literals.extend(self._find_urls_in_node(child))
            elif t == "arrow_function":
                sym = self._parse_arrow(child, module_name)
                if sym:
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("function", self._extract_lines(sym.start_line, sym.end_line), sym.start_line, sym.end_line, symbol_name=sym.name))
                    url_literals.extend(self._find_urls_in_node(child))
            elif t == "class_declaration":
                parsed = self._parse_class(child, module_name)
                if parsed:
                    sym, methods, class_text = parsed
                    result.symbols.append(sym)
                    result.chunks.append(self._chunk("class", class_text, sym.start_line, sym.end_line, symbol_name=sym.name))
                    for msym in methods:
                        result.symbols.append(msym)
                        result.chunks.append(self._chunk("method", self._extract_lines(msym.start_line, msym.end_line), msym.start_line, msym.end_line, symbol_name=msym.name))
                    url_literals.extend(self._find_urls_in_text(class_text))
                    for msym in methods:
                        url_literals.extend(self._find_urls_in_text(self._extract_lines(msym.start_line, msym.end_line)))
            elif t in ("import_statement", "import_clause"):
                result.edges.extend(self._parse_import(child, module_name))
            elif t == "export_statement":
                result.edges.extend(self._parse_export(child, module_name))
            elif t in ("lexical_declaration", "variable_declaration"):
                # константы верхнего уровня
                syms = self._parse_variable_decl(child, module_name)
                result.symbols.extend(syms)
                for s in syms:
                    result.chunks.append(self._chunk("variable", self._extract_lines(s.start_line, s.end_line), s.start_line, s.end_line, symbol_name=s.name))

        # модульный чанк (весь файл) — для BM25 и точного поиска
        result.chunks.append(self._chunk("module", self._source, 1, mod_sym.end_line, symbol_name=module_name))

        # рёбра frontend_calls (heuristic): JS file -> HTTP endpoints found in string literals
        for url in url_literals:
            result.edges.append(self._edge(
                "file", f"file:{module_name}",
                "endpoint", f"http:{url}",
                "frontend_calls", confidence=0.5, confirmed=False,
                attributes={"url": url},
            ))

    # --- helpers -----------------------------------------------------------

    def _module_name_from_path(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.startswith("app/"):
            rel = rel[4:]
        if rel.endswith(".js"):
            rel = rel[:-3]
        return rel.replace("/", ".").replace("-", "_")

    def _extract_lines(self, start_line: int, end_line: int) -> str:
        lines = self._source.splitlines()
        return "\n".join(lines[start_line - 1:end_line])

    def _find_urls_in_node(self, node) -> list[str]:
        text = _node_text(node, self._source)
        return self._find_urls_in_text(text)

    def _find_urls_in_text(self, text: str) -> list[str]:
        return _URL_RE.findall(text)

    def _parse_function(self, node, module_name: str, is_method: bool = False, parent_class: Optional[str] = None) -> Optional[Symbol]:
        name = None
        for child in node.children:
            if child.type == "identifier" and name is None:
                name = _node_text(child, self._source)
        if not name:
            return None
        start_line = _line_of(node, self._source)
        end_line = self._source[: node.end_byte].count("\n") + 1
        qualified = f"{module_name}.{name}"
        if parent_class:
            qualified = f"{module_name}.{parent_class}.{name}"
        return self._symbol(
            "method" if is_method else "function", name,
            qualified_name=qualified,
            signature=f"{'async ' if self._has_async(node) else ''}function {name}(...)",
            start_line=start_line, end_line=end_line,
            parent_symbol_id=parent_class,
        )

    def _has_async(self, node) -> bool:
        return any(c.type == "async" for c in node.children)

    def _parse_arrow(self, node, module_name: str) -> Optional[Symbol]:
        # arrow function: может быть const f = () => {...} — имя из родительской переменной
        name = None
        start_line = _line_of(node, self._source)
        end_line = self._source[: node.end_byte].count("\n") + 1
        # попробуем найти имя в контексте переменной
        for child in node.children:
            if child.type == "identifier":
                name = _node_text(child, self._source)
                break
        if not name:
            name = "<anonymous>"
        qualified = f"{module_name}.{name}"
        return self._symbol(
            "function", name,
            qualified_name=qualified,
            signature=f"const {name} = (...) => ...",
            start_line=start_line, end_line=end_line,
        )

    def _parse_class(self, node, module_name: str):
        name = None
        start_line = _line_of(node, self._source)
        end_line = self._source[: node.end_byte].count("\n") + 1
        for child in node.children:
            if child.type == "identifier" and name is None:
                name = _node_text(child, self._source)
        if not name:
            return None, []
        qualified = f"{module_name}.{name}"
        sym = self._symbol(
            "class", name,
            qualified_name=qualified,
            signature=f"class {name}",
            start_line=start_line, end_line=end_line,
        )
        methods: list[Symbol] = []
        class_text = self._extract_lines(start_line, end_line)
        for child in node.children:
            if child.type == "class_body":
                for mchild in child.children:
                    if mchild.type == "method_definition":
                        msym = self._parse_function(mchild, module_name, is_method=True, parent_class=name)
                        if msym:
                            methods.append(msym)
        return sym, methods, class_text


    def _parse_variable_decl(self, node, module_name: str) -> list[Symbol]:
        syms: list[Symbol] = []
        for child in node.children:
            if child.type == "variable_declarator":
                name_node = None
                for c in child.children:
                    if c.type == "identifier":
                        name_node = c
                        break
                if name_node:
                    name = _node_text(name_node, self._source)
                    start_line = _line_of(child, self._source)
                    end_line = self._source[: child.end_byte].count("\n") + 1
                    syms.append(self._symbol(
                        "variable", name,
                        qualified_name=f"{module_name}.{name}",
                        signature=f"{name} = ...",
                        start_line=start_line, end_line=end_line,
                    ))
        return syms

    def _parse_import(self, node, module_name: str) -> list[Edge]:
        edges: list[Edge] = []
        # найти source строку
        source = None
        for child in node.children:
            if child.type == "string":
                source = _node_text(child, self._source).strip('"').strip("'")
                break
        if source:
            edges.append(self._edge(
                "file", f"file:{module_name}",
                "module", f"module:{source}",
                "imports", line_number=_line_of(node, self._source),
                attributes={"source": source},
            ))
        return edges

    def _parse_export(self, node, module_name: str) -> list[Edge]:
        edges: list[Edge] = []
        edges.append(self._edge(
            "file", f"file:{module_name}",
            "module", f"module:{module_name}.exports",
            "exports", line_number=_line_of(node, self._source),
        ))
        return edges

    # --- regex fallback ----------------------------------------------------

    def _parse_regex_fallback(self, result: ParserResult) -> None:
        module_name = self._module_name_from_path(self._file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(self._source.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", self._source, 1, mod_sym.end_line, symbol_name=module_name))

        # функции / стрелочные / классы — эвристика по строкам
        for i, line in enumerate(self._source.splitlines(), start=1):
            stripped = line.strip()
            m = re.match(r"(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", stripped)
            if m:
                name = m.group(1)
                result.symbols.append(self._symbol("function", name, qualified_name=f"{module_name}.{name}", start_line=i, end_line=i))
                result.chunks.append(self._chunk("function", line, i, i, symbol_name=name))
            m = re.match(r"class\s+([A-Za-z_$][\w$]*)", stripped)
            if m:
                name = m.group(1)
                result.symbols.append(self._symbol("class", name, qualified_name=f"{module_name}.{name}", start_line=i, end_line=i))
                result.chunks.append(self._chunk("class", line, i, i, symbol_name=name))
            for url in _URL_RE.findall(line):
                result.edges.append(self._edge("file", f"file:{module_name}", "endpoint", f"http:{url}", "frontend_calls", confidence=0.5, confirmed=False, attributes={"url": url}))
