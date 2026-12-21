from datetime import date, timedelta
from typing import Any

from app.core.db import get_connection
from app.repositories.benchmark_repo import format_benchmark_meta


def get_fund_detail(scheme_code: int) -> dict[str, Any] | None:
    fund_sql = """
        SELECT
            f.scheme_code, f.parent_fund_id, f.scheme_name, f.amc_name,
            f.category, f.plan_type, f.option_type, f.is_passive,
            f.aum_cr, f.ber_pct, f.total_cost_pct, f.tax_treatment, f.riskometer,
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
            ret_1y, ret_3y, ret_5y, ret_inception,
            std_dev_3y, beta_3y, alpha_3y, sharpe_3y, sortino_3y, r_squared_3y,
            tracking_error_1y, tracking_diff_1y, max_drawdown,
            avg_rolling_3y, min_rolling_3y, max_rolling_3y,
            upside_capture_3y, downside_capture_3y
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
    return charts


def get_nav_history(scheme_code: int, period: str = "5Y") -> list[dict[str, Any]]:
    days_map = {"1M": 31, "6M": 183, "1Y": 366, "3Y": 1096, "5Y": 1827}
    cutoff = date.today() - timedelta(days=days_map[period]) if period in days_map else None

    if cutoff:
        sql = """
            SELECT nav_date, nav
            FROM nav_history
            WHERE scheme_code = %s AND nav_date >= %s
            ORDER BY nav_date ASC;
        """
        params: tuple[Any, ...] = (scheme_code, cutoff)
    else:
        sql = """
            SELECT nav_date, nav
            FROM nav_history
            WHERE scheme_code = %s
            ORDER BY nav_date ASC;
        """
        params = (scheme_code,)

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def get_latest_holdings(scheme_code: int) -> list[dict[str, Any]]:
    sql = """
        SELECT as_of_date, stock_isin, stock_name, asset_class, sector, market_cap, weight_pct
        FROM fund_holdings
        WHERE scheme_code = %s
          AND as_of_date = (
              SELECT MAX(as_of_date) FROM fund_holdings WHERE scheme_code = %s
          )
        ORDER BY weight_pct DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code, scheme_code))
        return list(cur.fetchall())