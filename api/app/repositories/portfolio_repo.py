from datetime import date
from typing import Any

from app.repositories.common import fetch_all, fetch_one


def resolve_portfolio_scheme(scheme_code: int) -> int | None:
    """
    All plans/options of a fund share one portfolio. Returns the scheme itself when it has
    disclosed holdings, otherwise the sibling (same parent fund) that has them, preferring
    Direct Growth.
    """
    row = fetch_one(
        """
        SELECT f2.scheme_code
        FROM funds f1
        JOIN funds f2 ON f2.parent_fund_id = f1.parent_fund_id
        WHERE f1.scheme_code = %s
          AND EXISTS (SELECT 1 FROM fund_holdings h WHERE h.scheme_code = f2.scheme_code)
        ORDER BY (f2.scheme_code = f1.scheme_code) DESC,
                 (f2.plan_type = 'DIRECT') DESC, (f2.option_type = 'GROWTH') DESC,
                 f2.scheme_code
        LIMIT 1;
        """,
        (scheme_code,),
    )
    return int(row["scheme_code"]) if row else None


def get_portfolio_stats(scheme_code: int, as_of: date | None = None) -> dict[str, Any] | None:
    return fetch_one(
        """
        SELECT * FROM fund_portfolio_stats
        WHERE scheme_code = %(code)s
          AND (%(as_of)s::date IS NULL OR as_of_date <= %(as_of)s::date)
        ORDER BY as_of_date DESC LIMIT 1;
        """,
        {"code": scheme_code, "as_of": as_of},
    )


def get_portfolio_stats_history(scheme_code: int) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT as_of_date, n_equity_holdings, weight_sum_pct, equity_pct, debt_pct, cash_pct,
               other_pct, top10_pct, large_cap_pct, mid_cap_pct, small_cap_pct, ytm_pct,
               avg_maturity_yrs, portfolio_pe, portfolio_pb, style_size, style_value,
               turnover_est_pct, is_complete, breakdowns
        FROM fund_portfolio_stats WHERE scheme_code = %s ORDER BY as_of_date;
        """,
        (scheme_code,),
    )


def get_facts_near(scheme_codes: list[int], as_of: date) -> dict[str, Any] | None:
    """Most recent factsheet row on/before ``as_of`` (within 62 days) for the first scheme
    in ``scheme_codes`` that has one."""
    return fetch_one(
        """
        SELECT * FROM fund_facts_monthly
        WHERE scheme_code = ANY(%(codes)s)
          AND as_of_date BETWEEN %(as_of)s::date - 62 AND %(as_of)s::date
        ORDER BY array_position(%(codes)s, scheme_code), as_of_date DESC
        LIMIT 1;
        """,
        {"codes": scheme_codes, "as_of": as_of},
    )


def get_facts_history(scheme_code: int) -> list[dict[str, Any]]:
    return fetch_all(
        "SELECT * FROM fund_facts_monthly WHERE scheme_code = %s ORDER BY as_of_date;",
        (scheme_code,),
    )


def get_benchmark_sector_weights(benchmark_id: int, as_of: date) -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT c.as_of_date, COALESCE(c.sector, m.sector, 'UNCLASSIFIED') AS sector,
               SUM(c.weight_pct) AS weight_pct
        FROM benchmark_constituents c
        LEFT JOIN security_master m ON m.isin = c.isin
        WHERE c.benchmark_id = %(bid)s
          AND c.as_of_date = (
              SELECT MAX(as_of_date) FROM benchmark_constituents
              WHERE benchmark_id = %(bid)s AND as_of_date <= %(as_of)s
          )
        GROUP BY c.as_of_date, 2;
        """,
        {"bid": benchmark_id, "as_of": as_of},
    )
    return {
        "as_of_date": rows[0]["as_of_date"] if rows else None,
        "weights": {r["sector"]: float(r["weight_pct"]) for r in rows},
    }


