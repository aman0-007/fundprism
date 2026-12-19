from typing import Any

from core.db import get_connection


def upsert_holdings(holdings: list[dict[str, Any]]) -> int:
    """
    Bulk upserts monthly stock-level portfolio holdings.
    Expected keys: scheme_code, as_of_date, stock_isin, stock_name,
    asset_class, sector, market_cap, weight_pct.
    """
    if not holdings:
        return 0

    sql = """
        INSERT INTO fund_holdings (
            scheme_code, as_of_date, stock_isin, stock_name,
            asset_class, sector, market_cap, weight_pct
        )
        VALUES (
            %(scheme_code)s, %(as_of_date)s, %(stock_isin)s, %(stock_name)s,
            %(asset_class)s, %(sector)s, %(market_cap)s, %(weight_pct)s
        )
        ON CONFLICT (scheme_code, as_of_date, stock_isin) DO UPDATE SET
            stock_name  = EXCLUDED.stock_name,
            asset_class = EXCLUDED.asset_class,
            sector      = EXCLUDED.sector,
            market_cap  = EXCLUDED.market_cap,
            weight_pct  = EXCLUDED.weight_pct;
    """

    normalized = [{"sector": None, "market_cap": None, **h} for h in holdings]

    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, normalized)

    return len(normalized)
