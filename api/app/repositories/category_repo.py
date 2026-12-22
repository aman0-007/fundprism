from typing import Any

from app.repositories.common import fetch_all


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
