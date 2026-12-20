import redis

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)


def clear_api_cache() -> None:
    settings = get_settings()
    if not settings.redis_url:
        return
    try:
        client = redis.from_url(settings.redis_url, socket_timeout=2.0)
        client.flushdb()
        logger.info("Cleared Redis API cache.")
    except redis.RedisError as exc:
        logger.warning("Failed to clear Redis cache: %s", exc)