"""Конфигурация индексатора Aethra Project Intelligence.

Читается из `.env` самого индексатора (tools/project-intelligence/.env),
НЕ из `.env` проекта Aethra (который содержит секреты и никогда не читается).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_repo_root() -> str:
    """Корень репозитория Aethra: каталог, содержащий tools/project-intelligence."""
    here = Path(__file__).resolve()
    # tools/project-intelligence/config.py -> родительского уровня три вверх = корень репозитория
    return str(here.parents[2])


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8",
                                      env_prefix="PI_", extra="ignore")

    repo_root: str = Field(default_factory=_default_repo_root)
    db_path: str = "tools/project-intelligence/index_store.db"
    qdrant_storage: str = "tools/project-intelligence/qdrant_storage"
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2"
    embedding_cache_dir: str = "/root/.cache/huggingface"
    context_budget_tokens: int = 8000
    context_max_tokens: int = 32000
    max_file_size: int = 2 * 1024 * 1024
    parse_timeout_seconds: int = 30
    log_level: str = "INFO"
    semantic_search: bool = True
    auto_incremental: bool = True

    @property
    def db_abs_path(self) -> str:
        p = Path(self.db_path)
        if p.is_absolute():
            return str(p)
        return str(Path(self.repo_root) / p)

    @property
    def qdrant_storage_abs(self) -> str:
        p = Path(self.qdrant_storage)
        if p.is_absolute():
            return str(p)
        return str(Path(self.repo_root) / p)


@lru_cache()
def get_settings() -> Settings:
    return Settings()
