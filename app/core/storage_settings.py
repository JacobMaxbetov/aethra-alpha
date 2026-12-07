"""Настройки media offload (Sprint D2). Подмешиваются в app.core.config.Settings."""
from __future__ import annotations

import os


def worker_type() -> str:
    v = (os.getenv("WORKER_TYPE") or "app").strip().lower()
    if v not in ("app", "storage", "auto"):
        return "app"
    return v


def storage_peer_url() -> str:
    return (os.getenv("STORAGE_PEER_URL") or "").rstrip("/")


def storage_peer_token() -> str:
    return os.getenv("STORAGE_PEER_TOKEN") or ""


def storage_data_dir() -> str:
    return os.getenv("STORAGE_DATA_DIR") or "app/data/media"


def storage_listen_host() -> str:
    return os.getenv("STORAGE_LISTEN_HOST") or "0.0.0.0"


def storage_listen_port() -> int:
    try:
        return int(os.getenv("STORAGE_LISTEN_PORT") or "9100")
    except ValueError:
        return 9100


def media_local_dir() -> str:
    """Локальный staging / fallback на app-ноде."""
    return os.getenv("MEDIA_LOCAL_DIR") or "app/data/media"
