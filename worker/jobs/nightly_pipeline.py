"""
Nightly pipeline:

1. AMFI daily file -> fund master (normalized SEBI category, Bonus options, staleness)
2. Reference-data drop folder / feeds (official TRI, facts, profiles, ...)
   + AMFI disclosures (quarterly scheme AUM, monthly TER; incremental, fail-open)
   + index-fund proxies for indices without a benchmark series
3. Scheme -> benchmark mapping
4. NAV validation (circuit breaker + confirmation of genuine quarantined moves) and upsert
5. Gap repair from MFapi for backfilled schemes missing recent NAVs
6. Proxy benchmark refresh + benchmark chart series (returns, drawdown); derived risk-free
   rate (liquid fund); benchmark rolling volatility and Sharpe
7. Per-fund metrics, chart series, rolling risk series, monthly metric snapshots
8. Category period ranks (1M ... 10Y returns, ranks and quartiles)
9. API cache invalidation
"""

from datetime import date

import pandas as pd

from calculators import (
    RiskFreeCurve,
    compute_calendar_returns,
    compute_capture_ratios_max,
    compute_drawdown,
    compute_monthly_heatmap,
    compute_passive_metrics,
    compute_risk_metrics,
    compute_rolling_returns,
    compute_rolling_risk,
    compute_rolling_volatility,
    compute_trailing_returns,
    max_drawdown_over,
)
from core import close_pool, get_logger, get_settings
from core.cache import clear_api_cache
from core.job_tracking import JobRun, track_job
from domain.taxonomy import STATUTORY_LOCK_IN_YEARS
from ingest import fetch_amfi_daily_navs, fetch_scheme_history
from repositories import (
    get_active_funds,
    get_benchmark_series,
    get_latest_navs_map,
    get_nav_series,
    insert_anomalies,
    upsert_chart_series,
    upsert_fund_metrics,
    upsert_funds,
    upsert_nav_history,
)
from repositories.benchmark_repo import (
    list_benchmark_ids,
    list_proxy_benchmarks,
    sync_benchmark_from_proxy_nav,
    upsert_benchmark_chart_series,
)
from repositories.fund_repo import deactivate_stale_schemes, sync_derived_profiles
from repositories.metrics_repo import get_risk_free_series
from repositories.nav_repo import (
    find_schemes_with_recent_gaps,
    get_pending_anomalies,
    resolve_anomalies,
)
from services.amfi_disclosures import sync_amfi_disclosures
from services.benchmark_mapping import apply_benchmark_mappings
from services.category_tables import refresh_period_ranks
from services.derived_reference import derive_risk_free_rates, ensure_index_proxies
from services.reference_import import sync_reference_data
from validators import confirm_pending_anomalies, validate_nav_batch

logger = get_logger("jobs.nightly_pipeline")


def sync_fund_master(run: JobRun) -> list:
    """Step 1: AMFI fund master + daily NAV records (returned for validation)."""
    settings = get_settings()
    funds, incoming_navs = fetch_amfi_daily_navs()
    upsert_funds(funds)
    run.record("funds_upserted", len(funds))
    run.record("profiles_derived", sync_derived_profiles(STATUTORY_LOCK_IN_YEARS))
    deactivated = deactivate_stale_schemes(date.today(), settings.stale_scheme_days)
    run.record("schemes_deactivated", deactivated)
    return incoming_navs


def sync_amfi_facts(run: JobRun) -> None:
    """Step 2: AMFI quarterly AUM + monthly TER. An AMFI outage never fails the pipeline."""
    if not get_settings().amfi_sync_in_nightly:
        return
    try:
        for key, value in sync_amfi_disclosures().items():
            run.record(key, value)
    except Exception as exc:
        logger.warning("AMFI disclosures sync skipped: %s", exc)
        run.record("amfi_disclosures_error", str(exc)[:200])


