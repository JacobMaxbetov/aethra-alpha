"""Лёгкие парсеры: HTML, CSS, YAML, TOML/INI, Markdown, Bash, WASM metadata.

Никаких тяжелых зависимостей — stdlib + beautifulsoup4 + PyYAML (уже в среде).
"""

from __future__ import annotations

import configparser
import re
import tomllib
from html.parser import HTMLParser
from typing import Optional

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None  # type: ignore

from ..hashing import read_file_text
from .base import BaseParser, Chunk, Edge, ParserResult, Symbol


# =====================================================================
# HTML
# =====================================================================

class _HtmlLinkCollector(HTMLParser):
    """Сборка ссылок на статику и data-act атрибутов из HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []  # (tag, href/src)
        self.data_acts: list[tuple[str, str]] = []  # (element, value)
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        attr_dict = dict(attrs)
        for attr in ("href", "src"):
            if attr in attr_dict:
                self.links.append((tag, attr_dict[attr]))
        if "data-act" in attr_dict:
            self.data_acts.append((tag, attr_dict["data-act"]))
        if tag == "script" and "src" in attr_dict:
            self.scripts.append(attr_dict["src"])


class HtmlParser(BaseParser):
    language = "html"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        collector = _HtmlLinkCollector()
        try:
            collector.feed(content)
        except Exception:
            pass

        for tag, url in collector.links:
            result.edges.append(self._edge(
                "file", f"file:{module_name}",
                "resource", f"resource:{url}",
                "references", line_number=1,
                attributes={"tag": tag, "url": url},
            ))
        for tag, value in collector.data_acts:
            result.edges.append(self._edge(
                "file", f"file:{module_name}",
                "ui_action", f"ui:{value}",
                "references", line_number=1,
                attributes={"tag": tag, "data_act": value},
            ))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".html"):
            rel = rel[:-5]
        return rel.replace("/", ".")


# =====================================================================
# CSS
# =====================================================================

_CLASS_RE = re.compile(r"\.([A-Za-z0-9_-]+)")


class CssParser(BaseParser):
    language = "css"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        classes = sorted(set(_CLASS_RE.findall(content)))
        for cls in classes[:200]:  # ограничение, чтобы не раздувать индекс
            result.symbols.append(self._symbol(
                "class", cls,
                qualified_name=f"{module_name}.{cls}",
                signature=f".{cls}",
                start_line=1, end_line=1,
                attributes={"selector": f".{cls}"},
            ))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".css"):
            rel = rel[:-4]
        return rel.replace("/", ".")


# =====================================================================
# YAML
# =====================================================================

class YamlParser(BaseParser):
    language = "yaml"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        data = None
        if yaml is not None:
            try:
                data = yaml.safe_load(content)
            except Exception:
                data = None
        if isinstance(data, dict):
            for key, value in data.items():
                result.symbols.append(self._symbol(
                    "config_var", str(key),
                    qualified_name=f"{module_name}.{key}",
                    signature=f"{key}: ...",
                    start_line=1, end_line=1,
                    attributes={"value_type": type(value).__name__},
                ))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith((".yml", ".yaml")):
            rel = rel.rsplit(".", 1)[0]
        return rel.replace("/", ".").replace("-", "_")


# =====================================================================
# TOML / INI
# =====================================================================

class TomlIniParser(BaseParser):
    language = "toml"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        is_toml = file_path.endswith(".toml")
        try:
            if is_toml:
                data = tomllib.loads(content)
            else:
                cp = configparser.ConfigParser()
                cp.read_string(content)
                data = {s: dict(cp.items(s)) for s in cp.sections()}
        except Exception:
            data = {}

        if isinstance(data, dict):
            for section, values in data.items():
                if isinstance(values, dict):
                    for key, value in values.items():
                        result.symbols.append(self._symbol(
                            "config_var", f"{section}.{key}",
                            qualified_name=f"{module_name}.{section}.{key}",
                            signature=f"{key} = {value}",
                            start_line=1, end_line=1,
                            attributes={"section": section, "value": str(value)},
                        ))
                else:
                    result.symbols.append(self._symbol(
                        "config_var", str(section),
                        qualified_name=f"{module_name}.{section}",
                        signature=f"{section} = ...",
                        start_line=1, end_line=1,
                    ))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        for ext in (".toml", ".ini", ".cfg"):
            if rel.endswith(ext):
                rel = rel[: -len(ext)]
                break
        return rel.replace("/", ".").replace("-", "_")


# =====================================================================
# Markdown
# =====================================================================

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$", re.MULTILINE)


class MarkdownParser(BaseParser):
    language = "markdown"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        lines = content.splitlines()
        current_heading = None
        current_start = 1
        for i, line in enumerate(lines, start=1):
            m = _HEADING_RE.match(line)
            if m:
                # закрыть предыдущий раздел
                if current_heading is not None:
                    section_text = "\n".join(lines[current_start - 1:i - 1])
                    result.symbols.append(self._symbol(
                        "doc_section", current_heading,
                        qualified_name=f"{module_name}#{current_heading}",
                        signature=f"## {current_heading}",
                        start_line=current_start, end_line=i - 1,
                    ))
                    result.chunks.append(self._chunk("doc_section", section_text, current_start, i - 1, symbol_name=current_heading))
                current_heading = m.group(2).strip()
                current_start = i
        # последний раздел
        if current_heading is not None:
            section_text = "\n".join(lines[current_start - 1:])
            result.symbols.append(self._symbol(
                "doc_section", current_heading,
                qualified_name=f"{module_name}#{current_heading}",
                signature=f"## {current_heading}",
                start_line=current_start, end_line=len(lines),
            ))
            result.chunks.append(self._chunk("doc_section", section_text, current_start, len(lines), symbol_name=current_heading))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".md"):
            rel = rel[:-3]
        return rel.replace("/", ".").replace("-", "_")


# =====================================================================
# Bash
# =====================================================================

_FUNC_RE = re.compile(r"^(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{", re.MULTILINE)


class BashParser(BaseParser):
    language = "bash"

    def parse(self, file_path: str, content: str) -> ParserResult:
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=len(content.splitlines()),
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", content, 1, mod_sym.end_line, symbol_name=module_name))

        for m in _FUNC_RE.finditer(content):
            name = m.group(1)
            start_line = content[: m.start()].count("\n") + 1
            result.symbols.append(self._symbol(
                "function", name,
                qualified_name=f"{module_name}.{name}",
                signature=f"{name}()",
                start_line=start_line, end_line=start_line,
            ))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".sh"):
            rel = rel[:-3]
        return rel.replace("/", ".").replace("-", "_")


# =====================================================================
# WASM metadata
# =====================================================================

class WasmMetadataParser(BaseParser):
    language = "wasm_metadata"

    def parse(self, file_path: str, content: str) -> ParserResult:
        """content — не используется; файл читается как байты извне."""
        result = ParserResult(language=self.language)
        module_name = self._module_name(file_path)
        mod_sym = self._symbol(
            "module", module_name,
            qualified_name=module_name,
            signature=f"module {module_name}",
            start_line=1, end_line=1,
            attributes={"binary": True},
        )
        result.symbols.append(mod_sym)
        result.chunks.append(self._chunk("module", "", 1, 1, symbol_name=module_name, attributes={"binary": True}))
        return result

    def _module_name(self, file_path: str) -> str:
        rel = file_path.replace("\\", "/")
        if rel.endswith(".wasm"):
            rel = rel[:-5]
        return rel.replace("/", ".").replace("-", "_")
