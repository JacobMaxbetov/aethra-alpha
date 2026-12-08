from contextlib import asynccontextmanager
from fastapi import FastAPI
import logging
import asyncio
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.routers import auth, chats, messages, mls, users, key_packages
from app.routers.channels import router as channels_router
from app.routers.websocket import router as ws_router
from app.routers.history_keys import router as history_keys_router
from app.routers.recovery import router as recovery_router
from app.routers.qr_login import router as qr_login_router
from app.routers.media import router as media_router
from app.routers.push import router as push_router
from app.routers.ops import router as ops_router
from app.core import metrics
from app.core.observability import (
    REQUEST_ID_HEADER,
    configure_logging,
    request_id_ctx,
    sanitize_request_id,
)

import os as _os_docs

log = logging.getLogger("aethra.main")

# Structured-enough default logging; uvicorn already configures its own loggers.
# LOG_FORMAT=json → one JSON object per line (request_id included).
configure_logging()

# Swagger/OpenAPI: по умолчанию выключены (карта API не торчит анонимно).
# Локально: ENABLE_DOCS=true docker compose ... или в .env
_ENABLE_DOCS = _os_docs.getenv("ENABLE_DOCS", "false").lower() in ("1", "true", "yes")
# In production set MIGRATIONS_REQUIRED=true so a failed migration stops startup
# instead of serving against an old schema.
_MIGRATIONS_REQUIRED = _os_docs.getenv("MIGRATIONS_REQUIRED", "false").lower() in ("1", "true", "yes")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / graceful shutdown (replaces deprecated on_event)."""
    bg_tasks: list[asyncio.Task] = []
    try:
        await _run_alembic_upgrade()
        log.info("Aethra Server started successfully (schema: alembic upgrade head)")
    except Exception as e:
        if _MIGRATIONS_REQUIRED:
            log.error("Database migration failed (MIGRATIONS_REQUIRED=true): %s", e)
            raise
        log.warning("Database migration warning: %s", e)

    try:
        from app.ws_manager import manager as _ws_manager
        await _ws_manager.start()
    except Exception as e:
        log.warning("WS manager start: %s", e)

    try:
        from app.core.storage_settings import worker_type, storage_peer_url
        if worker_type() in ("app", "auto") and storage_peer_url():
            from app.services.media_transfer import transfer_loop
            bg_tasks.append(asyncio.create_task(transfer_loop(60.0)))
            log.info("media transfer loop scheduled (STORAGE_PEER_URL set)")
        else:
            log.info("media transfer loop idle (no STORAGE_PEER_URL or non-app worker)")
    except Exception as e:
        log.warning("media transfer loop: %s", e)

    try:
        from app.services.message_expiry import expiry_loop
        bg_tasks.append(asyncio.create_task(expiry_loop()))
        log.info("message expiry loop scheduled")
    except Exception as e:
        log.warning("message expiry loop: %s", e)

    app.state.bg_tasks = bg_tasks
    yield

    # shutdown
    for task in getattr(app.state, "bg_tasks", []) or []:
        task.cancel()
    for task in getattr(app.state, "bg_tasks", []) or []:
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    try:
        from app.ws_manager import manager as _ws_manager
        await _ws_manager.stop()
        log.info("WS manager stopped")
    except Exception as e:
        log.warning("WS manager stop: %s", e)


app = FastAPI(
    title="Aethra Server",
    lifespan=lifespan,
    version="0.1.0",
    docs_url="/docs" if _ENABLE_DOCS else None,
    redoc_url="/redoc" if _ENABLE_DOCS else None,
    openapi_url="/openapi.json" if _ENABLE_DOCS else None,
)

# Лимит тела запроса (Content-Length). Защита от гигантских JSON без чтения body.
# JSON API: 2 MiB. Media/storage uploads: 25 MiB (must match media.MAX_UPLOAD_BYTES).
_MAX_BODY_BYTES = int(_os_docs.getenv("MAX_BODY_BYTES", str(2 * 1024 * 1024)))
_MAX_MEDIA_BYTES = int(_os_docs.getenv("MAX_MEDIA_BYTES", str(25 * 1024 * 1024)))


# Баг #5 fix: allow_origins=["*"] несовместим с allow_credentials=True.
# Origins читаются из настроек (задай ALLOWED_ORIGINS в .env).
from app.core.config import settings as _settings
_allowed_origins = [o.strip() for o in _settings.ALLOWED_ORIGINS.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With"],
    expose_headers=["Content-Length", "Content-Type", REQUEST_ID_HEADER]
)

# CSP: crypto JS + Tailwind are self-hosted (static aethra-tailwind.css / aethra-app.css).
# No CDN scripts; no style-src 'unsafe-inline' (styles externalized).
# No Google Fonts (system stack only).
# connect-src: 'self' only (same-origin HTTP + WS). HIBP is server-side.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self'; "
    "font-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "manifest-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'; "
    "upgrade-insecure-requests"
)


class _BodyTooLarge(Exception):
    pass


def _body_limit_for_path(path: str) -> int:
    p = path or ""
    if p.rstrip("/").endswith("/media/upload") or "/storage/objects/" in p:
        return _MAX_MEDIA_BYTES
    return _MAX_BODY_BYTES


@app.middleware("http")
async def _limit_body_size(request, call_next):
    if request.method not in ("POST", "PUT", "PATCH"):
        return await call_next(request)

    limit = _body_limit_for_path(request.url.path)
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            n = int(cl)
        except ValueError:
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length"})
        if n > limit:
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=413,
                content={"detail": f"Тело запроса слишком большое (макс. {limit} байт)"},
            )
        return await call_next(request)

    # No Content-Length (chunked): count bytes as they arrive.
    received = 0
    orig_receive = request.receive

    async def limited_receive():
        nonlocal received
        message = await orig_receive()
        if message.get("type") == "http.request":
            received += len(message.get("body") or b"")
            if received > limit:
                raise _BodyTooLarge()
        return message

    request._receive = limited_receive
    try:
        return await call_next(request)
    except _BodyTooLarge:
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=413,
            content={"detail": f"Тело запроса слишком большое (макс. {limit} байт)"},
        )


@app.middleware("http")
async def _security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    response.headers["Content-Security-Policy"] = _CSP
    # HSTS only when we are (or sit behind) HTTPS. COOKIE_SECURE is the same
    # signal used for the refresh cookie; set both true in production.
    # Emitting HSTS on plain HTTP can pin a host if a client later hits HTTPS
    # on the same name — avoid that on local/dev.
    if bool(_settings.COOKIE_SECURE):
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains"
        )
    return response


@app.middleware("http")
async def _request_context(request, call_next):
    """Request ID (propagate or generate) + access log + basic HTTP metrics.

    Registered last → outermost, so the id is visible to every inner
    middleware/handler log line and is set on all responses (including 4xx/5xx
    produced by the body-limit middleware).
    """
    import time
    import uuid

    rid = sanitize_request_id(request.headers.get(REQUEST_ID_HEADER)) or uuid.uuid4().hex
    token = request_id_ctx.set(rid)
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers[REQUEST_ID_HEADER] = rid
        return response
    finally:
        duration_ms = (time.perf_counter() - start) * 1000.0
        metrics.incr("http_requests_total")
        metrics.incr("http_request_duration_ms_sum", duration_ms)
        if status >= 500:
            metrics.incr("http_5xx_total")
        elif status >= 400:
            metrics.incr("http_4xx_total")
        path = request.url.path
        level = logging.DEBUG if (path.startswith("/static") or path == "/favicon.ico") else logging.INFO
        log.log(
            level,
            "%s %s -> %s (%.1f ms)",
            request.method,
            path,
            status,
            duration_ms,
        )
        request_id_ctx.reset(token)


# === СТАТИКА ===
#
# ВАЖНО: маршрут для .wasm нужно зарегистрировать ДО app.mount("/static", ...),
# иначе Starlette обходит routes в порядке регистрации и, когда и Route, и Mount
# возвращают Match.FULL, первым срабатывает Mount. StaticFiles не находит файл →
# бросает HTTPException(404) → FastAPI отвечает JSON вместо бинарника.
# Регистрируя Route первым, мы гарантируем что он выиграет «гонку» Match.FULL.
import os as _os

@app.get("/static/openmls_wasm_bg.wasm")
async def serve_wasm():
    wasm_path = "app/static/openmls_wasm_bg.wasm"
    if not _os.path.isfile(wasm_path):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=503,
            detail="WASM binary not found. Run: wasm-pack build --target web"
        )
    return FileResponse(wasm_path, media_type="application/wasm")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse("app/static/sw.js", media_type="application/javascript", headers={
        "Service-Worker-Allowed": "/",
        "Cache-Control": "no-cache, no-store, must-revalidate",
    })

@app.get("/manifest.webmanifest")
async def serve_manifest():
    return FileResponse("app/static/manifest.webmanifest", media_type="application/manifest+json")

# Critical shell assets: no-cache so CSP/CSS/JS updates are not sticky
@app.get("/static/app.js")
async def serve_app_js():
    return FileResponse(
        "app/static/app.js",
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

@app.get("/static/aethra-tailwind.css")
async def serve_tw_css():
    return FileResponse(
        "app/static/aethra-tailwind.css",
        media_type="text/css; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

@app.get("/static/aethra-app.css")
async def serve_app_css():
    return FileResponse(
        "app/static/aethra-app.css",
        media_type="text/css; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

app.mount("/static", StaticFiles(directory="app/static"), name="static")

# Отдаём index.html по корню
@app.get("/")
async def serve_frontend():
    return FileResponse(
        "app/static/index.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

@app.get("/favicon.ico")
async def serve_favicon():
    return FileResponse("app/static/favicon.ico")

# === API РОУТЕРЫ ===
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(chats.router, prefix="/api/chats", tags=["chats"])
app.include_router(channels_router, prefix="/api", tags=["channels"])
app.include_router(messages.router, prefix="/api/messages", tags=["messages"])
app.include_router(ws_router, prefix="/api", tags=["websocket"])
app.include_router(users.router, prefix="/api", tags=["users"])
app.include_router(mls.router, prefix="/api")
app.include_router(key_packages.router, prefix="/api")
app.include_router(history_keys_router, prefix="/api")
app.include_router(recovery_router, prefix="/api")
app.include_router(qr_login_router, prefix="/api/auth", tags=["qr-login"])
app.include_router(media_router, prefix="/api", tags=["media"])
app.include_router(push_router, prefix="/api", tags=["push"])
app.include_router(ops_router, prefix="/api", tags=["ops"])


@app.get("/health")
async def health():
    """Liveness. Media subsystem detail is on /api/ops/media-status (OPS_TOKEN)."""
    out = {"status": "ok"}
    try:
        from app.core.storage_settings import storage_peer_url, worker_type

        out["worker_type"] = worker_type()
        out["storage_peer_configured"] = bool(storage_peer_url())
    except Exception:
        pass
    return out

@app.get("/mls-client.js")
async def serve_mls_client():
    return FileResponse("app/static/mls-client.js")


async def _needs_baseline_stamp() -> bool:
    """True, если таблицы уже есть (старый create_all), а alembic_version — нет."""
    from sqlalchemy import text
    from app.core.database import engine

    async with engine.connect() as conn:
        has_alembic_version = await conn.scalar(
            text("SELECT to_regclass('public.alembic_version')")
        )
        has_users = await conn.scalar(
            text("SELECT to_regclass('public.users')")
        )
        return has_alembic_version is None and has_users is not None


async def _run_alembic_upgrade() -> None:
    """stamp (если нужно) + upgrade head через subprocess.

    Почему не command.upgrade() в run_in_executor с open connection:
    - advisory lock держал asyncpg-соединение открытым на всё время миграции;
    - alembic/env.py внутри делает asyncio.run() + свой async engine;
    - на workers=1 это нередко выглядело как вечный «Waiting for application
      startup» после первой строки Alembic (DDL ждал/петля event loop).

    Subprocess = отдельный интерпретатор, чистый asyncio.run в env.py,
    startup uvicorn не блокируется «чужим» connection pool. Параллельный
    старт нескольких воркеров: оба могут вызвать upgrade — Alembic
    идемпотентен на уже применённых ревизиях; гонка CREATE TABLE редка и
    ловится retry ниже.
    """
    import asyncio
    import os
    import subprocess
    import sys

    def _run_alembic(args: list[str]) -> None:
        log.info("alembic %s ...", " ".join(args))
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=os.getcwd(),
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.stdout:
            log.debug("alembic stdout: %s", proc.stdout.strip())
        if proc.stderr:
            log.debug("alembic stderr: %s", proc.stderr.strip())
        if proc.returncode != 0:
            raise RuntimeError(
                f"alembic {' '.join(args)} failed rc={proc.returncode}"
            )
        log.info("alembic %s OK", " ".join(args))

    loop = asyncio.get_running_loop()

    if await _needs_baseline_stamp():
        log.info("DB has users but no alembic_version — stamping 0001_initial_schema")
        await loop.run_in_executor(
            None, lambda: _run_alembic(["stamp", "0001_initial_schema"])
        )

    last_err = None
    for attempt in range(1, 4):
        try:
            await loop.run_in_executor(
                None, lambda: _run_alembic(["upgrade", "head"])
            )
            return
        except Exception as e:
            last_err = e
            log.warning("alembic upgrade attempt %s/3: %s", attempt, e)
            await asyncio.sleep(0.5 * attempt)
    raise last_err  # type: ignore[misc]






#TODO:
#2 — DONE: схема теперь версионируется через Alembic (alembic/, см. startup_event выше).
#    Baseline-stamp для уже существующих инсталляций теперь выполняется автоматически
#    при старте (_needs_baseline_stamp), ручной команды перед деплоем больше не требуется.
#3 — DONE: inert mls-bridge subprocess path удалён. Шифрование идёт через OpenMLS-WASM
#     на клиенте; create_group() больше не запускает синхронный subprocess в async-хендлере.
#4 — DONE: Redis pub/sub WS fan-out (app/ws_manager.py); docker-compose --workers 2+