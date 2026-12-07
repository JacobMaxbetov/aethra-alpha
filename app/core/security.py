import uuid
from datetime import datetime, timedelta, timezone
from jose import JWTError, jwt
from .config import settings
from .rate_limit import revoke_token, is_token_revoked
from .crypto_util import (
    hash_password_tagged,
    verify_password_tagged,
    needs_rehash,
)


def hash_password(password: str) -> str:
    return hash_password_tagged(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return verify_password_tagged(plain_password, hashed_password)


def password_needs_rehash(hashed_password: str) -> bool:
    return needs_rehash(hashed_password)


def create_access_token(subject: str, *, jti: str | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "typ": "access",
        "jti": jti or uuid.uuid4().hex,
    }
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(
    subject: str, *, jti: str | None = None, session_id: int | None = None
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "typ": "refresh",
        "jti": jti or uuid.uuid4().hex,
    }
    if session_id is not None:
        to_encode["sid"] = int(session_id)
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_token_pair(subject: str) -> tuple[str, str, str, str]:
    """access + refresh; returns (access, refresh, access_jti, refresh_jti)."""
    access_jti = uuid.uuid4().hex
    refresh_jti = uuid.uuid4().hex
    access = create_access_token(subject, jti=access_jti)
    refresh = create_refresh_token(subject, jti=refresh_jti)
    return access, refresh, access_jti, refresh_jti


async def decode_access_token(token: str):
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
        )
        if payload.get("typ") == "refresh":
            return None  # refresh нельзя использовать как Bearer access
        jti = payload.get("jti")
        if jti and await is_token_revoked(jti):
            return None
        user_id = payload.get("sub")
        return int(user_id) if user_id else None
    except JWTError:
        return None


def get_token_claims(token: str) -> dict | None:
    """Достаёт claims (в первую очередь jti/exp) из токена, не проверяя
    revocation-список — используется там, где нам нужны сырые данные самого
    токена, а не аутентификация запроса им."""
    try:
        return jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"verify_exp": False},
        )
    except JWTError:
        return None


async def revoke_access_token(token: str) -> None:
    """Logout: достаёт jti/exp из токена и кладёт jti в блэклист на
    оставшееся до exp время."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"verify_exp": False},
        )
    except JWTError:
        return
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or not exp:
        return
    ttl = int(exp - datetime.now(timezone.utc).timestamp())
    await revoke_token(jti, ttl)
