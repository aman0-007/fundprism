from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from app.core.db import get_connection


def get_fund_basic(scheme_code: int) -> dict[str, Any] | None:
    sql = """
        SELECT scheme_code, scheme_name, plan_type, option_type, is_active
        FROM funds
        WHERE scheme_code = %s;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code,))
        return cur.fetchone()


def get_holdings_as_of(scheme_code: int) -> date | None:
    sql = "SELECT MAX(as_of_date) AS as_of_date FROM fund_holdings WHERE scheme_code = %s;"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code,))
        row = cur.fetchone()
    return row["as_of_date"] if row else None


def get_portfolio_overlap(scheme_a: int, scheme_b: int) -> list[dict[str, Any]]:
    sql = """
        WITH latest_a AS (
            SELECT stock_isin, stock_name, sector, weight_pct
            FROM fund_holdings
            WHERE scheme_code = %s
              AND as_of_date = (SELECT MAX(as_of_date) FROM fund_holdings WHERE scheme_code = %s)
        ),
        latest_b AS (
            SELECT stock_isin, weight_pct
            FROM fund_holdings
            WHERE scheme_code = %s
              AND as_of_date = (SELECT MAX(as_of_date) FROM fund_holdings WHERE scheme_code = %s)
        )
        SELECT
            a.stock_isin,
            a.stock_name,
            a.sector,
            a.weight_pct AS weight_a_pct,
            b.weight_pct AS weight_b_pct,
            LEAST(a.weight_pct, b.weight_pct) AS overlap_pct
        FROM latest_a a
        INNER JOIN latest_b b ON a.stock_isin = b.stock_isin
        ORDER BY overlap_pct DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_a, scheme_a, scheme_b, scheme_b))
        return list(cur.fetchall())


def get_nav_range(scheme_code: int, start_date: date, end_date: date) -> list[dict[str, Any]]:
    sql = """
        SELECT nav_date, nav
        FROM nav_history
        WHERE scheme_code = %s
          AND nav_date >= %s
          AND nav_date <= %s
        ORDER BY nav_date ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code, start_date, end_date))
        return list(cur.fetchall())


def get_nav_series_batch(
    scheme_codes: list[int],
    period: str = "3Y",
) -> dict[int, list[tuple[date, float]]]:
    days_map = {"1Y": 366, "3Y": 1096, "5Y": 1827}
    cutoff = date.today() - timedelta(days=days_map[period]) if period in days_map else None

    if cutoff:
        sql = """
            SELECT scheme_code, nav_date, nav
            FROM nav_history
            WHERE scheme_code = ANY(%s) AND nav_date >= %s
            ORDER BY scheme_code ASC, nav_date ASC;
        """
        params: tuple[Any, ...] = (scheme_codes, cutoff)
    else:
        sql = """
            SELECT scheme_code, nav_date, nav
            FROM nav_history
            WHERE scheme_code = ANY(%s)
            ORDER BY scheme_code ASC, nav_date ASC;
        """
        params = (scheme_codes,)

    grouped: dict[int, list[tuple[date, float]]] = defaultdict(list)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        for row in cur.fetchall():
            grouped[int(row["scheme_code"])].append((row["nav_date"], float(row["nav"])))
    return grouped