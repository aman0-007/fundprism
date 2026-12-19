from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)

_pool: ConnectionPool | None = None


def init_pool() -> ConnectionPool:
    """Initializes the global PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            kwargs={"row_factory": dict_row},
            open=True,
        )
        logger.info("PostgreSQL connection pool initialized.")
    return _pool


def close_pool() -> None:
    """Cleanly closes the pool before the worker process exits."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
        logger.info("PostgreSQL connection pool closed.")


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yields a pooled connection with automatic commit/rollback."""
    pool = init_pool()
    with pool.connection() as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def check_db_health() -> bool:
    """Simple connectivity check for startup verification."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 AS ok;")
        row = cur.fetchone()
        return bool(row and row["ok"] == 1)
