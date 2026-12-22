from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from core.db import get_connection

METRIC_COLUMNS: tuple[str, ...] = (
    "ret_1w", "ret_1m", "ret_3m", "ret_6m", "ret_1y", "ret_2y", "ret_3y", "ret_5y", "ret_7y",
    "ret_10y", "ret_inception",
    "std_dev_3y", "beta_3y", "alpha_3y", "sharpe_3y", "sortino_3y", "r_squared_3y",
    "tracking_error_1y", "tracking_diff_1y",
    "max_drawdown", "avg_rolling_3y", "min_rolling_3y", "max_rolling_3y",
    "upside_capture_3y", "downside_capture_3y", "max_drawdown_3y",
    "upside_capture_max", "downside_capture_max",
    "treynor_3y", "information_ratio_3y", "tracking_error_3y",
    "history_start_date", "benchmark_id", "risk_free_rate_pct",
)

_COLUMN_LIST = ", ".join(METRIC_COLUMNS)
_VALUE_LIST = ", ".join(f"%({c})s" for c in METRIC_COLUMNS)
_UPDATE_LIST = ",\n            ".join(f"{c} = EXCLUDED.{c}" for c in METRIC_COLUMNS)


def upsert_fund_metrics(scheme_code: int, as_of_date: date, metrics: dict[str, Any]) -> None:
    """
    Overwrites the single latest pre-computed metrics row for a fund and keeps a month-end
    snapshot of it in ``fund_metrics_history`` (the current month's row is refreshed nightly
    and freezes once the month is over).
    """
    payload = {
        "scheme_code": scheme_code,
        "as_of_date": as_of_date,
        **dict.fromkeys(METRIC_COLUMNS),
        **{k: v for k, v in metrics.items() if k in METRIC_COLUMNS},
    }

    latest_sql = f"""
        INSERT INTO fund_metrics_latest (
            scheme_code, as_of_date, {_COLUMN_LIST}, calculated_at
        )
        VALUES (%(scheme_code)s, %(as_of_date)s, {_VALUE_LIST}, NOW())
        ON CONFLICT (scheme_code) DO UPDATE SET
            as_of_date = EXCLUDED.as_of_date,
            {_UPDATE_LIST},
            calculated_at = NOW();
    """
    history_sql = f"""
        INSERT INTO fund_metrics_history (
            scheme_code, snapshot_month, as_of_date, {_COLUMN_LIST}, calculated_at
        )
        VALUES (
            %(scheme_code)s, date_trunc('month', %(as_of_date)s::date)::date, %(as_of_date)s,
            {_VALUE_LIST}, NOW()
        )
        ON CONFLICT (scheme_code, snapshot_month) DO UPDATE SET
            as_of_date = EXCLUDED.as_of_date,
            {_UPDATE_LIST},
            calculated_at = NOW();
    """

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(latest_sql, payload)
        cur.execute(history_sql, payload)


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


def get_risk_free_series() -> list[tuple[date, float]]:
    """Returns (rate_date, rate_pct) rows ordered by date."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT rate_date, rate_pct FROM risk_free_rates ORDER BY rate_date;")
        return [(r["rate_date"], float(r["rate_pct"])) for r in cur.fetchall()]
