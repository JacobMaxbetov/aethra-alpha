"""Structured logging + request-ID context (M-6).

- ``request_id_ctx``: ContextVar set by the HTTP middleware in ``app/main.py``
  and included in every log line of the request (JSON and text formats).
- ``JsonFormatter``: one JSON object per line (ts, level, logger, msg,
  request_id, exc) for log shippers; ``LOG_FORMAT=text`` keeps the human format.
- ``configure_logging()``: idempotent setup; ``LOG_LEVEL`` (default INFO) and
  ``LOG_FORMAT`` (text|json) env vars.

No secrets are logged here: messages carry ids/paths only; callers must keep
tokens/payloads out of log arguments (see AGENTS.MD security baseline).
"""
from __future__ import annotations

import json
import logging
import os
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

REQUEST_ID_HEADER = "X-Request-ID"
_MAX_REQUEST_ID_LEN = 64
_ALLOWED_REQUEST_ID_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."
)


def sanitize_request_id(value: str | None) -> str | None:
    """Accept only short, log-safe ids (no CR/LF/control chars from clients)."""
    if not value:
        return None
    v = value.strip()[:_MAX_REQUEST_ID_LEN]
    if not v or any(ch not in _ALLOWED_REQUEST_ID_CHARS for ch in v):
        return None
    return v


def current_request_id() -> str:
    return request_id_ctx.get() or "-"


class RequestIdFilter(logging.Filter):
    """Inject request_id into every record so formatters can use it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id") or not record.request_id:
            record.request_id = current_request_id()
        return True


class JsonFormatter(logging.Formatter):
    """Minimal structured formatter: one JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or current_request_id(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


_CONFIGURED = False


def configure_logging() -> None:
    """Idempotent root-logger setup (uvicorn keeps its own loggers)."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True

    level = (os.getenv("LOG_LEVEL", "INFO") or "INFO").upper()
    fmt = (os.getenv("LOG_FORMAT", "text") or "text").strip().lower()

    handler = logging.StreamHandler(sys.stdout)
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s"
            )
        )
    handler.addFilter(RequestIdFilter())

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
