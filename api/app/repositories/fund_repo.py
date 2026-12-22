from datetime import date
from typing import Any

from app.core.db import get_connection
from app.repositories.benchmark_repo import format_benchmark_meta
from app.repositories.common import latest_nav_date, window_start
from app.services.series import dated_values


def get_fund_detail(scheme_code: int) -> dict[str, Any] | None:
    fund_sql = """
        SELECT
            f.scheme_code, f.parent_fund_id, f.scheme_name, f.amc_name,
            f.category, f.plan_type, f.option_type, f.is_passive,
            f.aum_cr, f.aum_as_of_date, f.aum_source, f.ber_pct, f.total_cost_pct AS ter_pct,
            f.ter_as_of_date, f.tax_treatment, f.riskometer,
            f.sebi_category, f.category_group, f.benchmark_source, f.is_active,
            n.nav AS latest_nav, n.nav_date AS latest_nav_date,
            b.benchmark_id AS b_id, b.name AS b_name,
            b.code AS b_code, b.is_tri AS b_is_tri
        FROM funds f
        LEFT JOIN benchmarks b ON f.benchmark_id = b.benchmark_id
        LEFT JOIN LATERAL (
            SELECT nav, nav_date
            FROM nav_history
            WHERE scheme_code = f.scheme_code
            ORDER BY nav_date DESC
            LIMIT 1
        ) n ON TRUE
        WHERE f.scheme_code = %s;
    """
    metrics_sql = """
        SELECT
            as_of_date, ret_1w, ret_1m, ret_3m, ret_6m,
            ret_1y, ret_2y, ret_3y, ret_5y, ret_7y, ret_10y, ret_inception,
            std_dev_3y, beta_3y, alpha_3y, sharpe_3y, sortino_3y, r_squared_3y,
            tracking_error_1y, tracking_diff_1y, max_drawdown, max_drawdown_3y,
            avg_rolling_3y, min_rolling_3y, max_rolling_3y,
            upside_capture_3y, downside_capture_3y, upside_capture_max, downside_capture_max,
            treynor_3y, information_ratio_3y, tracking_error_3y,
            history_start_date, risk_free_rate_pct
        FROM fund_metrics_latest
        WHERE scheme_code = %s;
    """
    variants_sql = """
        SELECT DISTINCT ON (plan_type, option_type)
            scheme_code, scheme_name, plan_type, option_type
        FROM funds
        WHERE parent_fund_id = %s AND is_active = TRUE
        ORDER BY plan_type ASC, option_type ASC, scheme_code ASC;
    """

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(fund_sql, (scheme_code,))
        fund = cur.fetchone()
        if not fund:
            return None

        b_id = fund.pop("b_id")
        b_name = fund.pop("b_name")
        b_code = fund.pop("b_code")
        b_is_tri = fund.pop("b_is_tri")
        fund["benchmark"] = (
            format_benchmark_meta(
                {
                    "benchmark_id": b_id,
                    "name": b_name,
                    "code": b_code,
                    "is_tri": b_is_tri,
                }
            )
            if b_id is not None
            else None
        )
        fund["source"] = "AMFI / MFapi.in"

        cur.execute(metrics_sql, (scheme_code,))
        fund["metrics"] = cur.fetchone()

        cur.execute(variants_sql, (fund["parent_fund_id"],))
        fund["variants"] = list(cur.fetchall())

    return fund


def get_fund_charts(scheme_code: int) -> dict[str, Any] | None:
    exists_sql = "SELECT 1 FROM funds WHERE scheme_code = %s;"
    charts_sql = """
        SELECT series_type, data, updated_at
        FROM fund_chart_series
        WHERE scheme_code = %s;
    """
    charts: dict[str, Any] = {
        "scheme_code": scheme_code,
        "updated_at": None,
        "as_of_date": None,
        "source": "AMFI / MFapi.in",
        "drawdown": [],
        "rolling_1y": [],
        "rolling_3y": [],
        "rolling_5y": [],
        "monthly_heatmap": [],
        "calendar_returns": [],
    }
    max_updated_at = None
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(exists_sql, (scheme_code,))
        if not cur.fetchone():
            return None

        cur.execute(charts_sql, (scheme_code,))
        for row in cur.fetchall():
            series_type = row["series_type"]
            if series_type in charts:
                charts[series_type] = row["data"]
            updated_at = row["updated_at"]
            if updated_at and (max_updated_at is None or updated_at > max_updated_at):
                max_updated_at = updated_at

    charts["updated_at"] = max_updated_at
    for key, value_key in _DATED_SERIES.items():
        charts[key] = dated_values(charts[key], value_key)
    charts["as_of_date"] = _last_point_date(charts)
    return charts


