from datetime import date
from typing import Any

from core.db import get_connection

_FUND_DEFAULTS: dict[str, Any] = {
    "isin_growth": None,
    "isin_reinvestment": None,
    "is_passive": False,
    "benchmark_id": None,
    "aum_cr": None,
    "ber_pct": None,
    "total_cost_pct": None,
    "tax_treatment": None,
    "riskometer": None,
    "sebi_category": None,
    "category_group": None,
    "amfi_last_seen": None,
}


def upsert_funds(funds: list[dict[str, Any]]) -> int:
    """
    Bulk upserts mutual fund metadata.
    Expected keys per dict: scheme_code, parent_fund_id, scheme_name, amc_name,
    category, plan_type, option_type (plus optional metadata fields).

    Values maintained by other jobs (benchmark mapping, AUM/TER, riskometer, imported tax
    treatment) are never overwritten with NULL; derived tax treatment only fills gaps.
    """
    if not funds:
        return 0

    sql = """
        INSERT INTO funds (
            scheme_code, parent_fund_id, isin_growth, isin_reinvestment,
            scheme_name, amc_name, category, plan_type, option_type,
            is_passive, benchmark_id, aum_cr, ber_pct, total_cost_pct,
            tax_treatment, riskometer, is_active, sebi_category, category_group,
            amfi_last_seen, updated_at
        )
        VALUES (
            %(scheme_code)s, %(parent_fund_id)s, %(isin_growth)s, %(isin_reinvestment)s,
            %(scheme_name)s, %(amc_name)s, %(category)s, %(plan_type)s, %(option_type)s,
            %(is_passive)s, %(benchmark_id)s, %(aum_cr)s, %(ber_pct)s, %(total_cost_pct)s,
            %(tax_treatment)s, %(riskometer)s, %(is_active)s, %(sebi_category)s,
            %(category_group)s, %(amfi_last_seen)s, NOW()
        )
        ON CONFLICT (scheme_code) DO UPDATE SET
            parent_fund_id    = EXCLUDED.parent_fund_id,
            isin_growth       = COALESCE(EXCLUDED.isin_growth, funds.isin_growth),
            isin_reinvestment = COALESCE(EXCLUDED.isin_reinvestment, funds.isin_reinvestment),
            scheme_name       = EXCLUDED.scheme_name,
            amc_name          = EXCLUDED.amc_name,
            category          = EXCLUDED.category,
            plan_type         = EXCLUDED.plan_type,
            option_type       = EXCLUDED.option_type,
            is_passive        = EXCLUDED.is_passive,
            benchmark_id      = COALESCE(EXCLUDED.benchmark_id, funds.benchmark_id),
            aum_cr            = COALESCE(EXCLUDED.aum_cr, funds.aum_cr),
            ber_pct           = COALESCE(EXCLUDED.ber_pct, funds.ber_pct),
            total_cost_pct    = COALESCE(EXCLUDED.total_cost_pct, funds.total_cost_pct),
            tax_treatment     = COALESCE(funds.tax_treatment, EXCLUDED.tax_treatment),
            riskometer        = COALESCE(EXCLUDED.riskometer, funds.riskometer),
            is_active         = EXCLUDED.is_active,
            sebi_category     = COALESCE(EXCLUDED.sebi_category, funds.sebi_category),
            category_group    = COALESCE(EXCLUDED.category_group, funds.category_group),
            amfi_last_seen    = COALESCE(EXCLUDED.amfi_last_seen, funds.amfi_last_seen),
            updated_at        = NOW();
    """

    normalized = [
        {**_FUND_DEFAULTS, **f, "is_active": f.get("is_active", True)} for f in funds
    ]

    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, normalized)

    return len(normalized)


