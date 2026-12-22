import redis

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)

# Every API cache key starts with this prefix (see api/app/core/cache.py).
API_CACHE_PREFIX = "fundprism:"
_SCAN_BATCH = 1000


def clear_api_cache(prefix: str = API_CACHE_PREFIX) -> int:
    """
    Deletes the API's cached responses (keys under ``prefix``) without touching any other
    data that may live in the same Redis database. Returns the number of keys removed.
    """
    settings = get_settings()
    if not settings.redis_url:
        return 0
    try:
        client = redis.from_url(settings.redis_url, socket_timeout=5.0, socket_connect_timeout=3.0)
        removed = 0
        batch: list[bytes] = []
        for key in client.scan_iter(match=f"{prefix}*", count=_SCAN_BATCH):
            batch.append(key)
            if len(batch) >= _SCAN_BATCH:
                removed += client.unlink(*batch)
                batch.clear()
        if batch:
            removed += client.unlink(*batch)
        logger.info("Cleared %d cached API responses (prefix '%s').", removed, prefix)
        return removed
    except redis.RedisError as exc:
        logger.warning("Failed to clear Redis cache: %s", exc)
        return 0