# Stored chart series -> key of their value (served as {date, value}).
_DATED_SERIES = {
    "drawdown": "drawdown_pct",
    "rolling_1y": "rolling_cagr",
    "rolling_3y": "rolling_cagr",
    "rolling_5y": "rolling_cagr",
}


def _last_point_date(charts: dict[str, Any]) -> date | None:
    """Data as-of date of the stored series (date of the latest drawdown/rolling point)."""
    candidates = [
        series[-1].get("date")
        for key in ("drawdown", "rolling_1y")
        if (series := charts.get(key))
    ]
    dates = [d if isinstance(d, date) else date.fromisoformat(d) for d in candidates if d]
    return max(dates) if dates else None


def get_nav_history(
    scheme_code: int,
    period: str = "5Y",
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """NAV points for a preset period (relative to the latest NAV) or an explicit range."""
    start = window_start(latest_nav_date(scheme_code, end_date), period, start_date)
    sql = """
        SELECT nav_date, nav
        FROM nav_history
        WHERE scheme_code = %s
          AND (%s::date IS NULL OR nav_date >= %s::date)
          AND (%s::date IS NULL OR nav_date <= %s::date)
        ORDER BY nav_date ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code, start, start, end_date, end_date))
        return list(cur.fetchall())


def get_latest_holdings(
    scheme_code: int, as_of: date | None = None, benchmark_id: int | None = None
) -> list[dict[str, Any]]:
    """
    Holdings of the latest snapshot (or of the snapshot on/before ``as_of``) of
    ``scheme_code``, which must be the scheme that discloses the portfolio (see
    ``portfolio_repo.resolve_portfolio_scheme``). Empty security fields are filled from
    ``security_master``. ``bench_weight_pct`` is the weight in ``benchmark_id``'s latest
    constituent snapshot on/before the holdings date; ``bench_loaded`` tells whether such a
    snapshot exists.
    """
    sql = """
        SELECT h.as_of_date, h.stock_isin AS isin, h.stock_name AS security_name, h.asset_class,
               COALESCE(h.sector, m.sector) AS sector,
               COALESCE(h.market_cap, m.market_cap_class) AS market_cap_class,
               h.weight_pct,
               COALESCE(h.industry, m.industry) AS industry,
               COALESCE(h.issuer, m.issuer) AS issuer,
               COALESCE(h.credit_rating, m.credit_rating) AS credit_rating,
               COALESCE(h.maturity_date, m.maturity_date) AS maturity_date,
               h.ytm_pct, m.coupon_pct, m.instrument_type,
               c.weight_pct AS bench_weight_pct,
               snap.d IS NOT NULL AS bench_loaded
        FROM fund_holdings h
        LEFT JOIN security_master m ON m.isin = h.stock_isin
        LEFT JOIN LATERAL (
            SELECT MAX(as_of_date) AS d FROM benchmark_constituents
            WHERE benchmark_id = %(bid)s AND as_of_date <= h.as_of_date
        ) snap ON TRUE
        LEFT JOIN benchmark_constituents c
          ON c.benchmark_id = %(bid)s AND c.as_of_date = snap.d AND c.isin = h.stock_isin
        WHERE h.scheme_code = %(code)s
          AND h.as_of_date = (
              SELECT MAX(as_of_date) FROM fund_holdings
              WHERE scheme_code = %(code)s
                AND (%(as_of)s::date IS NULL OR as_of_date <= %(as_of)s::date)
          )
        ORDER BY h.weight_pct DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"code": scheme_code, "as_of": as_of, "bid": benchmark_id})
        return list(cur.fetchall())


def list_holding_dates(scheme_code: int) -> list[date]:
    sql = """
        SELECT DISTINCT as_of_date FROM fund_holdings
        WHERE scheme_code = %s ORDER BY as_of_date DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code,))
        return [r["as_of_date"] for r in cur.fetchall()]