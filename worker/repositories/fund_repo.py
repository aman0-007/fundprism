from typing import Any

from core.db import get_connection


def upsert_funds(funds: list[dict[str, Any]]) -> int:
    """
    Bulk upserts mutual fund metadata.
    Expected keys per dict: scheme_code, parent_fund_id, scheme_name, amc_name,
    category, plan_type, option_type (plus optional metadata fields).
    """
    if not funds:
        return 0

    sql = """
        INSERT INTO funds (
            scheme_code, parent_fund_id, isin_growth, isin_reinvestment,
            scheme_name, amc_name, category, plan_type, option_type,
            is_passive, benchmark_id, aum_cr, ber_pct, total_cost_pct,
            tax_treatment, riskometer, is_active, updated_at
        )
        VALUES (
            %(scheme_code)s, %(parent_fund_id)s, %(isin_growth)s, %(isin_reinvestment)s,
            %(scheme_name)s, %(amc_name)s, %(category)s, %(plan_type)s, %(option_type)s,
            %(is_passive)s, %(benchmark_id)s, %(aum_cr)s, %(ber_pct)s, %(total_cost_pct)s,
            %(tax_treatment)s, %(riskometer)s, %(is_active)s, NOW()
        )
        ON CONFLICT (scheme_code) DO UPDATE SET
            parent_fund_id    = EXCLUDED.parent_fund_id,
            isin_growth       = COALESCE(EXCLUDED.isin_growth, funds.isin_growth),
            isin_reinvestment = COALESCE(EXCLUDED.isin_reinvestment, funds.isin_reinvestment),
            scheme_name       = EXCLUDED.scheme_name,
            amc_name          = EXCLUDED.amc_name,
            category          = EXCLUDED.category,
            is_passive        = EXCLUDED.is_passive,
            benchmark_id      = COALESCE(EXCLUDED.benchmark_id, funds.benchmark_id),
            aum_cr            = COALESCE(EXCLUDED.aum_cr, funds.aum_cr),
            ber_pct           = COALESCE(EXCLUDED.ber_pct, funds.ber_pct),
            total_cost_pct    = COALESCE(EXCLUDED.total_cost_pct, funds.total_cost_pct),
            tax_treatment     = COALESCE(EXCLUDED.tax_treatment, funds.tax_treatment),
            riskometer        = COALESCE(EXCLUDED.riskometer, funds.riskometer),
            is_active         = EXCLUDED.is_active,
            updated_at        = NOW();
    """

    normalized = [
        {
            "isin_growth": None,
            "isin_reinvestment": None,
            "is_passive": False,
            "benchmark_id": None,
            "aum_cr": None,
            "ber_pct": None,
            "total_cost_pct": None,
            "tax_treatment": None,
            "riskometer": None,
            **f,
            "is_active": f.get("is_active", True),
        }
        for f in funds
    ]

    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, normalized)

    return len(normalized)


def get_active_funds(option_type: str = "GROWTH") -> list[dict[str, Any]]:
    """Returns active funds (defaults to Growth plans for clean risk/return math)."""
    sql = """
        SELECT scheme_code, benchmark_id, is_passive
        FROM funds
        WHERE is_active = TRUE
          AND option_type = %s
        ORDER BY scheme_code;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (option_type,))
        return list(cur.fetchall())

def get_active_growth_scheme_codes() -> list[int]:
    """Returns scheme codes for all active Direct Growth funds."""
    sql = """
        SELECT scheme_code
        FROM funds
        WHERE is_active = TRUE
          AND plan_type = 'DIRECT'
          AND option_type = 'GROWTH'
        ORDER BY scheme_code ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return [int(row["scheme_code"]) for row in cur.fetchall()]