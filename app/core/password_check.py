"""
Security fix (audit, medium issue "Password registration has weak username
pattern but no additional checks (e.g., breached password)").

Проверяет пароль против Have I Been Pwned Passwords API по k-anonymity схеме:
на сервер HIBP уходят только первые 5 hex-символов SHA-1 хеша пароля (2^20
паролей имеют такой же префикс — сам пароль и его полный хеш HIBP никогда не
видит), в ответ приходит список суффиксов+счётчиков для этого префикса, и
сверка "полный хеш встречается в утечках?" происходит целиком локально.

Namespace выбран умышленно узко (только regex-safe данные наружу, никакого
самого пароля/полного хеша) — это тот же принцип k-anonymity, на котором
построен сам публичный API HIBP.
"""
import hashlib

import httpx

HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
# Короткий таймаут: это дополнительная эвристика, а не единственная линия
# обороны (есть ещё min_length в схеме) — недоступность стороннего API не
# должна превращаться в невозможность зарегистрироваться/поменять пароль.
_TIMEOUT_SECONDS = 3.0


async def is_password_pwned(password: str) -> bool:
    """True, если пароль встречается в известных утечках (по данным HIBP).

    Fail-open: при любой сетевой ошибке/таймауте/неожиданном ответе от HIBP
    возвращает False (то есть "не подтверждено, что пароль скомпрометирован"),
    а не бросает исключение — недоступность стороннего сервиса не должна
    блокировать регистрацию/смену пароля. Это применение того же принципа
    доступности, что и во всём остальном auth-коде (см. rate_limit.py:
    in-memory fallback при недоступности Redis).
    """
    sha1 = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    prefix, suffix = sha1[:5], sha1[5:]

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                HIBP_RANGE_URL.format(prefix=prefix),
                headers={"Add-Padding": "true"},  # см. https://haveibeenpwned.com/API/v3#PwnedPasswordsPadding
            )
            resp.raise_for_status()
    except Exception:
        return False

    for line in resp.text.splitlines():
        parts = line.split(":")
        if len(parts) != 2:
            continue
        line_suffix, count_str = parts
        if line_suffix.strip().upper() == suffix:
            try:
                return int(count_str.strip()) > 0
            except ValueError:
                return False
    return False
