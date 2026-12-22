"""
Fail-open Redis cache for read-heavy endpoints.

All keys live under ``fundprism:v2:`` (bumped with each breaking response change, so replies
cached by an older API version are never served). The worker invalidates everything under
``fundprism:`` with a prefix scan (see worker/core/cache.py) after each data refresh. Any
Redis failure degrades to a cache miss; it never fails a request.
"""

import json
import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any, TypeVar

import redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)

CACHE_PREFIX = "fundprism:v2:"
DEFAULT_TTL_SEC = 43200  # 12 hours (data changes at most nightly; worker also invalidates)

T = TypeVar("T")

_client: redis.Redis | None = None


def get_redis() -> redis.Redis | None:
    global _client
    if _client is not None:
        return _client
    settings = get_settings()
    if not settings.redis_url:
        return None
    try:
        _client = redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_timeout=1.5,
            socket_connect_timeout=1.5,
            health_check_interval=30,
        )
        return _client
    except (redis.RedisError, ValueError) as exc:
        logger.warning("Redis connection failed: %s", exc)
        return None


def cache_key(*parts: Any) -> str:
    """Namespaced key, e.g. cache_key("nav", 122639, "5Y") -> 'fundprism:v2:nav:122639:5Y'."""
    return CACHE_PREFIX + ":".join("" if p is None else str(p) for p in parts)


def cache_get(key: str) -> Any | None:
    client = get_redis()
    if not client:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except (redis.RedisError, ValueError):
        return None


def cache_set(key: str, value: Any, ttl_sec: int = DEFAULT_TTL_SEC) -> None:
    """Stores JSON-serializable data in Redis (default TTL: 12 hours)."""
    client = get_redis()
    if not client:
        return
    with suppress(redis.RedisError, TypeError, ValueError):
        client.setex(key, ttl_sec, json.dumps(value, default=str))


def cached(
    key: str,
    loader: Callable[[], T],
    parse: Callable[[Any], T],
    dump: Callable[[T], Any],
    should_cache: Callable[[T], bool] = lambda _: True,
    ttl_sec: int = DEFAULT_TTL_SEC,
) -> T:
    """
    Read-through cache: returns ``parse(cached_json)`` on a hit, otherwise calls ``loader``,
    stores ``dump(result)`` when ``should_cache(result)`` and returns the result.
    """
    hit = cache_get(key)
    if hit is not None:
        try:
            return parse(hit)
        except (TypeError, ValueError):
            logger.warning("Discarding unreadable cache entry %s", key)
    result = loader()
    if should_cache(result):
        cache_set(key, dump(result), ttl_sec)
    return result
