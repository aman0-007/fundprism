from typing import Any

from app.repositories.common import fetch_all, fetch_one


def get_managers(parent_fund_id: str) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT manager_name, role, start_date, end_date, source
        FROM fund_managers WHERE parent_fund_id = %s
        ORDER BY end_date IS NOT NULL, start_date;
        """,
        (parent_fund_id,),
    )


def get_other_funds_managed(
    manager_names: list[str], exclude_parent: str, per_manager: int = 10
) -> list[dict[str, Any]]:
    """Direct Growth schemes currently run by the same managers (track record)."""
    if not manager_names:
        return []
    return fetch_all(
        """
        SELECT * FROM (
            SELECT fm.manager_name, f.scheme_code, f.scheme_name, f.sebi_category,
                   m.ret_3y, m.ret_5y, fm.start_date,
                   ROW_NUMBER() OVER (PARTITION BY fm.manager_name
                                      ORDER BY m.ret_3y DESC NULLS LAST) AS rn
            FROM fund_managers fm
            JOIN funds f ON f.parent_fund_id = fm.parent_fund_id
                        AND f.plan_type = 'DIRECT' AND f.option_type = 'GROWTH'
                        AND f.is_active = TRUE
            LEFT JOIN fund_metrics_latest m ON m.scheme_code = f.scheme_code
            WHERE fm.manager_name = ANY(%s) AND fm.end_date IS NULL
              AND fm.parent_fund_id <> %s
        ) t WHERE rn <= %s
        ORDER BY manager_name, rn;
        """,
        (manager_names, exclude_parent, per_manager),
    )


def get_profile(scheme_code: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT f.scheme_code, f.scheme_name, f.parent_fund_id, f.amc_name, f.category,
               f.sebi_category, f.category_group, f.plan_type, f.option_type, f.riskometer,
               f.tax_treatment, f.ber_pct, f.aum_cr, f.benchmark_id, f.benchmark_source,
               f.merged_into_scheme_code, f.is_active,
               p.launch_date, p.exit_load_text, p.exit_load_pct, p.exit_load_days,
               p.min_sip_amount, p.min_lumpsum_amount, p.lock_in_years, p.official_benchmark,
               p.sid_url, p.kim_url, p.source AS profile_source, p.updated_at AS profile_updated_at,
               (SELECT MIN(nav_date) FROM nav_history n WHERE n.scheme_code = f.scheme_code)
                   AS first_nav_date
        FROM funds f
        LEFT JOIN fund_profile p ON p.scheme_code = f.scheme_code
        WHERE f.scheme_code = %s;
        """,
        (scheme_code,),
    )


def get_plan_costs(parent_fund_id: str) -> list[dict[str, Any]]:
    """
    Latest total expense ratio per plan of a fund (Growth options). ``ter_pct`` is null when
    no total TER is known: the base expense ratio is a different figure and never stands in.
    """
    return fetch_all(
        """
        SELECT f.scheme_code, f.plan_type,
               ff.ter_pct,
               ff.as_of_date AS ter_as_of_date, ff.ter_source, ff.turnover_pct
        FROM funds f
        LEFT JOIN LATERAL (
            SELECT ter_pct, ter_source, turnover_pct, as_of_date FROM fund_facts_monthly x
            WHERE x.scheme_code = f.scheme_code AND x.ter_pct IS NOT NULL
            ORDER BY as_of_date DESC LIMIT 1
        ) ff ON TRUE
        WHERE f.parent_fund_id = %s AND f.option_type = 'GROWTH' AND f.is_active = TRUE
        ORDER BY f.plan_type;
        """,
        (parent_fund_id,),
    )


