"""Test harness: in-memory SQLite + no Redis/network.

The app reads settings (and creates its engine) at import time, so the test
environment must be configured before any `app.*` import. Redis is replaced by
the in-process fallback for every test; HIBP and Web Push are never called.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ["SECRET_KEY"] = "test-secret-key-" + "x" * 48
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"
os.environ["REQUIRE_REDIS"] = "false"
os.environ["COOKIE_SECURE"] = "false"
os.environ["ENABLE_DOCS"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"
# Keep imports away from the repo's app/data and app/static/avatars.
os.environ["MEDIA_LOCAL_DIR"] = tempfile.mkdtemp(prefix="aethra-test-media-")

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

# Import all models before create_all(). Importing the app is the simplest way to
# guarantee every router (and therefore every model module) is loaded.
from app.core.database import Base, get_db
from app.main import app

# Explicitly import model modules that a router may only import lazily.
from app.models import (  # noqa: F401
    block,
    chat,
    chat_kick,
    media as media_model,
    message,
    mls,
    mls_key_package,
    push,
    qr_login,
    reaction,
    recovery,
    session as session_model,
    user,
)


@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture
async def db_session(session_factory):
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(session_factory):
    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    from app.core import rate_limit

    monkeypatch.setattr(rate_limit, "_get_redis", lambda: None)
    monkeypatch.setattr(rate_limit, "_REQUIRE_REDIS", False)
    rate_limit._memory_hits.clear()
    rate_limit._memory_revoked.clear()


@pytest.fixture(autouse=True)
def _no_ws_redis(monkeypatch):
    """No test should reach the real Redis; WS fan-out is optional."""
    from app.ws_manager import manager

    monkeypatch.setattr(manager, "_get_redis", lambda: None)


@pytest.fixture(autouse=True)
def _no_hibp(monkeypatch):
    import app.routers.auth as auth

    async def _not_pwned(_password: str) -> bool:
        return False

    monkeypatch.setattr(auth, "is_password_pwned", _not_pwned)


@pytest.fixture(autouse=True)
def _isolated_media_dir(tmp_path, monkeypatch):
    import app.routers.media as media_router

    d = Path(tmp_path) / "media"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(media_router, "MEDIA_DIR", d)
    return d
