from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from jose import JWTError, jwt
from datetime import datetime, timezone, timedelta
import uuid

from app.core.database import get_db
from app.core.security import (
    hash_password,
    verify_password,
    password_needs_rehash,
    create_access_token,
    create_refresh_token,
    revoke_access_token,
    get_token_claims,
)
from app.core.rate_limit import check_rate_limit, revoke_token, is_token_revoked
from app.core.password_check import is_password_pwned
from app.core.sessions import issue_session_tokens, revoke_session_by_jti, revoke_session_by_id, utcnow_naive
from app.core.config import settings
from app.core.client_ip import client_ip
from app.core.crypto_util import dummy_password_hash
from app.models.user import User
from app.models.session import UserSession
from app.schemas.auth import UserRegister, UserLogin, Token
from app.core.auth_cookies import (
    REFRESH_COOKIE_NAME,
    set_refresh_cookie,
    clear_refresh_cookie,
)

router = APIRouter()
_bearer = HTTPBearer()

LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SECONDS = 5 * 60
REGISTER_RATE_LIMIT = 10
REGISTER_RATE_WINDOW_SECONDS = 60 * 60
REFRESH_RATE_LIMIT = 30
REFRESH_RATE_WINDOW_SECONDS = 5 * 60


def _token_response(access: str, refresh: str, response: Response) -> dict:
    """Access in JSON body; refresh only in httpOnly cookie (not readable by JS)."""
    set_refresh_cookie(response, refresh)
    return {
        "access_token": access,
        "token_type": "bearer",
    }


@router.post("/register", response_model=Token)
async def register(
    data: UserRegister,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    allowed = await check_rate_limit(
        f"auth_register:{client_ip(request)}", REGISTER_RATE_LIMIT, REGISTER_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много регистраций с этого адреса. Попробуйте позже.")

    result = await db.execute(select(User).where(User.username == data.username))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Не удалось зарегистрировать. Проверьте данные.")

    if await is_password_pwned(data.password):
        raise HTTPException(
            status_code=400,
            detail="Этот пароль встречается в известных утечках данных. Пожалуйста, выберите другой пароль.",
        )

    user = User(
        username=data.username,
        hashed_password=hash_password(data.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    access, refresh = await issue_session_tokens(db, user.id, request)
    return _token_response(access, refresh, response)


@router.post("/login", response_model=Token)
async def login(
    data: UserLogin,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    allowed = await check_rate_limit(
        f"auth_login:{client_ip(request)}", LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много попыток входа. Попробуйте позже.")

    result = await db.execute(select(User).where(User.username == data.username))
    user = result.scalar_one_or_none()

    # Always run a bcrypt check (dummy hash if no user) so timing does not
    # leak whether the username exists.
    stored = user.hashed_password if user else dummy_password_hash()
    ok = verify_password(data.password, stored)
    if not user or not ok:
        raise HTTPException(status_code=401, detail="Неверный username или пароль")

    if password_needs_rehash(user.hashed_password):
        user.hashed_password = hash_password(data.password)
        await db.commit()

    access, refresh = await issue_session_tokens(db, user.id, request)
    return _token_response(access, refresh, response)


@router.post("/refresh", response_model=Token)
async def refresh_tokens(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Rotate access+refresh. Refresh token **only** from httpOnly cookie.

    Body refresh_token is no longer accepted (P0 security: closes XSS / localStorage
    exfiltration path). Frontend must send credentials: 'include' and empty body.

    Reuse of an already-rotated refresh (revoked jti) kills the session family
    identified by `sid` — stolen-refresh replay must not mint a parallel session.
    """
    allowed = await check_rate_limit(
        f"auth_refresh:{client_ip(request)}", REFRESH_RATE_LIMIT, REFRESH_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много обновлений токена")

    raw = (request.cookies.get(REFRESH_COOKIE_NAME) or "").strip() or None
    if not raw:
        raise HTTPException(401, "Недействительный refresh-токен")

    try:
        payload = jwt.decode(
            raw,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
        )
    except JWTError:
        raise HTTPException(401, "Недействительный refresh-токен")

    if payload.get("typ") != "refresh":
        raise HTTPException(401, "Недействительный refresh-токен")

    refresh_jti = payload.get("jti")
    sub = payload.get("sub")
    if not refresh_jti or not sub:
        raise HTTPException(401, "Недействительный refresh-токен")

    if await is_token_revoked(refresh_jti):
        sid = payload.get("sid")
        if sid is not None:
            try:
                await revoke_session_by_id(db, int(sid))
            except (TypeError, ValueError):
                pass
        clear_refresh_cookie(response)
        raise HTTPException(401, "Refresh-токен отозван")

    res = await db.execute(
        select(UserSession).where(
            UserSession.refresh_jti == refresh_jti,
            UserSession.user_id == int(sub),
        )
    )
    session_row = res.scalar_one_or_none()
    if not session_row or session_row.revoked_at is not None:
        clear_refresh_cookie(response)
        raise HTTPException(401, "Сессия не найдена или отозвана")

    exp = payload.get("exp")
    if exp:
        ttl = max(1, int(exp - datetime.now(timezone.utc).timestamp()))
        await revoke_token(refresh_jti, ttl)
    if session_row.jti:
        await revoke_token(session_row.jti, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)

    new_access_jti = uuid.uuid4().hex
    new_refresh_jti = uuid.uuid4().hex
    access = create_access_token(sub, jti=new_access_jti)
    refresh = create_refresh_token(sub, jti=new_refresh_jti, session_id=session_row.id)

    session_row.jti = new_access_jti
    session_row.refresh_jti = new_refresh_jti
    session_row.last_seen_at = utcnow_naive()
    session_row.expires_at = utcnow_naive() + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )
    await db.commit()

    return _token_response(access, refresh, response)


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
    db: AsyncSession = Depends(get_db),
):
    """Always clear refresh cookie. Revoke access/session when Bearer or cookie present.

    Does not require a valid access token — expired access + live cookie must
    still be able to log out (otherwise the client is stuck logged-in via refresh).
    """
    if credentials and credentials.credentials:
        await revoke_access_token(credentials.credentials)
        claims = get_token_claims(credentials.credentials)
        if claims and claims.get("jti"):
            await revoke_session_by_jti(db, claims["jti"])

    # Refresh cookie: revoke session family + clear cookie for this browser
    raw = (request.cookies.get(REFRESH_COOKIE_NAME) or "").strip()
    if raw:
        c = get_token_claims(raw)
        if c and c.get("jti"):
            await revoke_session_by_jti(db, c["jti"])

    clear_refresh_cookie(response)
    return None
