"""
Rate limiter + JWT revocation list.

Redis is the source of truth across workers. REQUIRE_REDIS=true (prod compose)
makes both rate-limit and revocation fail-closed if Redis is down — a stolen
token must not become valid again just because the blacklist is unreachable.
"""
import logging
import time
from collections import defaultdict, deque

from app.core.config import settings
import os as _os_rl
log = logging.getLogger("aethra.rate_limit")
_REQUIRE_REDIS = _os_rl.getenv("REQUIRE_REDIS", "false").lower() in ("1", "true", "yes")


try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None

_redis_client = None
_redis_warning_logged = False

_memory_hits: dict[str, deque] = defaultdict(deque)
_memory_revoked: dict[str, float] = {}  # jti -> monotonic-deadline (fallback only)


class RedisUnavailable(Exception):
    """Raised when REQUIRE_REDIS and Redis cannot serve a security check."""


async def revoke_token(jti: str, ttl_seconds: int) -> None:
    """Помечает jti как отозванный. ttl_seconds — сколько ещё жить записи."""
    if ttl_seconds <= 0:
        return
    client = _get_redis()
    if client is not None:
        try:
            await client.set(f"revoked_jti:{jti}", "1", ex=ttl_seconds)
            return
        except Exception:
            if _REQUIRE_REDIS:
                raise
    _memory_revoked[jti] = time.monotonic() + ttl_seconds


async def is_token_revoked(jti: str) -> bool:
    """True = treat token as revoked.

    REQUIRE_REDIS: Redis down → True (fail-closed). Otherwise memory fallback.
    """
    if not jti:
        return False
    client = _get_redis()
    if client is not None:
        try:
            return bool(await client.exists(f"revoked_jti:{jti}"))
        except Exception as e:
            if _REQUIRE_REDIS:
                log.error("revocation: Redis down (%s); fail-closed", e)
                return True
    elif _REQUIRE_REDIS:
        log.error("revocation: Redis not configured; fail-closed")
        return True
    deadline = _memory_revoked.get(jti)
    if deadline is None:
        return False
    if deadline <= time.monotonic():
        _memory_revoked.pop(jti, None)
        return False
    return True


def _get_redis():
    global _redis_client
    if aioredis is None:
        return None
    if _redis_client is None:
        _redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client


async def check_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """
    Инкрементирует счётчик для `key` и возвращает True, если лимит ещё не
    превышен (запрос разрешён), False — если превышен (нужно отдать 429).
    """
    global _redis_warning_logged
    redis_key = f"ratelimit:{key}"

    client = _get_redis()
    if client is not None:
        try:
            count = await client.incr(redis_key)
            if count == 1:
                await client.expire(redis_key, window_seconds)
            elif count == 2:
                # belt: if expire on first incr raced/failed, ensure TTL exists
                ttl = await client.ttl(redis_key)
                if ttl < 0:
                    await client.expire(redis_key, window_seconds)
            return count <= limit
        except Exception as e:
            # Fail-closed for auth-like and WS per-user keys: spam/flood must not
            # become unbounded just because Redis is unreachable.
            _authish = (
                key.startswith("auth_")
                or key.startswith("ratelimit:auth_")
                or key.startswith("ws_")
                or "qr_" in key
                or "recovery" in key
            )
            if _REQUIRE_REDIS or _authish:
                log.error("Rate limiter: Redis unavailable (%s); fail-closed for key=%r", e, key)
                return False
            if not _redis_warning_logged:
                log.warning(
                    "Rate limiter: Redis unavailable (%s), falling back to in-memory "
                    "(limit is not shared across workers!)",
                    e,
                )
                _redis_warning_logged = True

    now = time.monotonic()
    hits = _memory_hits[redis_key]
    while hits and hits[0] <= now - window_seconds:
        hits.popleft()
    if len(hits) >= limit:
        return False
    hits.append(now)
    return True
