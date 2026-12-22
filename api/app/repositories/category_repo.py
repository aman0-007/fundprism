from datetime import date
from typing import Any

from app.repositories.common import fetch_all, fetch_one


def list_categories() -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT f.sebi_category, f.category_group,
               COUNT(*) AS scheme_count,
               COUNT(*) FILTER (WHERE f.plan_type = 'DIRECT' AND f.option_type = 'GROWTH')
                   AS direct_growth_count,
               COUNT(m.scheme_code) AS with_metrics_count
        FROM funds f
        LEFT JOIN fund_metrics_latest m ON m.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE AND f.sebi_category IS NOT NULL
        GROUP BY f.sebi_category, f.category_group
        ORDER BY f.category_group, f.sebi_category;
        """
    )


def get_calendar_rank_matrix(
    sebi_category: str, plan_type: str, from_year: int
) -> list[dict[str, Any]]:
    """Calendar-year ranks of every ranked scheme in a category since ``from_year``."""
    return fetch_all(
        """
        SELECT r.scheme_code, f.scheme_name, f.amc_name,
               EXTRACT(YEAR FROM r.period_end)::int AS year,
               r.return_pct, r.rank, r.peer_count, r.quartile, r.percentile
        FROM fund_peer_ranks r
        JOIN funds f ON f.scheme_code = r.scheme_code
        WHERE r.metric = 'CAL_YEAR' AND r.sebi_category = %s AND r.plan_type = %s
          AND EXTRACT(YEAR FROM r.period_end) >= %s
          AND r.period_end < CURRENT_DATE  -- full calendar years only
        ORDER BY f.scheme_name, year;
        """,
        (sebi_category, plan_type, from_year),
    )


def get_category_stat_history(
    sebi_category: str, plan_type: str, metric: str
) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT period_end, peer_count, mean_pct, median_pct, p25_pct, p75_pct
        FROM category_return_stats
        WHERE sebi_category = %s AND plan_type = %s AND metric = %s
          AND period_end < CURRENT_DATE  -- completed periods only
        ORDER BY period_end;
        """,
        (sebi_category, plan_type, metric),
    )


def get_period_ranks(sebi_category: str, plan_type: str) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT r.scheme_code, f.scheme_name, f.amc_name, r.period, r.start_date, r.end_date,
               r.start_nav, r.end_nav, r.return_pct, r.rank, r.peer_count, r.quartile,
               r.previous_rank, r.previous_quartile
        FROM fund_period_ranks r
        JOIN funds f ON f.scheme_code = r.scheme_code
        WHERE r.sebi_category = %s AND r.plan_type = %s
        ORDER BY f.scheme_name, r.scheme_code;
        """,
        (sebi_category, plan_type),
    )


def get_category_benchmark_id(sebi_category: str, plan_type: str) -> int | None:
    """Benchmark that most active Growth funds of the category and plan are mapped to."""
    row = fetch_one(
        """
        SELECT benchmark_id FROM funds
        WHERE sebi_category = %s AND plan_type = %s AND option_type = 'GROWTH'
          AND is_active = TRUE AND benchmark_id IS NOT NULL
        GROUP BY benchmark_id ORDER BY COUNT(*) DESC, benchmark_id LIMIT 1;
        """,
        (sebi_category, plan_type),
    )
    return int(row["benchmark_id"]) if row else None


def get_category_schemes(sebi_category: str, plan_type: str) -> list[dict[str, Any]]:
    """Active Growth schemes of a category and plan."""
    return fetch_all(
        """
        SELECT scheme_code, scheme_name FROM funds
        WHERE sebi_category = %s AND plan_type = %s AND option_type = 'GROWTH'
          AND is_active = TRUE
        ORDER BY scheme_name;
        """,
        (sebi_category, plan_type),
    )


def get_navs_on_or_before(
    scheme_codes: list[int], on: date, lag_days: int = 7
) -> dict[int, float]:
    """Each scheme's latest NAV within ``lag_days`` on or before ``on``."""
    if not scheme_codes:
        return {}
    rows = fetch_all(
        """
        SELECT DISTINCT ON (scheme_code) scheme_code, nav
        FROM nav_history
        WHERE scheme_code = ANY(%s) AND nav > 0
          AND nav_date BETWEEN %s::date - %s::int AND %s
        ORDER BY scheme_code, nav_date DESC;
        """,
        (scheme_codes, on, lag_days, on),
    )
    return {int(r["scheme_code"]): float(r["nav"]) for r in rows}