def get_amc_summary(amc_name: str) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT amc_name,
               COUNT(DISTINCT parent_fund_id) AS fund_count,
               SUM(aum_cr) FILTER (WHERE aum_cr IS NOT NULL) AS reported_aum_cr,
               COUNT(*) FILTER (WHERE aum_cr IS NOT NULL) AS schemes_with_aum,
               MIN(first_nav) AS oldest_nav_date
        FROM (
            SELECT f.amc_name, f.parent_fund_id, f.aum_cr,
                   (SELECT MIN(nav_date) FROM nav_history n
                    WHERE n.scheme_code = f.scheme_code) AS first_nav
            FROM funds f WHERE f.amc_name = %s AND f.is_active = TRUE
        ) t
        GROUP BY amc_name;
        """,
        (amc_name,),
    )


def get_quarterly_aum(parent_fund_id: str) -> list[dict[str, Any]]:
    """AMFI quarterly average AUM of every plan/option of a fund."""
    return fetch_all(
        """
        SELECT q.scheme_code, f.plan_type, f.option_type, q.period_start, q.period_end,
               q.aaum_cr, q.source
        FROM fund_aum_quarterly q
        JOIN funds f ON f.scheme_code = q.scheme_code
        WHERE f.parent_fund_id = %s
        ORDER BY q.period_end, q.scheme_code;
        """,
        (parent_fund_id,),
    )


def get_quarter_average_navs(scheme_codes: list[int]) -> list[dict[str, Any]]:
    """Average NAV per calendar quarter (AMFI AAUM quarters are calendar quarters)."""
    if not scheme_codes:
        return []
    return fetch_all(
        """
        SELECT scheme_code, date_trunc('quarter', nav_date)::date AS period_start,
               AVG(nav) AS avg_nav
        FROM nav_history
        WHERE scheme_code = ANY(%s) AND nav > 0
        GROUP BY 1, 2;
        """,
        (scheme_codes,),
    )


def get_amc_aum_standing(amc_name: str) -> dict[str, Any] | None:
    """
    AMC's total average AUM in the latest AMFI quarter, its rank and industry share, and the
    same quarter a year earlier (schemes grouped by their current AMC name).
    """
    return fetch_one(
        """
        WITH latest AS (
            SELECT MAX(period_end) AS pe, (MAX(period_end) - INTERVAL '1 year')::date AS prev
            FROM fund_aum_quarterly
        ),
        by_amc AS (
            SELECT f.amc_name, q.period_end, SUM(q.aaum_cr) AS aaum_cr
            FROM fund_aum_quarterly q
            JOIN funds f ON f.scheme_code = q.scheme_code, latest
            WHERE q.period_end IN (latest.pe, latest.prev)
            GROUP BY f.amc_name, q.period_end
        ),
        ranked AS (
            SELECT amc_name, aaum_cr,
                   RANK() OVER (ORDER BY aaum_cr DESC) AS aaum_rank,
                   COUNT(*) OVER () AS amc_count,
                   SUM(aaum_cr) OVER () AS industry_aaum_cr
            FROM by_amc, latest WHERE period_end = latest.pe
        )
        SELECT r.amc_name, r.aaum_cr, r.aaum_rank, r.amc_count, r.industry_aaum_cr,
               latest.pe AS period_end, prev.aaum_cr AS prev_year_aaum_cr
        FROM ranked r
        CROSS JOIN latest
        LEFT JOIN by_amc prev ON prev.amc_name = r.amc_name AND prev.period_end = latest.prev
        WHERE r.amc_name = %s;
        """,
        (amc_name,),
    )


def get_amc_track_record(amc_name: str) -> dict[str, Any] | None:
    """Quartile spread of the AMC's Direct plans on trailing 3Y returns (latest ranking)."""
    return fetch_one(
        """
        SELECT COUNT(*) AS ranked_funds,
               ROUND(100.0 * AVG((r.quartile <= 2)::int), 2) AS top_half_pct,
               ROUND(100.0 * AVG((r.quartile = 1)::int), 2) AS top_quartile_pct,
               MAX(r.period_end) AS period_end
        FROM fund_peer_ranks r
        JOIN funds f ON f.scheme_code = r.scheme_code
        WHERE f.amc_name = %s AND r.metric = 'TRAILING_3Y' AND r.plan_type = 'DIRECT'
          AND r.period_end = (SELECT MAX(period_end) FROM fund_peer_ranks
                              WHERE metric = 'TRAILING_3Y');
        """,
        (amc_name,),
    )


def get_amc_average_ter(amc_name: str) -> dict[str, Any] | None:
    """Simple average total TER of the AMC's active Direct and Regular Growth plans."""
    return fetch_one(
        """
        SELECT ROUND(AVG(total_cost_pct) FILTER (WHERE plan_type = 'DIRECT'), 4)
                   AS avg_ter_direct_pct,
               ROUND(AVG(total_cost_pct) FILTER (WHERE plan_type = 'REGULAR'), 4)
                   AS avg_ter_regular_pct
        FROM funds
        WHERE amc_name = %s AND is_active = TRUE AND option_type = 'GROWTH'
          AND total_cost_pct IS NOT NULL;
        """,
        (amc_name,),
    )


def get_category_median_ter(scheme_code: int) -> dict[tuple[int, int], float]:
    """
    {(year, month): median TER} of active Growth plans in the scheme's category and plan
    type, from the monthly TER history.
    """
    rows = fetch_all(
        """
        SELECT EXTRACT(YEAR FROM x.as_of_date)::int AS y,
               EXTRACT(MONTH FROM x.as_of_date)::int AS m,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY x.ter_pct) AS median_ter
        FROM funds f
        JOIN funds g ON g.sebi_category = f.sebi_category AND g.plan_type = f.plan_type
                    AND g.option_type = 'GROWTH' AND g.is_active = TRUE
        JOIN fund_facts_monthly x ON x.scheme_code = g.scheme_code AND x.ter_pct IS NOT NULL
        WHERE f.scheme_code = %s
        GROUP BY 1, 2;
        """,
        (scheme_code,),
    )
    return {(r["y"], r["m"]): round(float(r["median_ter"]), 4) for r in rows}
