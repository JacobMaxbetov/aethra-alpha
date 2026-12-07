"""Bookkeeping для UserSession — выдача/отзыв access+refresh."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_token_claims, create_access_token, create_refresh_token
from app.core.config import settings
from app.core.client_ip import client_ip
from app.models.session import UserSession


def utcnow_naive() -> datetime:
    """UTC now as naive datetime — matches TIMESTAMP WITHOUT TIME ZONE columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive_utc(dt: datetime) -> datetime:
    """Normalize aware/naive datetimes for safe subtraction (SQLite returns naive)."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _ttl_until(expires_at: datetime | None, now: datetime | None = None) -> int:
    if expires_at is None:
        return 86400
    now = now or utcnow_naive()
    seconds = int((_as_naive_utc(expires_at) - _as_naive_utc(now)).total_seconds())
    return max(1, seconds)


def describe_device(request: Request | None) -> str | None:
    if request is None:
        return None
    ua = request.headers.get("user-agent", "")
    if not ua:
        return None

    browser = "Браузер"
    if "Firefox/" in ua:
        browser = "Firefox"
    elif "Edg/" in ua:
        browser = "Edge"
    elif "Chrome/" in ua:
        browser = "Chrome"
    elif "Safari/" in ua:
        browser = "Safari"

    os_name = "ОС"
    if "Mac OS X" in ua:
        os_name = "macOS"
    elif "Windows" in ua:
        os_name = "Windows"
    elif "Android" in ua:
        os_name = "Android"
    elif "Linux" in ua:
        os_name = "Linux"
    elif "iPhone" in ua or "iPad" in ua:
        os_name = "iOS"

    return f"{browser} · {os_name}"


async def issue_session_tokens(
    db: AsyncSession,
    user_id: int,
    request: Request | None,
) -> tuple[str, str]:
    """Create session row first (so refresh JWT can carry sid), then tokens.

    sid lets /auth/refresh kill the whole family on refresh-token reuse.
    """
    access_jti = uuid.uuid4().hex
    refresh_jti = uuid.uuid4().hex
    expires_at = utcnow_naive() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    session_row = UserSession(
        user_id=user_id,
        jti=access_jti,
        refresh_jti=refresh_jti,
        device_label=describe_device(request),
        # Use client_ip so behind a trusted proxy we store the real client,
        # not the proxy TCP peer (matches rate-limit / audit trail).
        ip_address=client_ip(request) if request is not None else None,
        expires_at=expires_at,
    )
    db.add(session_row)
    await db.flush()
    access = create_access_token(str(user_id), jti=access_jti)
    refresh = create_refresh_token(str(user_id), jti=refresh_jti, session_id=session_row.id)
    await db.commit()
    return access, refresh


async def record_session(
    db: AsyncSession,
    user_id: int,
    access_token: str,
    request: Request | None,
    *,
    refresh_jti: str | None = None,
) -> None:
    """Legacy helper — prefer issue_session_tokens for new logins."""
    claims = get_token_claims(access_token)
    if not claims or not claims.get("jti"):
        return

    expires_at = utcnow_naive() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    session_row = UserSession(
        user_id=user_id,
        jti=claims["jti"],
        refresh_jti=refresh_jti,
        device_label=describe_device(request),
        ip_address=client_ip(request) if request is not None else None,
        expires_at=expires_at,
    )
    db.add(session_row)
    await db.commit()


async def revoke_session_by_jti(db: AsyncSession, jti: str) -> None:
    """Помечает сессию revoked и кладёт access+refresh jti в blacklist."""
    from app.core.rate_limit import revoke_token

    result = await db.execute(select(UserSession).where(UserSession.jti == jti))
    row = result.scalar_one_or_none()
    if not row:
        result = await db.execute(select(UserSession).where(UserSession.refresh_jti == jti))
        row = result.scalar_one_or_none()
    if not row:
        return

    now = utcnow_naive()
    row.revoked_at = now
    await db.commit()

    ttl = _ttl_until(row.expires_at, now)
    if row.jti:
        await revoke_token(row.jti, ttl)
    if row.refresh_jti:
        await revoke_token(row.refresh_jti, ttl)


async def revoke_session_by_id(db: AsyncSession, session_id: int) -> None:
    from app.core.rate_limit import revoke_token

    result = await db.execute(select(UserSession).where(UserSession.id == int(session_id)))
    row = result.scalar_one_or_none()
    if not row:
        return
    now = utcnow_naive()
    if not row.revoked_at:
        row.revoked_at = now
        await db.commit()
    ttl = _ttl_until(row.expires_at, now)
    if row.jti:
        await revoke_token(row.jti, ttl)
    if row.refresh_jti:
        await revoke_token(row.refresh_jti, ttl)
