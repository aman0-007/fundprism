from datetime import date

import pandas as pd

from core.db import get_connection
from validators.nav_validator import NavAnomaly, NavRecord, PendingAnomaly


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
    """
    Stores quarantined ±15% NAV spikes for review. Returns the number of new rows.

    AMFI keeps publishing the same NAV for a scheme until it changes (holidays, stale or
    placeholder NAVs), so an anomaly already recorded for the same scheme, date and NAV is
    not inserted again.
    """
    if not anomalies:
        return 0

    # Non-positive NAVs can never be genuine: they are rejected immediately instead of queued.
    sql = """
        INSERT INTO nav_anomalies (
            scheme_code, nav_date, prev_nav, incoming_nav, pct_change,
            status, resolution, resolved_at
        )
        SELECT
            %(scheme_code)s::int, %(nav_date)s::date, %(prev_nav)s::numeric,
            %(incoming_nav)s::numeric, %(pct_change)s::numeric,
            CASE WHEN %(rejected)s::boolean THEN 'REJECTED' ELSE 'PENDING' END,
            CASE WHEN %(rejected)s::boolean THEN 'NON_POSITIVE_NAV' END,
            CASE WHEN %(rejected)s::boolean THEN NOW() END
        WHERE NOT EXISTS (
            SELECT 1 FROM nav_anomalies
            WHERE scheme_code = %(scheme_code)s::int
              AND nav_date = %(nav_date)s::date
              AND incoming_nav = %(incoming_nav)s::numeric
        );
    """
    rows = [
        {
            "scheme_code": a.scheme_code,
            "nav_date": a.nav_date,
            "prev_nav": a.prev_nav,
            "incoming_nav": a.incoming_nav,
            "pct_change": a.pct_change,
            "rejected": a.incoming_nav <= 0,
        }
        for a in anomalies
    ]

    inserted = 0
    with get_connection() as conn, conn.cursor() as cur:
        for row in rows:
            cur.execute(sql, row)
            inserted += cur.rowcount

    return inserted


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


def get_pending_anomalies() -> dict[int, PendingAnomaly]:
    """Latest PENDING quarantined (positive) NAV per scheme."""
    sql = """
        SELECT DISTINCT ON (scheme_code) id, scheme_code, nav_date, incoming_nav
        FROM nav_anomalies
        WHERE status = 'PENDING' AND incoming_nav > 0
        ORDER BY scheme_code, nav_date DESC, id DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return {
            int(r["scheme_code"]): PendingAnomaly(
                anomaly_id=int(r["id"]),
                scheme_code=int(r["scheme_code"]),
                nav_date=r["nav_date"],
                incoming_nav=float(r["incoming_nav"]),
            )
            for r in cur.fetchall()
        }


def resolve_anomalies(anomaly_ids: list[int], status: str, resolution: str) -> int:
    """Marks anomalies APPROVED/REJECTED; older PENDING rows of the same scheme are closed too."""
    if not anomaly_ids:
        return 0
    sql = """
        WITH target AS (
            SELECT scheme_code, nav_date FROM nav_anomalies WHERE id = ANY(%s)
        )
        UPDATE nav_anomalies a
        SET status = %s, resolution = %s, resolved_at = NOW()
        FROM target t
        WHERE a.scheme_code = t.scheme_code
          AND a.status = 'PENDING'
          AND a.nav_date <= t.nav_date;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (anomaly_ids, status, resolution))
        return cur.rowcount


def find_schemes_with_recent_gaps(lookback_days: int = 45, limit: int = 150) -> list[int]:
    """
    Backfilled, active Growth schemes missing NAVs on recent market days.

    The market calendar is inferred as dates on which at least half of the schemes that
    published in the window have a NAV (handles holidays without a holiday table).
    """
    sql = """
        WITH window_navs AS (
            SELECT scheme_code, nav_date
            FROM nav_history
            WHERE nav_date >= CURRENT_DATE - %(days)s * INTERVAL '1 day'
        ),
        publishers AS (
            SELECT COUNT(DISTINCT scheme_code) AS n FROM window_navs
        ),
        calendar AS (
            SELECT nav_date
            FROM window_navs
            GROUP BY nav_date
            HAVING COUNT(*) >= 0.5 * (SELECT n FROM publishers)
        ),
        coverage AS (
            SELECT w.scheme_code, COUNT(*) AS present, MIN(w.nav_date) AS first_seen
            FROM window_navs w
            JOIN calendar c ON c.nav_date = w.nav_date
            GROUP BY w.scheme_code
        )
        SELECT f.scheme_code,
               (SELECT COUNT(*) FROM calendar c WHERE c.nav_date >= cv.first_seen)
                   - cv.present AS missing
        FROM funds f
        JOIN coverage cv ON cv.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE
          AND f.option_type = 'GROWTH'
          AND f.history_backfilled_at IS NOT NULL
        ORDER BY missing DESC
        LIMIT %(limit)s;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"days": lookback_days, "limit": limit})
        return [int(r["scheme_code"]) for r in cur.fetchall() if int(r["missing"]) > 0]
