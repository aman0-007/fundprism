import sys
import time
from datetime import date

from core import close_pool, get_logger
from core.cache import clear_api_cache
from core.config import get_settings
from core.job_tracking import track_job
from domain.holdings import is_complete
from ingest.holdings_client import HoldingsFetchError, fetch_scheme_holdings
from repositories.fund_repo import get_active_growth_scheme_codes
from repositories.holdings_repo import replace_fund_holdings, update_fund_aum
from repositories.reference_repo import upsert_fund_facts
from services.derived_reference import refresh_derived_security_data
from services.portfolio_analytics import refresh_portfolio_stats

logger = get_logger("jobs.monthly_holdings")

HOLDINGS_FACTS_SOURCE = "HOLDINGS_API"


def _record_monthly_facts(result: dict) -> None:
    """Keeps TER (and AUM when its unit is configured) as a monthly history."""
    if result["ber_pct"] is None and result["aum_cr"] is None:
        return
    upsert_fund_facts(
        [
            {
                "scheme_code": result["scheme_code"],
                "as_of_date": result["as_of_date"],
                "ter_pct": result["ber_pct"],
                "aum_cr": result["aum_cr"],
            }
        ],
        HOLDINGS_FACTS_SOURCE,
    )


def _log_coverage(incomplete: list[tuple[int, float]], empty: list[int]) -> None:
    if incomplete:
        logger.warning(
            "%d schemes have incomplete holdings (weights outside 95-105%%): %s",
            len(incomplete), ", ".join(f"{code} ({total:.2f}%)" for code, total in incomplete),
        )
    if empty:
        logger.warning("%d schemes have no holdings: %s", len(empty), " ".join(map(str, empty)))


def run_monthly_holdings(scheme_codes: list[int] | None = None) -> None:
    codes = scheme_codes or get_active_growth_scheme_codes()
    logger.info("=== Monthly Holdings Sync Started for %d schemes ===", len(codes))

    delay = get_settings().holdings_request_delay_s
    failed: list[int] = []
    incomplete: list[tuple[int, float]] = []
    empty: list[int] = []

    with track_job("monthly_holdings") as run:
        synced = 0
        total_rows = 0
        snapshots: list[tuple[int, date]] = []

        for code in codes:
            try:
                result = fetch_scheme_holdings(code)
            except HoldingsFetchError as exc:
                logger.warning("Holdings fetch failed for %s", exc)
                failed.append(code)
                time.sleep(delay)
                continue
            if not (result and result["holdings"]):
                empty.append(code)
            if result:
                try:
                    update_fund_aum(code, result["aum_cr"])
                    _record_monthly_facts(result)
                    inserted = replace_fund_holdings(
                        code, result["as_of_date"], result["holdings"]
                    )
                except Exception as exc:  # one fund's bad data must not stop the others
                    logger.error("Saving holdings failed for scheme %d: %s", code, exc)
                    failed.append(code)
                    time.sleep(delay)
                    continue
                total = result.get("weight_total")
                if result["holdings"] and not is_complete(total):
                    incomplete.append((code, total or 0.0))
                if inserted > 0:
                    synced += 1
                    total_rows += inserted
                    snapshots.append((code, result["as_of_date"]))
            time.sleep(delay)  # the provider rate-limits bursts (HOLDINGS_REQUEST_DELAY_S)

        for key, value in refresh_derived_security_data().items():
            run.record(key, value)
        stats_written = refresh_portfolio_stats(snapshots)
        run.record("schemes_synced", synced)
        run.record("holding_rows", total_rows)
        run.record("portfolio_stats", stats_written)
        run.record("fetch_failed", len(failed))
        run.record("incomplete", len(incomplete))
        run.record("no_holdings", len(empty))

    # Clear API cache after holdings sync
    clear_api_cache()

    logger.info(
        "=== Monthly Holdings Sync Finished | Schemes synced: %d | Holding rows: %d | "
        "Portfolio stats: %d ===",
        synced,
        total_rows,
        stats_written,
    )
    _log_coverage(incomplete, empty)
    if failed:
        logger.warning(
            "%d schemes failed to fetch or save; re-run them with:\n"
            "  python -m jobs.monthly_holdings %s",
            len(failed), " ".join(map(str, failed)),
        )


if __name__ == "__main__":
    cli_codes = [int(arg) for arg in sys.argv[1:]] if len(sys.argv) > 1 else None
    try:
        run_monthly_holdings(cli_codes)
    finally:
        close_pool()
