import json
import logging
from contextlib import suppress
from typing import Any

import redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_client: redis.Redis | None = None


def get_redis() -> redis.Redis | None:
    global _client
    if _client is not None:
        return _client
    settings = get_settings()
    if not settings.redis_url:
        return None
    try:
        _client = redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=1.5)
        return _client
    except redis.RedisError as exc:
        logger.warning("Redis connection failed: %s", exc)
        return None


def cache_get(key: str) -> Any | None:
    client = get_redis()
    if not client:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw else None
    except redis.RedisError:
        return None


def cache_set(key: str, value: Any, ttl_sec: int = 43200) -> None:
    """Stores JSON-serializable data in Redis (default TTL: 12 hours)."""
    client = get_redis()
    if not client:
        return
    with suppress(redis.RedisError):
        client.setex(key, ttl_sec, json.dumps(value, default=str))