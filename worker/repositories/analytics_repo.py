"""Data access for the monthly analytics job (peer ranks, portfolio stats, factors, attribution)."""

from datetime import date
from typing import Any, NamedTuple

import pandas as pd
from psycopg.types.json import Jsonb

from calculators.attribution import AttributionResult
from calculators.factors import FactorExposure
from calculators.peers import CategoryStatRow, PeerRankRow
from calculators.portfolio import Holding, PortfolioStats
from calculators.sampling import complete_months
from core.db import get_connection

# A month-end NAV older than this (days before the month end) is treated as missing.
_MONTH_END_TOLERANCE_DAYS = 7
# Prices/valuations further than this from the requested date are not used.
_VALUATION_LOOKBACK_DAYS = 10


# --------------------------------------------------------------------------- NAV matrices
def load_month_end_navs(scheme_codes: list[int] | None = None) -> pd.DataFrame:
    """
    Month-end NAV matrix (index = month end, columns = scheme_code) for Growth schemes. The
    running calendar month is left out: it has no month end yet.
    """
    sql = """
        SELECT DISTINCT ON (n.scheme_code, date_trunc('month', n.nav_date))
            n.scheme_code,
            (date_trunc('month', n.nav_date) + INTERVAL '1 month - 1 day')::date AS month_end,
            n.nav_date,
            n.nav
        FROM nav_history n
        JOIN funds f ON f.scheme_code = n.scheme_code
        WHERE f.option_type = 'GROWTH'
          AND (%(codes)s::int[] IS NULL OR n.scheme_code = ANY(%(codes)s::int[]))
        ORDER BY n.scheme_code, date_trunc('month', n.nav_date), n.nav_date DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"codes": scheme_codes})
        rows = cur.fetchall()
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df["month_end"] = pd.to_datetime(df["month_end"])
    df["nav_date"] = pd.to_datetime(df["nav_date"])
    fresh = (df["month_end"] - df["nav_date"]).dt.days <= _MONTH_END_TOLERANCE_DAYS
    df = df[fresh]
    matrix = df.pivot(index="month_end", columns="scheme_code", values="nav").astype(float)
    return complete_months(matrix.sort_index(), date.today())


def delete_unfinished_month_rows(today: date) -> dict[str, int]:
    """
    Removes derived rows dated in the running calendar month (written by older runs that
    treated the unfinished month as complete). Imported factor returns are kept.
    """
    month_start = today.replace(day=1)
    statements = {
        "factor_returns": "DELETE FROM factor_returns WHERE return_date >= %s "
                          "AND source LIKE 'DERIVED%%';",
        "fund_peer_ranks": "DELETE FROM fund_peer_ranks WHERE period_end >= %s;",
        "category_return_stats": "DELETE FROM category_return_stats WHERE period_end >= %s;",
    }
    removed: dict[str, int] = {}
    with get_connection() as conn, conn.cursor() as cur:
        for table, sql in statements.items():
            cur.execute(sql, (month_start,))
            removed[table] = cur.rowcount
    return removed


def load_peer_universe() -> pd.DataFrame:
    """Active Growth schemes with a normalized category, indexed by scheme_code."""
    sql = """
        SELECT scheme_code, sebi_category, plan_type
        FROM funds
        WHERE is_active = TRUE AND option_type = 'GROWTH' AND sebi_category IS NOT NULL;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    if not rows:
        return pd.DataFrame(columns=["sebi_category", "plan_type"])
    return pd.DataFrame(rows).set_index("scheme_code")


