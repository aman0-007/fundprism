"""
Monthly analytics: peer ranks & category statistics, portfolio statistics, factor exposures
and Brinson attribution.

Usage:
    python -m jobs.monthly_analytics                  # all steps, incremental
    python -m jobs.monthly_analytics --full           # rebuild full history
    python -m jobs.monthly_analytics --steps peers,portfolio
"""

import argparse
import sys
from datetime import date

import pandas as pd

from calculators import (
    Position,
    SecurityReturn,
    brinson_fachler,
    compute_factor_exposure,
    compute_peer_ranks,
    security_contributions,
)
from core import close_pool, get_logger, get_settings
from core.cache import clear_api_cache
from core.job_tracking import track_job
from repositories.analytics_repo import (
    delete_unfinished_month_rows,
    list_attribution_candidates,
    list_holding_snapshots,
    load_benchmark_constituents,
    load_enriched_holdings,
    load_month_end_navs,
    load_monthly_factors,
    load_peer_universe,
    load_prices,
    replace_peer_ranks,
    upsert_attribution,
    upsert_factor_exposure,
)
from repositories.metrics_repo import get_risk_free_series
from services.derived_reference import derive_factor_returns, refresh_derived_security_data
from services.portfolio_analytics import refresh_portfolio_stats

logger = get_logger("jobs.monthly_analytics")

ALL_STEPS = ("peers", "portfolio", "factors", "attribution")
# Incremental runs recompute this many trailing months.
INCREMENTAL_MONTHS = 15


def _since(full: bool) -> date | None:
    if full:
        return None
    return (pd.Timestamp.today().normalize() - pd.DateOffset(months=INCREMENTAL_MONTHS)).date()


def run_peer_ranks(month_end_nav: pd.DataFrame, since: date | None) -> int:
    universe = load_peer_universe()
    if universe.empty or month_end_nav.empty:
        return 0
    nav = month_end_nav[[c for c in month_end_nav.columns if c in universe.index]]
    ranks, stats = compute_peer_ranks(
        nav, universe, min_peers=get_settings().min_peer_group_size,
        since=pd.Timestamp(since) if since else None,
    )
    replace_peer_ranks(ranks, stats, since)
    logger.info("Peer ranks: %d rows, %d category stats.", len(ranks), len(stats))
    return len(ranks)


def run_portfolio_stats(since: date | None) -> int:
    refresh_derived_security_data()  # cap classes / constituents feed the statistics
    snapshots = list_holding_snapshots(since, only_missing=False)
    snapshots += list_holding_snapshots(None, only_missing=True)  # never-computed history
    written = refresh_portfolio_stats(sorted(set(snapshots)))
    logger.info("Portfolio stats: %d snapshots.", written)
    return written


def _monthly_rf_pct() -> pd.Series | float:
    observations = get_risk_free_series()
    fallback = get_settings().risk_free_rate_pct / 12.0
    if not observations:
        return fallback
    series = pd.Series(
        [v / 12.0 for _, v in observations], index=pd.to_datetime([d for d, _ in observations])
    )
    return series.resample("ME").mean().ffill()


def run_factor_exposures(month_end_nav: pd.DataFrame) -> int:
    derive_factor_returns()  # index-proxy factors for any factor not imported
    factors = load_monthly_factors()
    if factors.empty or month_end_nav.empty:
        logger.info("Factor exposures skipped: no factor_returns loaded.")
        return 0
    window = get_settings().factor_window_months
    rf = _monthly_rf_pct()
    universe = load_peer_universe()
    monthly_rets = month_end_nav.pct_change(fill_method=None) * 100.0
    written = 0
    for code in monthly_rets.columns:
        if code not in universe.index:
            continue
        fund = monthly_rets[code].dropna()
        exposure = compute_factor_exposure(fund, factors, rf, window_months=window)
        if exposure is None:
            continue
        as_of = min(fund.index[-1], factors.index[-1]).date()
        upsert_factor_exposure(int(code), as_of, window, exposure)
        written += 1
    logger.info("Factor exposures: %d schemes.", written)
    return written


def _period_end(as_of: date) -> date:
    return (pd.Timestamp(as_of) + pd.offsets.MonthEnd(1)).date()


def _security_returns(start_prices: dict[str, float],
                      end_prices: dict[str, float]) -> dict[str, float]:
    """Price return (%) for every ISIN priced at both ends of the period."""
    return {
        isin: (end_prices[isin] / p0 - 1.0) * 100.0
        for isin, p0 in start_prices.items()
        if isin in end_prices
    }


def run_attribution(since: date | None) -> int:
    written = 0
    for cand in list_attribution_candidates(since):
        code, start, bench_id = int(cand["scheme_code"]), cand["as_of_date"], cand["benchmark_id"]
        end = _period_end(start)
        if end > date.today():
            continue
        holdings = [h for h in load_enriched_holdings(code, start) if h.asset_class == "EQUITY"]
        constituents = load_benchmark_constituents(bench_id, start)
        isins = list({h.isin for h in holdings} | {c["isin"] for c in constituents})
        returns = _security_returns(load_prices(isins, start), load_prices(isins, end))
        fund_pos = [
            Position(h.sector, h.weight_pct, returns[h.isin])
            for h in holdings
            if h.sector and h.isin in returns
        ]
        bench_pos = [
            Position(c["sector"], float(c["weight_pct"]), returns[c["isin"]])
            for c in constituents
            if c["sector"] and c["isin"] in returns
        ]
        total_weight = sum(h.weight_pct for h in holdings)
        result = brinson_fachler(fund_pos, bench_pos, total_weight)
        if result is not None:
            result.by_security = security_contributions([
                SecurityReturn(h.isin, h.name, h.sector, h.weight_pct, returns[h.isin])
                for h in holdings if h.isin in returns
            ])
            upsert_attribution(code, start, end, bench_id, result)
            written += 1
    logger.info("Attribution: %d periods.", written)
    return written


def run_monthly_analytics(steps: tuple[str, ...] = ALL_STEPS, full: bool = False) -> None:
    since = _since(full)
    logger.info("=== Monthly Analytics Started (steps=%s, since=%s) ===", ",".join(steps), since)
    with track_job("monthly_analytics") as run:
        run.record("unfinished_month_rows_removed", delete_unfinished_month_rows(date.today()))
        month_end_nav = (
            load_month_end_navs() if {"peers", "factors"} & set(steps) else pd.DataFrame()
        )
        if "peers" in steps:
            run.record("peer_rank_rows", run_peer_ranks(month_end_nav, since))
        if "portfolio" in steps:
            run.record("portfolio_snapshots", run_portfolio_stats(since))
        if "factors" in steps:
            run.record("factor_exposures", run_factor_exposures(month_end_nav))
        if "attribution" in steps:
            run.record("attribution_periods", run_attribution(since))
    clear_api_cache()
    logger.info("=== Monthly Analytics Finished ===")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true", help="Recompute the full history")
    parser.add_argument("--steps", default=",".join(ALL_STEPS),
                        help=f"Comma-separated subset of {', '.join(ALL_STEPS)}")
    args = parser.parse_args(argv)
    steps = tuple(s.strip() for s in args.steps.split(",") if s.strip())
    unknown = set(steps) - set(ALL_STEPS)
    if unknown:
        parser.error(f"unknown steps: {', '.join(sorted(unknown))}")
    run_monthly_analytics(steps, args.full)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    finally:
        close_pool()
