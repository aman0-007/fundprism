"""
Storage for reference data derived inside the pipeline.

Every writer here labels rows with a ``DERIVED_*`` source and never overwrites rows that came
from an import: official data always wins.
"""

from datetime import date
from typing import Any

import pandas as pd

from calculators.sampling import complete_months
from core.db import get_connection
from domain.benchmarks import ProxyCandidate

DERIVED_PREFIX = "DERIVED"


def _fetch(sql: str, params: Any = None) -> list[dict[str, Any]]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


# --- Index-fund proxies -----------------------------------------------------------------

def list_index_fund_candidates() -> list[ProxyCandidate]:
    """Active Direct Growth index funds with their NAV history span."""
    rows = _fetch(
        """
        SELECT f.scheme_code, f.scheme_name, MIN(n.nav_date) AS first_nav, COUNT(*) AS points
        FROM funds f
        JOIN nav_history n ON n.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE AND f.plan_type = 'DIRECT' AND f.option_type = 'GROWTH'
          AND f.sebi_category LIKE 'Index Fund%%'
        GROUP BY f.scheme_code, f.scheme_name;
        """
    )
    return [
        ProxyCandidate(int(r["scheme_code"]), r["scheme_name"], r["first_nav"], int(r["points"]))
        for r in rows
    ]


def get_benchmark_sources() -> dict[str, dict[str, Any]]:
    """{code: {benchmark_id, source, proxy_scheme_code}} for every benchmark."""
    rows = _fetch("SELECT code, benchmark_id, source, proxy_scheme_code FROM benchmarks;")
    return {r["code"]: r for r in rows}


def copy_proxy_history(benchmark_id: int, scheme_code: int) -> int:
    """Copies the proxy fund's full NAV history into benchmark_history."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
            SELECT %s, nav_date, nav FROM nav_history WHERE scheme_code = %s AND nav > 0
            ON CONFLICT (benchmark_id, price_date) DO UPDATE SET close_value = EXCLUDED.close_value;
            """,
            (benchmark_id, scheme_code),
        )
        return cur.rowcount


# --- Risk-free rate ---------------------------------------------------------------------

def choose_liquid_fund() -> int | None:
    """Active Direct Growth liquid fund with the longest NAV history."""
    rows = _fetch(
        """
        SELECT f.scheme_code
        FROM funds f JOIN nav_history n ON n.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE AND f.plan_type = 'DIRECT' AND f.option_type = 'GROWTH'
          AND f.sebi_category = 'Liquid Fund'
        GROUP BY f.scheme_code
        HAVING COUNT(*) >= 250
        ORDER BY MIN(n.nav_date), COUNT(*) DESC, f.scheme_code
        LIMIT 1;
        """
    )
    return int(rows[0]["scheme_code"]) if rows else None


def write_derived_risk_free(rows: list[tuple[date, float]], source: str) -> int:
    if not rows:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO risk_free_rates (rate_date, rate_pct, source) VALUES (%s, %s, %s)
            ON CONFLICT (rate_date) DO UPDATE
                SET rate_pct = EXCLUDED.rate_pct, source = EXCLUDED.source
                WHERE risk_free_rates.source LIKE 'DERIVED%%';
            """,
            [(d, r, source) for d, r in rows],
        )
    return len(rows)


def load_monthly_risk_free_pct() -> pd.Series:
    """Monthly risk-free return (%) = annual rate / 12, at month ends."""
    rows = _fetch(
        """
        SELECT DISTINCT ON (date_trunc('month', rate_date))
            (date_trunc('month', rate_date) + INTERVAL '1 month - 1 day')::date AS month_end,
            rate_pct
        FROM risk_free_rates ORDER BY date_trunc('month', rate_date), rate_date DESC;
        """
    )
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series(
        [float(r["rate_pct"]) / 12.0 for r in rows],
        index=pd.to_datetime([r["month_end"] for r in rows]),
    )


# --- Factor returns ---------------------------------------------------------------------

def load_index_monthly_returns() -> pd.DataFrame:
    """
    Monthly returns (%) of every benchmark, columns = benchmark code. The running calendar
    month is left out: it has no month end yet.
    """
    rows = _fetch(
        """
        SELECT DISTINCT ON (b.code, date_trunc('month', h.price_date))
            b.code,
            (date_trunc('month', h.price_date) + INTERVAL '1 month - 1 day')::date AS month_end,
            h.close_value
        FROM benchmark_history h JOIN benchmarks b ON b.benchmark_id = h.benchmark_id
        ORDER BY b.code, date_trunc('month', h.price_date), h.price_date DESC;
        """
    )
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    frame["month_end"] = pd.to_datetime(frame["month_end"])
    frame["close_value"] = frame["close_value"].astype(float)
    levels = frame.pivot_table(index="month_end", columns="code", values="close_value")
    levels = complete_months(levels.sort_index(), date.today())
    return levels.pct_change(fill_method=None) * 100.0


def imported_factor_codes() -> set[str]:
    rows = _fetch(
        "SELECT DISTINCT factor_code FROM factor_returns WHERE source NOT LIKE 'DERIVED%%';"
    )
    return {r["factor_code"] for r in rows}


def write_derived_factor_returns(factors: pd.DataFrame, source: str) -> int:
    rows = [
        (code, ts.date(), float(value), source)
        for code in factors.columns
        for ts, value in factors[code].dropna().items()
    ]
    if not rows:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO factor_returns (factor_code, return_date, return_pct, frequency, source)
            VALUES (%s, %s, %s, 'M', %s)
            ON CONFLICT (factor_code, return_date, frequency) DO UPDATE
                SET return_pct = EXCLUDED.return_pct, source = EXCLUDED.source
                WHERE factor_returns.source LIKE 'DERIVED%%';
            """,
            rows,
        )
    return len(rows)


