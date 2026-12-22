from typing import Any

from app.repositories.common import fetch_all, fetch_one

PEER_METRIC_COLUMNS = (
    "ret_1y", "ret_3y", "ret_5y", "std_dev_3y", "sharpe_3y", "sortino_3y", "alpha_3y",
    "beta_3y", "upside_capture_3y", "downside_capture_3y", "max_drawdown", "max_drawdown_3y",
)
# Columns with a category median in /peers.
PEER_MEDIAN_COLUMNS = (*PEER_METRIC_COLUMNS, "ter_pct")


def get_fund_context(scheme_code: int) -> dict[str, Any] | None:
    """Identity, category and benchmark of a scheme."""
    return fetch_one(
        """
        SELECT scheme_code, scheme_name, parent_fund_id, amc_name, sebi_category,
               category_group, plan_type, option_type, benchmark_id, is_active
        FROM funds WHERE scheme_code = %s;
        """,
        (scheme_code,),
    )


def get_fund_series(scheme_code: int, series_types: tuple[str, ...]) -> dict[str, Any]:
    """{series_type: data, "updated_at": latest update} from fund_chart_series."""
    rows = fetch_all(
        """
        SELECT series_type, data, updated_at FROM fund_chart_series
        WHERE scheme_code = %s AND series_type = ANY(%s);
        """,
        (scheme_code, list(series_types)),
    )
    result: dict[str, Any] = {r["series_type"]: r["data"] for r in rows}
    result["updated_at"] = max((r["updated_at"] for r in rows), default=None)
    return result


def get_metrics_snapshot(scheme_code: int) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT as_of_date, risk_free_rate_pct, benchmark_id
        FROM fund_metrics_latest WHERE scheme_code = %s;
        """,
        (scheme_code,),
    )


def get_category_stats(
    sebi_category: str, plan_type: str, metrics: tuple[str, ...]
) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT metric, period_end, peer_count, mean_pct, median_pct, p25_pct, p75_pct
        FROM category_return_stats
        WHERE sebi_category = %s AND plan_type = %s AND metric = ANY(%s)
          AND period_end < CURRENT_DATE  -- completed periods only
        ORDER BY metric, period_end;
        """,
        (sebi_category, plan_type, list(metrics)),
    )


def get_category_peer_metrics(sebi_category: str, plan_type: str) -> list[dict[str, Any]]:
    """
    Latest metrics of every active Growth scheme in the same SEBI category and plan, best 3Y
    return first; ``rn`` is the 1-based position in that order.
    """
    cols = ", ".join(f"m.{c}" for c in PEER_METRIC_COLUMNS)
    return fetch_all(
        f"""
        SELECT f.scheme_code, f.scheme_name, f.amc_name, f.aum_cr, m.as_of_date, {cols},
               f.total_cost_pct AS ter_pct,
               ROW_NUMBER() OVER (ORDER BY m.ret_3y DESC NULLS LAST, f.scheme_code) AS rn
        FROM funds f
        JOIN fund_metrics_latest m ON m.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE AND f.option_type = 'GROWTH'
          AND f.sebi_category = %s AND f.plan_type = %s
        ORDER BY rn;
        """,
        (sebi_category, plan_type),
    )


def get_peer_rank_history(scheme_code: int, metrics: tuple[str, ...]) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT r.metric, r.period_end, r.return_pct, r.rank, r.peer_count, r.quartile,
               r.percentile, s.median_pct AS category_median_pct
        FROM fund_peer_ranks r
        LEFT JOIN category_return_stats s
          ON s.sebi_category = r.sebi_category AND s.plan_type = r.plan_type
         AND s.metric = r.metric AND s.period_end = r.period_end
        WHERE r.scheme_code = %s AND r.metric = ANY(%s)
          AND r.period_end < CURRENT_DATE  -- completed periods only
        ORDER BY r.metric, r.period_end;
        """,
        (scheme_code, list(metrics)),
    )
