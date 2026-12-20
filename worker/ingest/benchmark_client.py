from datetime import date

from core.logging import get_logger
from ingest.mfapi_client import fetch_scheme_history

logger = get_logger(__name__)


def fetch_benchmark_history(
    benchmark_id: int,
    proxy_scheme_code: int,
) -> list[tuple[int, date, float]]:
    """
    Fetches full historical benchmark prices using a Direct Growth Index Fund proxy
    from MFapi.in. Returns (benchmark_id, price_date, close_value) tuples.
    """
    records = fetch_scheme_history(proxy_scheme_code)
    rows = [(benchmark_id, r.nav_date, r.nav) for r in records]
    logger.info(
        "Loaded %d proxy benchmark rows for benchmark_id=%d (scheme %d).",
        len(rows),
        benchmark_id,
        proxy_scheme_code,
    )
    return rows