def replace_peer_ranks(
    ranks: list[PeerRankRow], stats: list[CategoryStatRow], since: date | None
) -> None:
    """Replaces ranks/stats for periods on/after ``since`` (all periods when None)."""
    with get_connection() as conn, conn.cursor() as cur:
        if since is None:
            cur.execute("TRUNCATE fund_peer_ranks, category_return_stats;")
        else:
            cur.execute("DELETE FROM fund_peer_ranks WHERE period_end >= %s;", (since,))
            cur.execute("DELETE FROM category_return_stats WHERE period_end >= %s;", (since,))

        with cur.copy(
            "COPY fund_peer_ranks (scheme_code, metric, period_end, sebi_category, plan_type, "
            "return_pct, rank, peer_count, quartile, percentile) FROM STDIN"
        ) as copy:
            for r in ranks:
                copy.write_row(
                    (r.scheme_code, r.metric, r.period_end, r.sebi_category, r.plan_type,
                     r.return_pct, r.rank, r.peer_count, r.quartile, r.percentile)
                )
        with cur.copy(
            "COPY category_return_stats (sebi_category, plan_type, metric, period_end, "
            "peer_count, mean_pct, median_pct, p25_pct, p75_pct) FROM STDIN"
        ) as copy:
            for s in stats:
                copy.write_row(
                    (s.sebi_category, s.plan_type, s.metric, s.period_end, s.peer_count,
                     s.mean_pct, s.median_pct, s.p25_pct, s.p75_pct)
                )


# --------------------------------------------------------------------------- holdings
def list_holding_snapshots(since: date | None, only_missing: bool) -> list[tuple[int, date]]:
    sql = """
        SELECT DISTINCT h.scheme_code, h.as_of_date
        FROM fund_holdings h
        LEFT JOIN fund_portfolio_stats s
          ON s.scheme_code = h.scheme_code AND s.as_of_date = h.as_of_date
        WHERE (%(since)s::date IS NULL OR h.as_of_date >= %(since)s::date)
          AND (NOT %(only_missing)s OR s.scheme_code IS NULL)
        ORDER BY h.scheme_code, h.as_of_date;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"since": since, "only_missing": only_missing})
        return [(int(r["scheme_code"]), r["as_of_date"]) for r in cur.fetchall()]


def _to_float(value: Any) -> float | None:
    return float(value) if value is not None else None


def load_enriched_holdings(scheme_code: int, as_of: date) -> list[Holding]:
    """Holdings with gaps filled from security_master and the nearest valuation."""
    sql = """
        SELECT h.stock_isin, h.stock_name, h.asset_class, h.weight_pct,
               COALESCE(h.sector, m.sector) AS sector,
               COALESCE(h.market_cap, m.market_cap_class) AS market_cap,
               COALESCE(h.credit_rating, m.credit_rating) AS credit_rating,
               COALESCE(h.maturity_date, m.maturity_date) AS maturity_date,
               COALESCE(h.issuer, m.issuer) AS issuer,
               h.ytm_pct,
               v.pe, v.pb
        FROM fund_holdings h
        LEFT JOIN security_master m ON m.isin = h.stock_isin
        LEFT JOIN LATERAL (
            SELECT pe, pb
            FROM security_valuations sv
            WHERE sv.isin = h.stock_isin
              AND sv.as_of_date BETWEEN h.as_of_date - %(lookback)s::int AND h.as_of_date
            ORDER BY sv.as_of_date DESC
            LIMIT 1
        ) v ON TRUE
        WHERE h.scheme_code = %(code)s AND h.as_of_date = %(as_of)s;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"code": scheme_code, "as_of": as_of,
                          "lookback": _VALUATION_LOOKBACK_DAYS})
        rows = cur.fetchall()
    return [
        Holding(
            isin=r["stock_isin"],
            name=r["stock_name"],
            asset_class=(r["asset_class"] or "OTHER").upper(),
            weight_pct=float(r["weight_pct"]),
            sector=r["sector"],
            market_cap=(r["market_cap"] or "").upper() or None,
            credit_rating=r["credit_rating"],
            maturity_date=r["maturity_date"],
            ytm_pct=_to_float(r["ytm_pct"]),
            issuer=r["issuer"],
            pe=_to_float(r["pe"]),
            pb=_to_float(r["pb"]),
        )
        for r in rows
    ]


