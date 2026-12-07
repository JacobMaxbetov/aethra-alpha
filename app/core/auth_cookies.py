"""httpOnly refresh cookie helpers (XSS-resistant session refresh)."""
from __future__ import annotations

from fastapi import Response

from app.core.config import settings

REFRESH_COOKIE_NAME = "aethra_refresh"
REFRESH_COOKIE_PATH = "/api/auth"


def refresh_cookie_kwargs(max_age: int | None = None) -> dict:
    if max_age is None:
        max_age = int(settings.REFRESH_TOKEN_EXPIRE_DAYS) * 24 * 3600
    samesite = (settings.COOKIE_SAMESITE or "lax").lower()
    if samesite not in ("lax", "strict", "none"):
        samesite = "lax"
    kw: dict = {
        "key": REFRESH_COOKIE_NAME,
        "httponly": True,
        "secure": bool(settings.COOKIE_SECURE) or samesite == "none",
        "samesite": samesite,
        "path": REFRESH_COOKIE_PATH,
        "max_age": max_age,
    }
    domain = (settings.COOKIE_DOMAIN or "").strip()
    if domain:
        kw["domain"] = domain
    return kw


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(value=refresh_token, **refresh_cookie_kwargs())


def clear_refresh_cookie(response: Response) -> None:
    kw = refresh_cookie_kwargs(max_age=0)
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=kw["path"],
        domain=kw.get("domain"),
        secure=kw["secure"],
        httponly=True,
        samesite=kw["samesite"],
    )
