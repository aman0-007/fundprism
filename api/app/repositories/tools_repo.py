from collections import defaultdict
from datetime import date
from typing import Any

from app.core.db import get_connection
from app.repositories.common import fetch_all, window_start

# Holdings that are not securities (cash, TREPS, receivables) carry synthetic identifiers.
SYNTHETIC_ISIN_PREFIX = "NONISIN_"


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


def get_portfolio_overlap(
    scheme_a: int, scheme_b: int, include_non_equity: bool = False
) -> list[dict[str, Any]]:
    """
    Common holdings of the latest snapshots of two schemes. By default only real securities
    of asset class EQUITY are compared (cash/TREPS lines would otherwise "overlap").
    """
    security_filter = (
        "" if include_non_equity
        else f"AND asset_class = 'EQUITY' AND stock_isin NOT LIKE '{SYNTHETIC_ISIN_PREFIX}%%'"
    )
    sql = f"""
        WITH latest_a AS (
            SELECT stock_isin, stock_name, sector, weight_pct
            FROM fund_holdings
            WHERE scheme_code = %s {security_filter}
              AND as_of_date = (SELECT MAX(as_of_date) FROM fund_holdings WHERE scheme_code = %s)
        ),
        latest_b AS (
            SELECT stock_isin, weight_pct
            FROM fund_holdings
            WHERE scheme_code = %s {security_filter}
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
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[int, list[tuple[date, float]]]:
    """NAV series for several schemes over a common window ending at their latest NAV."""
    latest = fetch_all(
        """
        SELECT MAX(nav_date) AS d FROM nav_history
        WHERE scheme_code = ANY(%s) AND (%s::date IS NULL OR nav_date <= %s::date);
        """,
        (scheme_codes, end_date, end_date),
    )
    start = window_start(latest[0]["d"] if latest else None, period, start_date)
    sql = """
        SELECT scheme_code, nav_date, nav
        FROM nav_history
        WHERE scheme_code = ANY(%s)
          AND (%s::date IS NULL OR nav_date >= %s::date)
          AND (%s::date IS NULL OR nav_date <= %s::date)
        ORDER BY scheme_code ASC, nav_date ASC;
    """
    grouped: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for row in fetch_all(sql, (scheme_codes, start, start, end_date, end_date)):
        grouped[int(row["scheme_code"])].append((row["nav_date"], float(row["nav"])))
    return grouped


def get_benchmark_series_batch(
    benchmark_ids: list[int],
    start: date | None,
    end_date: date | None = None,
) -> dict[int, list[tuple[date, float]]]:
    if not benchmark_ids:
        return {}
    sql = """
        SELECT benchmark_id, price_date, close_value
        FROM benchmark_history
        WHERE benchmark_id = ANY(%s)
          AND (%s::date IS NULL OR price_date >= %s::date)
          AND (%s::date IS NULL OR price_date <= %s::date)
        ORDER BY benchmark_id, price_date;
    """
    grouped: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for row in fetch_all(sql, (benchmark_ids, start, start, end_date, end_date)):
        grouped[int(row["benchmark_id"])].append((row["price_date"], float(row["close_value"])))
    return grouped


def get_latest_equity_weights(scheme_codes: list[int]) -> dict[int, dict[str, Any]]:
    """{scheme_code: {"as_of_date": d, "weights": {isin: weight_pct}}} for latest snapshots."""
    sql = f"""
        SELECT h.scheme_code, h.as_of_date, h.stock_isin, h.weight_pct
        FROM fund_holdings h
        JOIN (
            SELECT scheme_code, MAX(as_of_date) AS d FROM fund_holdings
            WHERE scheme_code = ANY(%s) GROUP BY scheme_code
        ) latest ON latest.scheme_code = h.scheme_code AND latest.d = h.as_of_date
        WHERE h.asset_class = 'EQUITY' AND h.stock_isin NOT LIKE '{SYNTHETIC_ISIN_PREFIX}%%';
    """
    out: dict[int, dict[str, Any]] = {}
    for r in fetch_all(sql, (scheme_codes,)):
        entry = out.setdefault(int(r["scheme_code"]), {"as_of_date": r["as_of_date"],
                                                       "weights": {}})
        entry["weights"][r["stock_isin"]] = float(r["weight_pct"])
    return out