def load_benchmark_equity(scheme_code: int, as_of: date) -> list[Holding]:
    """
    Constituents of the scheme's benchmark (latest snapshot on/before ``as_of``) as equity
    holdings with market-cap class and the nearest P/E, P/B.
    """
    sql = """
        SELECT c.isin, COALESCE(c.security_name, m.security_name, c.isin) AS name,
               c.weight_pct, COALESCE(c.sector, m.sector) AS sector,
               m.market_cap_class, v.pe, v.pb
        FROM funds f
        JOIN benchmark_constituents c ON c.benchmark_id = f.benchmark_id
        LEFT JOIN security_master m ON m.isin = c.isin
        LEFT JOIN LATERAL (
            SELECT pe, pb FROM security_valuations sv
            WHERE sv.isin = c.isin
              AND sv.as_of_date BETWEEN %(as_of)s::date - %(lookback)s::int AND %(as_of)s
            ORDER BY sv.as_of_date DESC LIMIT 1
        ) v ON TRUE
        WHERE f.scheme_code = %(code)s
          AND c.as_of_date = (SELECT MAX(as_of_date) FROM benchmark_constituents x
                              WHERE x.benchmark_id = f.benchmark_id
                                AND x.as_of_date <= %(as_of)s);
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"code": scheme_code, "as_of": as_of,
                          "lookback": _VALUATION_LOOKBACK_DAYS})
        rows = cur.fetchall()
    return [
        Holding(isin=r["isin"], name=r["name"], asset_class="EQUITY",
                weight_pct=float(r["weight_pct"]), sector=r["sector"],
                market_cap=r["market_cap_class"], pe=_to_float(r["pe"]), pb=_to_float(r["pb"]))
        for r in rows
    ]


class PreviousSnapshot(NamedTuple):
    as_of: date
    weights: dict[str, float]  # non-cash weights, % of NAV
    weight_sum_pct: float  # all rows, cash included


def load_previous_weights(scheme_code: int, as_of: date) -> PreviousSnapshot | None:
    """Snapshot immediately before ``as_of`` (within ~2 months)."""
    sql = """
        SELECT as_of_date, stock_isin, weight_pct, asset_class
        FROM fund_holdings
        WHERE scheme_code = %(code)s
          AND as_of_date = (
              SELECT MAX(as_of_date) FROM fund_holdings
              WHERE scheme_code = %(code)s
                AND as_of_date < %(as_of)s
                AND as_of_date >= %(as_of)s::date - 70
          );
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"code": scheme_code, "as_of": as_of})
        rows = cur.fetchall()
    if not rows:
        return None
    return PreviousSnapshot(
        as_of=rows[0]["as_of_date"],
        weights={r["stock_isin"]: float(r["weight_pct"])
                 for r in rows if r["asset_class"] != "CASH"},
        weight_sum_pct=sum(float(r["weight_pct"]) for r in rows),
    )


