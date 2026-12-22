from typing import Any

from core.db import get_connection

_HOLDING_COLUMNS = (
    "scheme_code", "as_of_date", "stock_isin", "stock_name", "asset_class", "sector",
    "market_cap", "weight_pct", "industry", "issuer", "credit_rating", "maturity_date",
    "ytm_pct", "market_value_cr", "quantity",
)
_OPTIONAL_DEFAULTS = dict.fromkeys(_HOLDING_COLUMNS[8:])


def upsert_fund_holdings(rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0

    columns = ", ".join(_HOLDING_COLUMNS)
    values = ", ".join(f"%({c})s" for c in _HOLDING_COLUMNS)
    updates = ",\n            ".join(
        f"{c} = EXCLUDED.{c}" for c in _HOLDING_COLUMNS if c not in
        ("scheme_code", "as_of_date", "stock_isin")
    )
    sql = f"""
        INSERT INTO fund_holdings ({columns})
        VALUES ({values})
        ON CONFLICT (scheme_code, as_of_date, stock_isin)
        DO UPDATE SET
            {updates};
    """
    payload = [{**_OPTIONAL_DEFAULTS, **r} for r in rows]
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, payload)
    return len(rows)


def update_fund_aum(scheme_code: int, aum_cr: float | None) -> None:
    """
    Sets the AUM snapshot from the holdings provider. Expense ratios are not written here:
    AMFI's TER disclosure is the source of ``funds.ber_pct`` / ``total_cost_pct``.
    """
    if aum_cr is None:
        return
    sql = "UPDATE funds SET aum_cr = %s WHERE scheme_code = %s;"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (aum_cr, scheme_code))
