from typing import Any

from core.db import get_connection


def upsert_fund_holdings(rows: list[dict[str, Any]]) -> int:
    if not rows:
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
        ON CONFLICT (scheme_code, as_of_date, stock_isin)
        DO UPDATE SET
            stock_name = EXCLUDED.stock_name,
            asset_class = EXCLUDED.asset_class,
            sector = EXCLUDED.sector,
            market_cap = EXCLUDED.market_cap,
            weight_pct = EXCLUDED.weight_pct;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


def update_fund_aum_and_ter(
    scheme_code: int,
    aum_cr: float | None,
    ber_pct: float | None,
) -> None:
    if aum_cr is None and ber_pct is None:
        return

    sql = """
        UPDATE funds
        SET
            aum_cr = COALESCE(%s, aum_cr),
            ber_pct = COALESCE(%s, ber_pct)
        WHERE scheme_code = %s;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (aum_cr, ber_pct, scheme_code))