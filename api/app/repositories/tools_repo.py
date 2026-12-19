from datetime import date
from typing import Any

from app.core.db import get_connection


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