def load_market_valuation(as_of: date) -> tuple[float | None, float | None]:
    """Market-cap weighted harmonic P/E and P/B of all valued securities near ``as_of``."""
    sql = """
        WITH latest AS (
            SELECT DISTINCT ON (isin) isin, market_cap_cr, pe, pb
            FROM security_valuations
            WHERE as_of_date BETWEEN %(as_of)s::date - %(lookback)s::int AND %(as_of)s
              AND market_cap_cr > 0
            ORDER BY isin, as_of_date DESC
        )
        SELECT
            SUM(market_cap_cr) FILTER (WHERE pe > 0)
                / NULLIF(SUM(market_cap_cr / pe) FILTER (WHERE pe > 0), 0) AS pe,
            SUM(market_cap_cr) FILTER (WHERE pb > 0)
                / NULLIF(SUM(market_cap_cr / pb) FILTER (WHERE pb > 0), 0) AS pb
        FROM latest;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"as_of": as_of, "lookback": _VALUATION_LOOKBACK_DAYS})
        row = cur.fetchone()
    return _to_float(row["pe"]), _to_float(row["pb"])


def upsert_portfolio_stats(scheme_code: int, as_of: date, s: PortfolioStats) -> None:
    sql = """
        INSERT INTO fund_portfolio_stats (
            scheme_code, as_of_date, n_holdings, n_equity_holdings, weight_sum_pct,
            equity_pct, debt_pct, cash_pct, other_pct, top10_pct,
            large_cap_pct, mid_cap_pct, small_cap_pct, sector_coverage_pct,
            ytm_pct, avg_maturity_yrs, portfolio_pe, portfolio_pb,
            style_size, style_value, turnover_est_pct, is_complete, breakdowns, calculated_at
        ) VALUES (
            %(scheme_code)s, %(as_of)s, %(n_holdings)s, %(n_equity_holdings)s,
            %(weight_sum_pct)s, %(equity_pct)s, %(debt_pct)s, %(cash_pct)s, %(other_pct)s,
            %(top10_pct)s, %(large_cap_pct)s, %(mid_cap_pct)s, %(small_cap_pct)s,
            %(sector_coverage_pct)s, %(ytm_pct)s, %(avg_maturity_yrs)s, %(portfolio_pe)s,
            %(portfolio_pb)s, %(style_size)s, %(style_value)s, %(turnover_est_pct)s,
            %(is_complete)s, %(breakdowns)s, NOW()
        )
        ON CONFLICT (scheme_code, as_of_date) DO UPDATE SET
            n_holdings = EXCLUDED.n_holdings,
            n_equity_holdings = EXCLUDED.n_equity_holdings,
            weight_sum_pct = EXCLUDED.weight_sum_pct,
            equity_pct = EXCLUDED.equity_pct,
            debt_pct = EXCLUDED.debt_pct,
            cash_pct = EXCLUDED.cash_pct,
            other_pct = EXCLUDED.other_pct,
            top10_pct = EXCLUDED.top10_pct,
            large_cap_pct = EXCLUDED.large_cap_pct,
            mid_cap_pct = EXCLUDED.mid_cap_pct,
            small_cap_pct = EXCLUDED.small_cap_pct,
            sector_coverage_pct = EXCLUDED.sector_coverage_pct,
            ytm_pct = EXCLUDED.ytm_pct,
            avg_maturity_yrs = EXCLUDED.avg_maturity_yrs,
            portfolio_pe = EXCLUDED.portfolio_pe,
            portfolio_pb = EXCLUDED.portfolio_pb,
            style_size = EXCLUDED.style_size,
            style_value = EXCLUDED.style_value,
            turnover_est_pct = EXCLUDED.turnover_est_pct,
            is_complete = EXCLUDED.is_complete,
            breakdowns = EXCLUDED.breakdowns,
            calculated_at = NOW();
    """
    payload = {**s.__dict__, "breakdowns": Jsonb(s.breakdowns),
               "scheme_code": scheme_code, "as_of": as_of}
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, payload)


# --------------------------------------------------------------------------- factors
def load_monthly_factors() -> pd.DataFrame:
    """Monthly factor returns (%) pivoted to columns, indexed by month end."""
    sql = """
        SELECT factor_code,
               (date_trunc('month', return_date) + INTERVAL '1 month - 1 day')::date AS month_end,
               return_pct
        FROM factor_returns
        WHERE frequency = 'M';
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["month_end"] = pd.to_datetime(df["month_end"])
    df["return_pct"] = df["return_pct"].astype(float)
    return df.pivot_table(index="month_end", columns="factor_code", values="return_pct")