# --- Constituents & market-cap classes --------------------------------------------------

def latest_proxy_fund_holdings() -> list[dict[str, Any]]:
    """Latest disclosed holdings of every proxy-fund benchmark without official constituents."""
    return _fetch(
        """
        SELECT b.benchmark_id, b.code, h.as_of_date, h.stock_isin, h.stock_name, h.asset_class,
               h.weight_pct
        FROM benchmarks b
        JOIN fund_holdings h ON h.scheme_code = b.proxy_scheme_code
        WHERE b.source = 'PROXY_FUND'
          AND h.as_of_date = (SELECT MAX(as_of_date) FROM fund_holdings x
                              WHERE x.scheme_code = b.proxy_scheme_code)
          AND NOT EXISTS (
              SELECT 1 FROM benchmark_constituents c
              WHERE c.benchmark_id = b.benchmark_id
                AND (c.source IS NULL OR c.source NOT LIKE 'DERIVED%%')
          )
        ORDER BY b.benchmark_id;
        """
    )


def replace_derived_constituents(
    benchmark_id: int, as_of: date, rows: list[dict[str, Any]], source: str
) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM benchmark_constituents WHERE benchmark_id = %s AND as_of_date = %s "
            "AND source LIKE 'DERIVED%%';",
            (benchmark_id, as_of),
        )
        cur.executemany(
            """
            INSERT INTO benchmark_constituents
                (benchmark_id, as_of_date, isin, security_name, weight_pct, source)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (benchmark_id, as_of_date, isin) DO NOTHING;
            """,
            [(benchmark_id, as_of, r["isin"], r["security_name"], r["weight_pct"], source)
             for r in rows],
        )
    return len(rows)


def latest_constituent_members() -> dict[str, set[str]]:
    """{benchmark code: ISINs of its latest constituent snapshot} (any source)."""
    rows = _fetch(
        """
        SELECT b.code, c.isin
        FROM benchmark_constituents c
        JOIN benchmarks b ON b.benchmark_id = c.benchmark_id
        WHERE c.as_of_date = (SELECT MAX(as_of_date) FROM benchmark_constituents x
                              WHERE x.benchmark_id = c.benchmark_id);
        """
    )
    members: dict[str, set[str]] = {}
    for r in rows:
        members.setdefault(r["code"], set()).add(r["isin"])
    return members


def held_domestic_equity_isins() -> set[str]:
    rows = _fetch(
        "SELECT DISTINCT stock_isin FROM fund_holdings "
        "WHERE asset_class = 'EQUITY' AND stock_isin LIKE 'INE%%';"
    )
    return {r["stock_isin"] for r in rows}


def write_derived_cap_classes(classes: dict[str, str], source: str) -> int:
    """Sets market_cap_class unless an imported class exists for the ISIN."""
    if not classes:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO security_master (isin, market_cap_class, source) VALUES (%s, %s, %s)
            ON CONFLICT (isin) DO UPDATE SET
                market_cap_class = EXCLUDED.market_cap_class,
                source = CASE WHEN security_master.source IS NULL
                                OR security_master.source LIKE 'DERIVED%%'
                              THEN EXCLUDED.source ELSE security_master.source END,
                updated_at = NOW()
            WHERE security_master.market_cap_class IS NULL
               OR security_master.source IS NULL
               OR security_master.source LIKE 'DERIVED%%';
            """,
            [(isin, cls, source) for isin, cls in classes.items()],
        )
    return len(classes)


def latest_constituents(benchmark_id: int) -> tuple[date | None, list[dict[str, Any]]]:
    """(as-of date, rows) of a benchmark's latest constituent snapshot, any source."""
    rows = _fetch(
        """
        SELECT as_of_date, isin, security_name, sector, weight_pct
        FROM benchmark_constituents
        WHERE benchmark_id = %s
          AND as_of_date = (SELECT MAX(as_of_date) FROM benchmark_constituents
                            WHERE benchmark_id = %s);
        """,
        (benchmark_id, benchmark_id),
    )
    return (rows[0]["as_of_date"] if rows else None), rows


def has_constituents_other_than(benchmark_id: int, source: str) -> bool:
    rows = _fetch(
        "SELECT 1 FROM benchmark_constituents WHERE benchmark_id = %s "
        "AND (source IS NULL OR source <> %s) LIMIT 1;",
        (benchmark_id, source),
    )
    return bool(rows)


def replace_blend_constituents(
    benchmark_id: int, as_of: date | None, rows: list[dict[str, Any]], source: str
) -> int:
    """Replaces every ``source`` (blend) snapshot of the benchmark; [] just removes them."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "DELETE FROM benchmark_constituents WHERE benchmark_id = %s AND source = %s;",
            (benchmark_id, source),
        )
        if rows and as_of is not None:
            cur.executemany(
                """
                INSERT INTO benchmark_constituents
                    (benchmark_id, as_of_date, isin, security_name, sector, weight_pct, source)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (benchmark_id, as_of_date, isin) DO NOTHING;
                """,
                [(benchmark_id, as_of, r["isin"], r.get("security_name"), r.get("sector"),
                  r["weight_pct"], source) for r in rows],
            )
    return len(rows) if as_of is not None else 0
