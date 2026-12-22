"""Inputs and storage for the industry AUM history (``industry_aum_quarterly``)."""

from datetime import date
from typing import Any

from calculators.aum_flows import IndustryAumRow
from core.db import get_connection


def load_plan_aaum() -> list[dict[str, Any]]:
    """Every plan's quarterly average AUM with its fund, option, category and AMC."""
    sql = """
        SELECT q.scheme_code, q.period_start, q.period_end, q.aaum_cr,
               f.parent_fund_id, f.option_type, f.sebi_category, f.amc_name
        FROM fund_aum_quarterly q
        JOIN funds f ON f.scheme_code = q.scheme_code;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return list(cur.fetchall())


def load_quarter_average_navs() -> dict[tuple[int, date], float]:
    """{(scheme_code, quarter start): average NAV} for schemes with AAUM rows."""
    sql = """
        SELECT n.scheme_code, date_trunc('quarter', n.nav_date)::date AS period_start,
               AVG(n.nav) AS avg_nav
        FROM nav_history n
        WHERE n.nav > 0
          AND n.scheme_code IN (SELECT DISTINCT scheme_code FROM fund_aum_quarterly)
        GROUP BY 1, 2;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {(int(r["scheme_code"]), r["period_start"]): float(r["avg_nav"])
                for r in cur.fetchall()}


def industry_table_is_empty() -> bool:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT NOT EXISTS (SELECT 1 FROM industry_aum_quarterly) AS empty;")
        return bool(cur.fetchone()["empty"])


def replace_industry_aum(rows: list[IndustryAumRow]) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE industry_aum_quarterly;")
        with cur.copy(
            "COPY industry_aum_quarterly (period_end, sebi_category, amc_name, aaum_cr, "
            "net_flow_est_cr, market_change_cr, flow_covered_aaum_cr) FROM STDIN"
        ) as copy:
            for r in rows:
                copy.write_row((r.period_end, r.sebi_category, r.amc_name, r.aaum_cr,
                                r.net_flow_est_cr, r.market_change_cr, r.flow_covered_aaum_cr))
    return len(rows)
