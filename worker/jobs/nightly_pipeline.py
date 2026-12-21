from calculators import (
    compute_calendar_returns,
    compute_drawdown,
    compute_monthly_heatmap,
    compute_passive_metrics,
    compute_risk_metrics,
    compute_rolling_returns,
    compute_trailing_returns,
)
from core import close_pool, get_logger, get_settings
from core.cache import clear_api_cache
from ingest import fetch_amfi_daily_navs
from jobs.seed_benchmarks import BENCHMARK_PROXIES, apply_benchmark_mappings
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
from repositories.benchmark_repo import sync_benchmark_from_proxy_nav
from validators import validate_nav_batch

logger = get_logger("jobs.nightly_pipeline")


def run_nightly_pipeline() -> None:
    settings = get_settings()
    logger.info("=== Nightly Mutual Fund Pipeline Started ===")

    # 1. Fetch & upsert latest fund metadata + daily NAVs
    funds, incoming_navs = fetch_amfi_daily_navs()
    upsert_funds(funds)
    mapped_new = apply_benchmark_mappings(only_unmapped=True)
    if mapped_new:
        logger.info("Benchmark mapping: %d newly mapped schemes.", mapped_new)

    # 2. Circuit breaker validation (±15% threshold)
    latest_known = get_latest_navs_map()
    valid_navs, anomalies = validate_nav_batch(incoming_navs, latest_known)

    inserted_navs = upsert_nav_history(valid_navs)
    quarantined = insert_anomalies(anomalies)
    logger.info(
        "NAV Sync: %d valid upserted | %d anomalies quarantined.", inserted_navs, quarantined
    )

    for _, ticker, proxy_code, _ in BENCHMARK_PROXIES:
        sync_benchmark_from_proxy_nav(ticker, proxy_code)

    # 3. Pre-compute metrics & chart blobs for all active Growth funds
    active_funds = get_active_funds(option_type="GROWTH")
    benchmark_cache = {}
    processed = 0
    errors = 0

    for fund in active_funds:
        code = fund["scheme_code"]
        bench_id = fund["benchmark_id"]
        is_passive = fund["is_passive"]

        try:
            nav_series = get_nav_series(code)
            if nav_series.empty or len(nav_series) < 2:
                continue

            bench_series = None
            if bench_id is not None:
                if bench_id not in benchmark_cache:
                    benchmark_cache[bench_id] = get_benchmark_series(bench_id)
                bench_series = benchmark_cache[bench_id]

            as_of_date = nav_series.index[-1].date()

            trailing = compute_trailing_returns(nav_series)
            dd = compute_drawdown(nav_series)
            rolling_1y = compute_rolling_returns(nav_series, window_years=1)
            rolling_3y = compute_rolling_returns(nav_series, window_years=3)
            rolling_5y = compute_rolling_returns(nav_series, window_years=5)
            calendar_rets = compute_calendar_returns(nav_series)
            risk = compute_risk_metrics(
                nav_series, bench_series, risk_free_rate=settings.risk_free_rate
            )
            passive = (
                compute_passive_metrics(nav_series, bench_series)
                if is_passive
                else {"tracking_error_1y": None, "tracking_diff_1y": None}
            )
            heatmap = compute_monthly_heatmap(nav_series)

            metrics_payload = {
                **trailing,
                **risk,
                **passive,
                "max_drawdown": dd["max_drawdown"],
                "avg_rolling_3y": rolling_3y["avg_rolling"],
                "min_rolling_3y": rolling_3y["min_rolling"],
                "max_rolling_3y": rolling_3y["max_rolling"],
            }

            upsert_fund_metrics(code, as_of_date, metrics_payload)
            upsert_chart_series(code, "drawdown", dd["series"])
            upsert_chart_series(code, "rolling_1y", rolling_1y["series"])
            upsert_chart_series(code, "rolling_3y", rolling_3y["series"])
            upsert_chart_series(code, "rolling_5y", rolling_5y["series"])
            upsert_chart_series(code, "calendar_returns", calendar_rets)
            upsert_chart_series(code, "monthly_heatmap", heatmap)

            processed += 1
        except Exception as exc:
            logger.error("Calculation failed for scheme %d: %s", code, exc)
            errors += 1

    # 4. Clear API cache after all metrics and charts are updated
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