def get_benchmark_valuation(benchmark_id: int, as_of: date) -> dict[str, Any] | None:
    """Constituent-weighted harmonic P/E and P/B of a benchmark near ``as_of``."""
    return fetch_one(
        """
        WITH snap AS (
            SELECT c.isin, c.weight_pct FROM benchmark_constituents c
            WHERE c.benchmark_id = %(bid)s
              AND c.as_of_date = (
                  SELECT MAX(as_of_date) FROM benchmark_constituents
                  WHERE benchmark_id = %(bid)s AND as_of_date <= %(as_of)s
              )
        ),
        val AS (
            SELECT s.weight_pct, v.pe, v.pb
            FROM snap s
            LEFT JOIN LATERAL (
                SELECT pe, pb FROM security_valuations sv
                WHERE sv.isin = s.isin
                  AND sv.as_of_date BETWEEN %(as_of)s::date - 10 AND %(as_of)s::date
                ORDER BY sv.as_of_date DESC LIMIT 1
            ) v ON TRUE
        )
        SELECT
            SUM(weight_pct) FILTER (WHERE pe > 0)
                / NULLIF(SUM(weight_pct / pe) FILTER (WHERE pe > 0), 0) AS pe,
            SUM(weight_pct) FILTER (WHERE pb > 0)
                / NULLIF(SUM(weight_pct / pb) FILTER (WHERE pb > 0), 0) AS pb,
            SUM(weight_pct) FILTER (WHERE pe > 0) AS pe_coverage_pct
        FROM val;
        """,
        {"bid": benchmark_id, "as_of": as_of},
    )


def get_attribution(scheme_code: int, limit: int) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT period_start, period_end, benchmark_id, fund_return_pct, benchmark_return_pct,
               allocation_pct, selection_pct, interaction_pct, coverage_pct, by_sector,
               by_security
        FROM fund_attribution WHERE scheme_code = %s
        ORDER BY period_end DESC LIMIT %s;
        """,
        (scheme_code, limit),
    )


def get_factor_sources() -> dict[str, str]:
    """Source of each factor series (latest row), e.g. an import label or DERIVED_INDEX_PROXY."""
    rows = fetch_all(
        """
        SELECT DISTINCT ON (factor_code) factor_code, source
        FROM factor_returns ORDER BY factor_code, return_date DESC;
        """
    )
    return {r["factor_code"]: r["source"] for r in rows}


def get_factor_exposures(scheme_code: int, limit: int) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT as_of_date, window_months, n_observations, alpha_annual_pct, r_squared, exposures
        FROM fund_factor_exposures WHERE scheme_code = %s
        ORDER BY as_of_date DESC LIMIT %s;
        """,
        (scheme_code, limit),
    )


def get_category_median_valuation(scheme_code: int) -> dict[str, Any] | None:
    """Median portfolio P/E and P/B (latest snapshot per fund) of the scheme's category."""
    return fetch_one(
        """
        WITH latest AS (
            SELECT DISTINCT ON (s.scheme_code) s.portfolio_pe, s.portfolio_pb
            FROM funds f
            JOIN funds g ON g.sebi_category = f.sebi_category
            JOIN fund_portfolio_stats s ON s.scheme_code = g.scheme_code
            WHERE f.scheme_code = %s
            ORDER BY s.scheme_code, s.as_of_date DESC
        )
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY portfolio_pe) AS pe,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY portfolio_pb) AS pb
        FROM latest;
        """,
        (scheme_code,),
    )


def get_equity_weights(scheme_code: int, as_of: date) -> dict[str, float]:
    """{isin: weight_pct} of the equity securities of one snapshot."""
    rows = fetch_all(
        """
        SELECT stock_isin, weight_pct FROM fund_holdings
        WHERE scheme_code = %s AND as_of_date = %s AND asset_class = 'EQUITY'
          AND stock_isin NOT LIKE 'NONISIN_%%';
        """,
        (scheme_code, as_of),
    )
    return {r["stock_isin"]: float(r["weight_pct"]) for r in rows}


def get_benchmark_constituent_details(benchmark_id: int, as_of: date) -> list[dict[str, Any]]:
    """Latest constituent snapshot on/before ``as_of`` with security-master attributes."""
    return fetch_all(
        """
        SELECT c.isin, c.weight_pct, m.market_cap_class, m.credit_rating, m.maturity_date
        FROM benchmark_constituents c
        LEFT JOIN security_master m ON m.isin = c.isin
        WHERE c.benchmark_id = %(bid)s
          AND c.as_of_date = (
              SELECT MAX(as_of_date) FROM benchmark_constituents
              WHERE benchmark_id = %(bid)s AND as_of_date <= %(as_of)s
          );
        """,
        {"bid": benchmark_id, "as_of": as_of},
    )
