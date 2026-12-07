from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.crypto_util import is_weak_secret_key


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://aethra:aethra@postgres/aethra"
    REDIS_URL: str = "redis://localhost:6379/0"

    # SECRET_KEY обязательно из .env; слабые/короткие значения отклоняются.
    SECRET_KEY: str  # no default — must be set in .env or env var

    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # short-lived access; refresh below
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    JWT_ISSUER: str = "aethra-server"
    JWT_AUDIENCE: str = "aethra-client"

    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:8000"

    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = ""
    VAPID_SUBJECT: str = "mailto:admin@aethra.local"

    # Refresh cookie (httpOnly). Secure=true in production (HTTPS).
    # true behind HTTPS only — otherwise browser drops the cookie on http://localhost
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"  # lax | strict | none
    COOKIE_DOMAIN: str = ""  # empty = host-only

    @field_validator("SECRET_KEY")
    @classmethod
    def _reject_weak_secret(cls, v: str) -> str:
        if is_weak_secret_key(v):
            raise ValueError(
                "SECRET_KEY must be a random string of at least 32 characters "
                "(python3 -c \"import secrets; print(secrets.token_hex(32))\"). "
                "Default/example values are rejected."
            )
        return v

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
