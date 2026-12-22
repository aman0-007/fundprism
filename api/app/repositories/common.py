from datetime import date, timedelta
from typing import Any

from app.core.db import get_connection

# Calendar-day lookbacks for the period presets accepted by the API.
PERIOD_DAYS: dict[str, int] = {
    "1M": 31, "3M": 92, "6M": 183, "1Y": 366, "2Y": 731, "3Y": 1096, "5Y": 1827,
    "7Y": 2557, "10Y": 3653,
}
PERIOD_PATTERN = "^(1M|3M|6M|1Y|2Y|3Y|5Y|7Y|10Y|MAX)$"
COMPARISON_PERIOD_PATTERN = "^(1Y|2Y|3Y|5Y|7Y|10Y|MAX)$"
LONG_PERIOD_PATTERN = "^(1Y|3Y|5Y|MAX)$"


def window_start(
    latest: date | None, period: str, start_date: date | None = None
) -> date | None:
    """
    First date of a requested window. Presets are measured back from the latest available
    data point (not from today), so stale series still return a full window.
    """
    if start_date is not None:
        return start_date
    if latest is None or period not in PERIOD_DAYS:
        return None
    return latest - timedelta(days=PERIOD_DAYS[period])


def effective_period(period: str, start_date: date | None, end_date: date | None) -> str:
    return "CUSTOM" if (start_date or end_date) else period


def fetch_all(sql: str, params: Any = None) -> list[dict[str, Any]]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def fetch_one(sql: str, params: Any = None) -> dict[str, Any] | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def latest_nav_date(scheme_code: int, end_date: date | None = None) -> date | None:
    row = fetch_one(
        """
        SELECT MAX(nav_date) AS d FROM nav_history
        WHERE scheme_code = %s AND (%s::date IS NULL OR nav_date <= %s::date);
        """,
        (scheme_code, end_date, end_date),
    )
    return row["d"] if row else None


def latest_benchmark_date(benchmark_id: int, end_date: date | None = None) -> date | None:
    row = fetch_one(
        """
        SELECT MAX(price_date) AS d FROM benchmark_history
        WHERE benchmark_id = %s AND (%s::date IS NULL OR price_date <= %s::date);
        """,
        (benchmark_id, end_date, end_date),
    )
    return row["d"] if row else None
