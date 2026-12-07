"""Реестр парсеров: определяет язык файла и подбирает парсер."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .parsers.base import BaseParser, ParserResult
from .parsers.lightweight import (
    BashParser,
    CssParser,
    HtmlParser,
    MarkdownParser,
    TomlIniParser,
    WasmMetadataParser,
    YamlParser,
)
from .parsers.python import PythonParser
from .parsers.javascript import JavascriptParser

# Расширение -> язык
EXTENSION_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".ini": "toml",
    ".cfg": "toml",
    ".md": "markdown",
    ".sh": "bash",
    ".wasm": "wasm_metadata",
}

# Язык -> парсер
PARSERS: dict[str, type[BaseParser]] = {
    "python": PythonParser,
    "javascript": JavascriptParser,
    "html": HtmlParser,
    "css": CssParser,
    "yaml": YamlParser,
    "toml": TomlIniParser,
    "markdown": MarkdownParser,
    "bash": BashParser,
    "wasm_metadata": WasmMetadataParser,
}

# Языки, которые парсятся как текст (не бинарные)
TEXT_LANGUAGES = {
    "python", "javascript", "html", "css", "yaml", "toml", "markdown", "bash",
}


@dataclass
class FileRef:
    path: str
    rel_path: str
    language: str
    is_binary: bool
    parser: Optional[type[BaseParser]]


def detect_language(file_path: str) -> Optional[str]:
    """Определить язык по расширению файла."""
    lower = file_path.lower()
    for ext, lang in EXTENSION_LANGUAGE.items():
        if lower.endswith(ext):
            return lang
    return None


def parser_for(language: str) -> Optional[type[BaseParser]]:
    return PARSERS.get(language)


def parse_file(file_path: str, rel_path: str, content: str, language: str) -> ParserResult:
    """Разобрать файл подходящим парсером."""
    parser_cls = PARSERS.get(language)
    if parser_cls is None:
        # без парсера — модульный чанк только
        result = ParserResult(language=language)
        mod = result  # placeholder
        result.symbols.append(
            _make_module_symbol(language, rel_path, content)
        )
        result.chunks.append(
            _make_module_chunk(language, rel_path, content)
        )
        return result
    parser = parser_cls()
    # парсеру передаём относительный путь, чтобы имена модулей/символов
    # формировались от корня репозитория (а не от абсолютного пути на диске)
    return parser.parse(rel_path, content)


def _make_module_symbol(language: str, rel_path: str, content: str):
    from .parsers.base import Symbol
    module_name = rel_path.replace("\\", "/")
    for ext in (".py", ".js", ".mjs", ".cjs", ".html", ".htm", ".css", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".md", ".sh", ".wasm"):
        if module_name.endswith(ext):
            module_name = module_name[: -len(ext)]
            break
    module_name = module_name.replace("/", ".").replace("-", "_")
    return Symbol(
        symbol_type="module",
        name=module_name,
        qualified_name=module_name,
        signature=f"module {module_name}",
        start_line=1,
        end_line=len(content.splitlines()),
        language=language,
    )


def _make_module_chunk(language: str, rel_path: str, content: str):
    from .parsers.base import Chunk
    module_name = rel_path.replace("\\", "/")
    for ext in (".py", ".js", ".mjs", ".cjs", ".html", ".htm", ".css", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".md", ".sh", ".wasm"):
        if module_name.endswith(ext):
            module_name = module_name[: -len(ext)]
            break
    module_name = module_name.replace("/", ".").replace("-", "_")
    return Chunk(
        chunk_type="module",
        content=content,
        start_line=1,
        end_line=len(content.splitlines()),
        symbol_name=module_name,
    )
