"""Хеширование файлов и утилиты файловой системы для инкрементальной индексации.

Все операции только на чтение. Не исполняет и не импортирует целевой код.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Optional

CHUNK_SIZE = 1 << 20  # 1 MiB


@dataclass(frozen=True)
class FileStats:
    """Метаданные файла (только для предварительной фильтрации)."""

    size_bytes: int
    mtime_ns: int


def compute_sha256_bytes(data: bytes) -> str:
    """SHA-256 хеш произвольных байтов."""
    return hashlib.sha256(data).hexdigest()


def compute_sha256(path: str | os.PathLike[str]) -> str:
    """SHA-256 хеш содержимого файла по пути.

    Читает файл потоково, чтобы не держать большие файлы в памяти.
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK_SIZE), b""):
            h.update(block)
    return h.hexdigest()


def file_stats(path: str | os.PathLike[str]) -> FileStats:
    """Размер и время модификации файла."""
    st = os.stat(path)
    return FileStats(size_bytes=st.st_size, mtime_ns=st.st_mtime_ns)


def read_file_bytes(path: str | os.PathLike[str], max_size: int = 2 * 1024 * 1024) -> bytes:
    """Прочитать файл в байты с защитой от слишком больших файлов.

    BINARY-файлы (WASM и т.п.) читаются целиком как байты без декодирования.
    """
    size = os.path.getsize(path)
    if size > max_size:
        raise ValueError(f"файл превышает лимит {max_size} байт: {path}")
    with open(path, "rb") as f:
        return f.read()


def read_file_text(
    path: str | os.PathLike[str],
    max_size: int = 2 * 1024 * 1024,
    encoding: str = "utf-8",
) -> str:
    """Прочитать текстовый файл с безопасным декодированием UTF-8 (errors='replace')."""
    data = read_file_bytes(path, max_size=max_size)
    return data.decode(encoding, errors="replace")


def is_binary(path: str | os.PathLike[str]) -> bool:
    """Эвристическое определение бинарного файла по первому чанку."""
    try:
        with open(path, "rb") as f:
            chunk = f.read(4096)
    except OSError:
        return True
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False
