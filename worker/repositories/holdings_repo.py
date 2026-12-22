from datetime import date
from typing import Any

from core.db import get_connection
from core.logging import get_logger
from domain.holdings import is_complete

logger = get_logger(__name__)

_HOLDING_COLUMNS = (
    "scheme_code", "as_of_date", "stock_isin", "stock_name", "asset_class", "sector",
    "market_cap", "weight_pct", "industry", "issuer", "credit_rating", "maturity_date",
    "ytm_pct", "market_value_cr", "quantity",
)
_REQUIRED = ("scheme_code", "as_of_date", "stock_isin", "stock_name", "asset_class",
             "weight_pct")
_OPTIONAL_DEFAULTS = dict.fromkeys(c for c in _HOLDING_COLUMNS if c not in _REQUIRED)


def _insert_sql() -> str:
    columns = ", ".join(_HOLDING_COLUMNS)
    values = ", ".join(f"%({c})s" for c in _HOLDING_COLUMNS)
    return f"INSERT INTO fund_holdings ({columns}) VALUES ({values});"


def replace_fund_holdings(scheme_code: int, as_of: date, rows: list[dict[str, Any]]) -> int:
    """
    Replaces the whole disclosure of ``scheme_code`` at ``as_of`` in one transaction, so no
    rows of an earlier load stay behind. A complete list (95-105 %) is never replaced by an
    incomplete one for the same date. Returns the rows written (0 when kept or empty).
    """
    if not rows:
        return 0
    new_total = sum(float(r["weight_pct"]) for r in rows)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT SUM(weight_pct) AS total FROM fund_holdings "
            "WHERE scheme_code = %s AND as_of_date = %s;",
            (scheme_code, as_of),
        )
        found = cur.fetchone()
        old_total = found["total"] if found else None
        if old_total is not None and is_complete(float(old_total)) and not is_complete(new_total):
            logger.warning(
                "Scheme %d @ %s: kept the stored complete list (%.2f%%) over an incomplete "
                "one (%.2f%%).", scheme_code, as_of, float(old_total), new_total,
            )
            return 0
        cur.execute(
            "DELETE FROM fund_holdings WHERE scheme_code = %s AND as_of_date = %s;",
            (scheme_code, as_of),
        )
        cur.executemany(
            _insert_sql(),
            [{**_OPTIONAL_DEFAULTS, **r, "scheme_code": scheme_code, "as_of_date": as_of}
             for r in rows],
        )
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