def upsert_factor_exposure(
    scheme_code: int, as_of: date, window_months: int, exposure: FactorExposure
) -> None:
    sql = """
        INSERT INTO fund_factor_exposures (scheme_code, as_of_date, window_months,
            n_observations, alpha_annual_pct, r_squared, exposures, calculated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (scheme_code, as_of_date) DO UPDATE SET
            window_months = EXCLUDED.window_months,
            n_observations = EXCLUDED.n_observations,
            alpha_annual_pct = EXCLUDED.alpha_annual_pct,
            r_squared = EXCLUDED.r_squared,
            exposures = EXCLUDED.exposures,
            calculated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            sql,
            (scheme_code, as_of, window_months, exposure.n_observations,
             exposure.alpha_annual_pct, exposure.r_squared, Jsonb(exposure.exposures)),
        )


# --------------------------------------------------------------------------- attribution
def load_prices(isins: list[str], on: date) -> dict[str, float]:
    """Latest close price on/before ``on`` (within the lookback) per ISIN."""
    if not isins:
        return {}
    sql = """
        SELECT DISTINCT ON (isin) isin, close_price
        FROM security_valuations
        WHERE isin = ANY(%(isins)s)
          AND close_price > 0
          AND as_of_date BETWEEN %(on)s::date - %(lookback)s::int AND %(on)s
        ORDER BY isin, as_of_date DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"isins": isins, "on": on, "lookback": _VALUATION_LOOKBACK_DAYS})
        return {r["isin"]: float(r["close_price"]) for r in cur.fetchall()}


def load_benchmark_constituents(benchmark_id: int, on: date) -> list[dict[str, Any]]:
    """Constituents of the latest snapshot on/before ``on`` (sector from master if missing)."""
    sql = """
        SELECT c.isin, c.weight_pct, COALESCE(c.sector, m.sector) AS sector
        FROM benchmark_constituents c
        LEFT JOIN security_master m ON m.isin = c.isin
        WHERE c.benchmark_id = %(bid)s
          AND c.as_of_date = (
              SELECT MAX(as_of_date) FROM benchmark_constituents
              WHERE benchmark_id = %(bid)s AND as_of_date <= %(on)s
          );
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"bid": benchmark_id, "on": on})
        return list(cur.fetchall())


def list_attribution_candidates(since: date | None) -> list[dict[str, Any]]:
    """Holding snapshots of benchmarked funds whose benchmark has constituents."""
    sql = """
        SELECT DISTINCT h.scheme_code, h.as_of_date, f.benchmark_id
        FROM fund_holdings h
        JOIN funds f ON f.scheme_code = h.scheme_code
        WHERE f.benchmark_id IS NOT NULL
          AND (%(since)s::date IS NULL OR h.as_of_date >= %(since)s::date)
          AND EXISTS (
              SELECT 1 FROM benchmark_constituents c
              WHERE c.benchmark_id = f.benchmark_id AND c.as_of_date <= h.as_of_date
          )
        ORDER BY h.scheme_code, h.as_of_date;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"since": since})
        return list(cur.fetchall())


def upsert_attribution(
    scheme_code: int, start: date, end: date, benchmark_id: int, res: AttributionResult
) -> None:
    sql = """
        INSERT INTO fund_attribution (scheme_code, period_start, period_end, benchmark_id,
            fund_return_pct, benchmark_return_pct, allocation_pct, selection_pct,
            interaction_pct, coverage_pct, by_sector, by_security, calculated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (scheme_code, period_end) DO UPDATE SET
            period_start = EXCLUDED.period_start,
            benchmark_id = EXCLUDED.benchmark_id,
            fund_return_pct = EXCLUDED.fund_return_pct,
            benchmark_return_pct = EXCLUDED.benchmark_return_pct,
            allocation_pct = EXCLUDED.allocation_pct,
            selection_pct = EXCLUDED.selection_pct,
            interaction_pct = EXCLUDED.interaction_pct,
            coverage_pct = EXCLUDED.coverage_pct,
            by_sector = EXCLUDED.by_sector,
            by_security = EXCLUDED.by_security,
            calculated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            sql,
            (scheme_code, start, end, benchmark_id, res.fund_return_pct,
             res.benchmark_return_pct, res.allocation_pct, res.selection_pct,
             res.interaction_pct, res.coverage_pct, Jsonb(res.by_sector),
             Jsonb(res.by_security)),
        )