def get_active_funds(option_type: str = "GROWTH") -> list[dict[str, Any]]:
    """Returns active funds (defaults to Growth plans for clean risk/return math)."""
    sql = """
        SELECT scheme_code, benchmark_id, is_passive, plan_type, sebi_category, parent_fund_id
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


def get_schemes_pending_backfill(include_regular: bool = True) -> list[int]:
    """
    Active Growth schemes whose full history has never been loaded, plus the index funds
    used as benchmark proxies. Tracked with ``funds.history_backfilled_at`` so that rows
    accumulated by the nightly job never make a scheme look "done".
    """
    sql = """
        SELECT f.scheme_code
        FROM funds f
        WHERE f.history_backfilled_at IS NULL
          AND (
                (f.is_active = TRUE AND f.option_type = 'GROWTH'
                 AND (%s OR f.plan_type = 'DIRECT'))
             OR f.scheme_code IN (
                    SELECT proxy_scheme_code FROM benchmarks WHERE proxy_scheme_code IS NOT NULL
                )
          )
        ORDER BY (f.plan_type = 'DIRECT') DESC, f.scheme_code;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (include_regular,))
        return [int(r["scheme_code"]) for r in cur.fetchall()]


def mark_history_backfilled(scheme_code: int) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE funds SET history_backfilled_at = NOW() WHERE scheme_code = %s;",
            (scheme_code,),
        )


def deactivate_stale_schemes(reference_date: date, stale_days: int) -> int:
    """
    Deactivates schemes whose latest stored NAV is older than ``stale_days`` (wound up,
    merged or no longer listed by AMFI). Schemes re-appearing with fresh NAVs are
    re-activated by ``upsert_funds``.
    """
    sql = """
        UPDATE funds f
        SET is_active = FALSE, updated_at = NOW()
        WHERE f.is_active = TRUE
          AND COALESCE(
                (SELECT MAX(n.nav_date) FROM nav_history n WHERE n.scheme_code = f.scheme_code),
                DATE '1900-01-01'
              ) < %s::date - %s * INTERVAL '1 day'
          AND COALESCE(f.amfi_last_seen, DATE '1900-01-01')
              < %s::date - %s * INTERVAL '1 day';
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (reference_date, stale_days, reference_date, 1))
        return cur.rowcount


def sync_derived_profiles(lock_ins: dict[str, float]) -> int:
    """Fills statutory lock-in years (ELSS, retirement, children's) without overriding imports."""
    if not lock_ins:
        return 0
    sql = """
        INSERT INTO fund_profile (scheme_code, lock_in_years, source)
        SELECT f.scheme_code, l.years, 'DERIVED_CATEGORY'
        FROM funds f
        JOIN (SELECT UNNEST(%s::text[]) AS category, UNNEST(%s::numeric[]) AS years) l
          ON l.category = f.sebi_category
        ON CONFLICT (scheme_code) DO UPDATE
            SET lock_in_years = COALESCE(fund_profile.lock_in_years, EXCLUDED.lock_in_years);
    """
    categories = list(lock_ins)
    years = [lock_ins[c] for c in categories]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (categories, years))
        return cur.rowcount


def refresh_fund_aum_snapshot(scheme_codes: list[int] | None = None) -> int:
    """
    Sets ``funds.aum_cr`` / ``aum_as_of_date`` / ``aum_source`` to the most recent AUM known
    for each scheme: a month-end figure from ``fund_facts_monthly`` or AMFI's quarterly
    average from ``fund_aum_quarterly`` (month-end wins on the same date). ``None`` refreshes
    every scheme. Returns the number of funds changed.
    """
    sql = """
        UPDATE funds f
        SET aum_cr = latest.aum_cr, aum_as_of_date = latest.as_of_date,
            aum_source = latest.source, updated_at = NOW()
        FROM (
            SELECT DISTINCT ON (scheme_code) scheme_code, as_of_date, aum_cr, source
            FROM (
                SELECT scheme_code, as_of_date, aum_cr, source, 0 AS preference
                FROM fund_facts_monthly WHERE aum_cr IS NOT NULL
                UNION ALL
                SELECT scheme_code, period_end, aaum_cr, source, 1
                FROM fund_aum_quarterly
            ) s
            WHERE %(codes)s::int[] IS NULL OR scheme_code = ANY(%(codes)s::int[])
            ORDER BY scheme_code, as_of_date DESC, preference
        ) latest
        WHERE f.scheme_code = latest.scheme_code
          AND (f.aum_cr IS DISTINCT FROM latest.aum_cr
               OR f.aum_as_of_date IS DISTINCT FROM latest.as_of_date
               OR f.aum_source IS DISTINCT FROM latest.source);
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"codes": scheme_codes})
        return cur.rowcount
