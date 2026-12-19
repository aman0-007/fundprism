from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from core.db import get_connection


def upsert_fund_metrics(scheme_code: int, as_of_date: date, metrics: dict[str, Any]) -> None:
    """Overwrites the single latest pre-computed metrics row for a fund."""
    sql = """
        INSERT INTO fund_metrics_latest (
            scheme_code, as_of_date,
            ret_1w, ret_1m, ret_3m, ret_6m, ret_1y, ret_3y, ret_5y, ret_inception,
            std_dev_3y, beta_3y, alpha_3y, sharpe_3y, sortino_3y, r_squared_3y,
            tracking_error_1y, tracking_diff_1y,
            max_drawdown, avg_rolling_3y, min_rolling_3y, max_rolling_3y,
            upside_capture_3y, downside_capture_3y, calculated_at
        )
        VALUES (
            %(scheme_code)s, %(as_of_date)s,
            %(ret_1w)s, %(ret_1m)s, %(ret_3m)s, %(ret_6m)s,
            %(ret_1y)s, %(ret_3y)s, %(ret_5y)s, %(ret_inception)s,
            %(std_dev_3y)s, %(beta_3y)s, %(alpha_3y)s,
            %(sharpe_3y)s, %(sortino_3y)s, %(r_squared_3y)s,
            %(tracking_error_1y)s, %(tracking_diff_1y)s,
            %(max_drawdown)s, %(avg_rolling_3y)s, %(min_rolling_3y)s, %(max_rolling_3y)s,
            %(upside_capture_3y)s, %(downside_capture_3y)s, NOW()
        )
        ON CONFLICT (scheme_code) DO UPDATE SET
            as_of_date          = EXCLUDED.as_of_date,
            ret_1w              = EXCLUDED.ret_1w,
            ret_1m              = EXCLUDED.ret_1m,
            ret_3m              = EXCLUDED.ret_3m,
            ret_6m              = EXCLUDED.ret_6m,
            ret_1y              = EXCLUDED.ret_1y,
            ret_3y              = EXCLUDED.ret_3y,
            ret_5y              = EXCLUDED.ret_5y,
            ret_inception       = EXCLUDED.ret_inception,
            std_dev_3y          = EXCLUDED.std_dev_3y,
            beta_3y             = EXCLUDED.beta_3y,
            alpha_3y            = EXCLUDED.alpha_3y,
            sharpe_3y           = EXCLUDED.sharpe_3y,
            sortino_3y          = EXCLUDED.sortino_3y,
            r_squared_3y        = EXCLUDED.r_squared_3y,
            tracking_error_1y   = EXCLUDED.tracking_error_1y,
            tracking_diff_1y    = EXCLUDED.tracking_diff_1y,
            max_drawdown        = EXCLUDED.max_drawdown,
            avg_rolling_3y      = EXCLUDED.avg_rolling_3y,
            min_rolling_3y      = EXCLUDED.min_rolling_3y,
            max_rolling_3y      = EXCLUDED.max_rolling_3y,
            upside_capture_3y   = EXCLUDED.upside_capture_3y,
            downside_capture_3y = EXCLUDED.downside_capture_3y,
            calculated_at       = NOW();
    """

    payload = {
        "scheme_code": scheme_code,
        "as_of_date": as_of_date,
        "ret_1w": None,
        "ret_1m": None,
        "ret_3m": None,
        "ret_6m": None,
        "ret_1y": None,
        "ret_3y": None,
        "ret_5y": None,
        "ret_inception": None,
        "std_dev_3y": None,
        "beta_3y": None,
        "alpha_3y": None,
        "sharpe_3y": None,
        "sortino_3y": None,
        "r_squared_3y": None,
        "tracking_error_1y": None,
        "tracking_diff_1y": None,
        "max_drawdown": None,
        "avg_rolling_3y": None,
        "min_rolling_3y": None,
        "max_rolling_3y": None,
        "upside_capture_3y": None,
        "downside_capture_3y": None,
        **metrics,
    }

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, payload)


def upsert_chart_series(scheme_code: int, series_type: str, data: list[dict[str, Any]]) -> None:
    """Stores a pre-computed chart array ('rolling_3y', 'drawdown', 'monthly_heatmap') as JSONB."""
    sql = """
        INSERT INTO fund_chart_series (scheme_code, series_type, data, updated_at)
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (scheme_code, series_type) DO UPDATE SET
            data       = EXCLUDED.data,
            updated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code, series_type, Jsonb(data)))