def ingest_navs(incoming_navs: list, run: JobRun) -> None:
    """Step 4: circuit breaker, confirmation of genuine jumps, upsert."""
    pending = get_pending_anomalies()
    remaining, confirmed, confirmed_ids = confirm_pending_anomalies(incoming_navs, pending)
    if confirmed_ids:
        resolve_anomalies(confirmed_ids, "APPROVED", "CONFIRMED_BY_NEXT_NAV")

    latest_known = get_latest_navs_map()
    valid_navs, anomalies = validate_nav_batch(remaining, latest_known)

    inserted_navs = upsert_nav_history(valid_navs + confirmed)
    quarantined = insert_anomalies(anomalies)
    run.record("navs_upserted", inserted_navs)
    run.record("anomalies_quarantined", quarantined)
    run.record("anomalies_confirmed", len(confirmed_ids))
    logger.info(
        "NAV Sync: %d upserted | %d quarantined | %d quarantined jumps confirmed.",
        inserted_navs, quarantined, len(confirmed_ids),
    )


def repair_nav_gaps(run: JobRun) -> None:
    """Step 5: re-pull history for backfilled schemes with missing recent NAVs."""
    limit = get_settings().gap_repair_max_schemes
    if limit <= 0:
        return
    repaired = 0
    for code in find_schemes_with_recent_gaps(limit=limit):
        try:
            upsert_nav_history(fetch_scheme_history(code))
            repaired += 1
        except Exception as exc:
            logger.warning("Gap repair failed for scheme %d: %s", code, exc)
    run.record("gap_repaired_schemes", repaired)


def refresh_benchmarks(run: JobRun) -> dict[int, pd.Series]:
    """Step 6: proxy refresh + benchmark chart series. Returns loaded benchmark series."""
    for proxy in list_proxy_benchmarks():
        sync_benchmark_from_proxy_nav(proxy["code"], int(proxy["proxy_scheme_code"]))

    series_by_id: dict[int, pd.Series] = {}
    for bench_id in list_benchmark_ids():
        series = get_benchmark_series(bench_id)
        series_by_id[bench_id] = series
        if series.empty or len(series) < 2:
            continue
        upsert_benchmark_chart_series(bench_id, "monthly_returns", compute_monthly_heatmap(series))
        upsert_benchmark_chart_series(
            bench_id, "calendar_returns", compute_calendar_returns(series)
        )
        for years in (1, 3, 5):
            rolling = compute_rolling_returns(series, window_years=years)
            upsert_benchmark_chart_series(bench_id, f"rolling_{years}y", rolling["series"])
        upsert_benchmark_chart_series(bench_id, "drawdown", compute_drawdown(series)["series"])
    run.record("benchmarks_refreshed", len(series_by_id))
    return series_by_id


def refresh_benchmark_risk(series_by_id: dict[int, pd.Series], rf_curve: RiskFreeCurve) -> int:
    """Rolling volatility (1Y, 3Y) and rolling 3Y Sharpe of every benchmark."""
    done = 0
    for bench_id, series in series_by_id.items():
        if series.empty or len(series) < 2:
            continue
        sharpe = compute_rolling_risk(series, None, risk_free_rate=rf_curve)
        upsert_benchmark_chart_series(bench_id, "rolling_sharpe_3y", sharpe["rolling_sharpe_3y"])
        upsert_benchmark_chart_series(
            bench_id, "rolling_volatility_3y", sharpe["rolling_volatility_3y"]
        )
        upsert_benchmark_chart_series(
            bench_id, "rolling_volatility_1y", compute_rolling_volatility(series, 1)
        )
        done += 1
    return done


