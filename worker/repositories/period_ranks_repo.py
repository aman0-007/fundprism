"""Storage for the category period-return ranks (``fund_period_ranks``)."""

from datetime import date

from calculators.period_ranks import NAV_LAG_DAYS, NavPoint, PeriodRankRow
from core.db import get_connection


def latest_universe_nav_date() -> date | None:
    """Latest NAV date among active Growth schemes with a SEBI category."""
    sql = """
        SELECT MAX(n.nav_date) AS d
        FROM nav_history n
        JOIN funds f ON f.scheme_code = n.scheme_code
        WHERE f.is_active = TRUE AND f.option_type = 'GROWTH' AND f.sebi_category IS NOT NULL
          AND n.nav_date >= CURRENT_DATE - 60;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        row = cur.fetchone()
    return row["d"] if row else None


def navs_on_or_before(on: date, lag_days: int = NAV_LAG_DAYS) -> dict[int, NavPoint]:
    """Each active Growth scheme's latest NAV within ``lag_days`` on or before ``on``."""
    sql = """
        SELECT DISTINCT ON (n.scheme_code) n.scheme_code, n.nav_date, n.nav
        FROM nav_history n
        JOIN funds f ON f.scheme_code = n.scheme_code
        WHERE f.is_active = TRUE AND f.option_type = 'GROWTH' AND f.sebi_category IS NOT NULL
          AND n.nav_date BETWEEN %(on)s::date - %(lag)s::int AND %(on)s AND n.nav > 0
        ORDER BY n.scheme_code, n.nav_date DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"on": on, "lag": lag_days})
        return {int(r["scheme_code"]): (r["nav_date"], float(r["nav"])) for r in cur.fetchall()}


def replace_period_ranks(rows: list[PeriodRankRow]) -> int:
    """Replaces the whole table: ranks are always for one common end date."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE fund_period_ranks;")
        with cur.copy(
            "COPY fund_period_ranks (scheme_code, period, sebi_category, plan_type, start_date, "
            "end_date, start_nav, end_nav, return_pct, rank, peer_count, quartile, "
            "previous_rank, previous_quartile) FROM STDIN"
        ) as copy:
            for r in rows:
                copy.write_row((r.scheme_code, r.period, r.sebi_category, r.plan_type,
                                r.start_date, r.end_date, r.start_nav, r.end_nav, r.return_pct,
                                r.rank, r.peer_count, r.quartile, r.previous_rank,
                                r.previous_quartile))
    return len(rows)
