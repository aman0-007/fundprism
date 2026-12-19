from datetime import date

import pandas as pd

from core.db import get_connection
from validators.nav_validator import NavAnomaly, NavRecord


def upsert_nav_history(records: list[NavRecord]) -> int:
    """Bulk upserts validated daily NAVs into the nav_history hypertable."""
    if not records:
        return 0

    sql = """
        INSERT INTO nav_history (scheme_code, nav_date, nav)
        VALUES (%s, %s, %s)
        ON CONFLICT (scheme_code, nav_date) DO UPDATE SET
            nav = EXCLUDED.nav;
    """
    rows = [(r.scheme_code, r.nav_date, r.nav) for r in records]

    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)

    return len(rows)


def upsert_benchmark_history(rows: list[tuple[int, date, float]]) -> int:
    """Bulk upserts (benchmark_id, price_date, close_value) into benchmark_history."""
    if not rows:
        return 0

    sql = """
        INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
        VALUES (%s, %s, %s)
        ON CONFLICT (benchmark_id, price_date) DO UPDATE SET
            close_value = EXCLUDED.close_value;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)

    return len(rows)


def insert_anomalies(anomalies: list[NavAnomaly]) -> int:
    """Stores quarantined ±15% NAV spikes for review."""
    if not anomalies:
        return 0

    sql = """
        INSERT INTO nav_anomalies (
            scheme_code, nav_date, prev_nav, incoming_nav, pct_change
        )
        VALUES (%s, %s, %s, %s, %s);
    """
    rows = [
        (a.scheme_code, a.nav_date, a.prev_nav, a.incoming_nav, a.pct_change) for a in anomalies
    ]

    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)

    return len(rows)


def get_latest_navs_map() -> dict[int, float]:
    """
    Returns {scheme_code: latest_nav} for all funds in nav_history.
    Used by nav_validator.py to detect single-day ±15% jumps.
    """
    sql = """
        SELECT DISTINCT ON (scheme_code)
            scheme_code, nav
        FROM nav_history
        ORDER BY scheme_code, nav_date DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {row["scheme_code"]: float(row["nav"]) for row in cur.fetchall()}


def get_nav_series(scheme_code: int) -> pd.Series:
    """Loads full historical NAVs for a fund as a DatetimeIndex Pandas Series."""
    sql = """
        SELECT nav_date, nav
        FROM nav_history
        WHERE scheme_code = %s
        ORDER BY nav_date ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (scheme_code,))
        rows = cur.fetchall()

    if not rows:
        return pd.Series(dtype=float)

    dates = pd.to_datetime([r["nav_date"] for r in rows])
    values = [float(r["nav"]) for r in rows]
    return pd.Series(values, index=dates, name=str(scheme_code))


def get_benchmark_series(benchmark_id: int) -> pd.Series:
    """Loads full historical TRI values for a benchmark as a Pandas Series."""
    sql = """
        SELECT price_date, close_value
        FROM benchmark_history
        WHERE benchmark_id = %s
        ORDER BY price_date ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (benchmark_id,))
        rows = cur.fetchall()

    if not rows:
        return pd.Series(dtype=float)

    dates = pd.to_datetime([r["price_date"] for r in rows])
    values = [float(r["close_value"]) for r in rows]
    return pd.Series(values, index=dates, name=f"bench_{benchmark_id}")