def compute_fund_analytics(
    fund: dict, bench_series: pd.Series | None, rf_curve: RiskFreeCurve
) -> bool:
    """Step 7 for one fund. Returns False when the fund has too little data."""
    code = fund["scheme_code"]
    nav_series = get_nav_series(code)
    if nav_series.empty or len(nav_series) < 2:
        return False

    as_of_date = nav_series.index[-1].date()
    trailing = compute_trailing_returns(nav_series)
    dd = compute_drawdown(nav_series)
    rolling_1y = compute_rolling_returns(nav_series, window_years=1)
    rolling_3y = compute_rolling_returns(nav_series, window_years=3)
    rolling_5y = compute_rolling_returns(nav_series, window_years=5)
    calendar_rets = compute_calendar_returns(nav_series)
    risk = compute_risk_metrics(nav_series, bench_series, risk_free_rate=rf_curve)
    passive = (
        compute_passive_metrics(nav_series, bench_series)
        if fund["is_passive"]
        else {"tracking_error_1y": None, "tracking_diff_1y": None}
    )
    heatmap = compute_monthly_heatmap(nav_series)
    rolling_risk = compute_rolling_risk(nav_series, bench_series, risk_free_rate=rf_curve)
    window_index = nav_series.loc[nav_series.index[-1] - pd.DateOffset(years=3):].index

    metrics_payload = {
        **trailing,
        **risk,
        **passive,
        **compute_capture_ratios_max(nav_series, bench_series),
        "max_drawdown": dd["max_drawdown"],
        "max_drawdown_3y": max_drawdown_over(nav_series, years=3),
        "avg_rolling_3y": rolling_3y["avg_rolling"],
        "min_rolling_3y": rolling_3y["min_rolling"],
        "max_rolling_3y": rolling_3y["max_rolling"],
        "history_start_date": nav_series.index[0].date(),
        "benchmark_id": fund["benchmark_id"] if bench_series is not None else None,
        "risk_free_rate_pct": round(rf_curve.average(window_index) * 100.0, 4),
    }

    upsert_fund_metrics(code, as_of_date, metrics_payload)
    upsert_chart_series(code, "drawdown", dd["series"])
    upsert_chart_series(code, "rolling_1y", rolling_1y["series"])
    upsert_chart_series(code, "rolling_3y", rolling_3y["series"])
    upsert_chart_series(code, "rolling_5y", rolling_5y["series"])
    upsert_chart_series(code, "calendar_returns", calendar_rets)
    upsert_chart_series(code, "monthly_heatmap", heatmap)
    for series_type, points in rolling_risk.items():
        upsert_chart_series(code, series_type, points)
    return True


def run_nightly_pipeline() -> None:
    settings = get_settings()
    logger.info("=== Nightly Mutual Fund Pipeline Started ===")

    with track_job("nightly_pipeline") as run:
        incoming_navs = sync_fund_master(run)
        run.record("reference_imported", sync_reference_data())
        sync_amfi_facts(run)
        run.record("index_proxies_created", ensure_index_proxies())
        run.record("benchmark_mappings_changed", apply_benchmark_mappings())
        ingest_navs(incoming_navs, run)
        repair_nav_gaps(run)
        benchmark_series = refresh_benchmarks(run)
        run.record("risk_free_rates_derived", derive_risk_free_rates())

        rf_curve = RiskFreeCurve(get_risk_free_series(), settings.risk_free_rate)
        run.record("benchmark_risk_series", refresh_benchmark_risk(benchmark_series, rf_curve))
        processed = 0
        errors = 0
        for fund in get_active_funds(option_type="GROWTH"):
            bench_id = fund["benchmark_id"]
            bench_series = benchmark_series.get(bench_id) if bench_id is not None else None
            if bench_series is not None and bench_series.empty:
                bench_series = None
            try:
                processed += int(compute_fund_analytics(fund, bench_series, rf_curve))
            except Exception as exc:
                logger.error("Calculation failed for scheme %d: %s", fund["scheme_code"], exc)
                errors += 1
        run.record("funds_processed", processed)
        run.record("fund_errors", errors)
        run.record("period_rank_rows", refresh_period_ranks())

    # Clear API cache after all metrics and charts are updated
    clear_api_cache()

    logger.info(
        "=== Nightly Pipeline Finished | Processed: %d | Errors: %d ===",
        processed,
        errors,
    )


if __name__ == "__main__":
    try:
        run_nightly_pipeline()
    finally:
        close_pool()
