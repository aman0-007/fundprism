import sys
import time
from datetime import date

from core import close_pool, get_logger
from core.cache import clear_api_cache
from core.job_tracking import track_job
from ingest.holdings_client import fetch_scheme_holdings
from repositories.fund_repo import get_active_growth_scheme_codes
from repositories.holdings_repo import update_fund_aum_and_ter, upsert_fund_holdings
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


def run_monthly_holdings(scheme_codes: list[int] | None = None) -> None:
    codes = scheme_codes or get_active_growth_scheme_codes()
    logger.info("=== Monthly Holdings Sync Started for %d schemes ===", len(codes))

    with track_job("monthly_holdings") as run:
        synced = 0
        total_rows = 0
        snapshots: list[tuple[int, date]] = []

        for code in codes:
            result = fetch_scheme_holdings(code)
            if result:
                update_fund_aum_and_ter(code, result["aum_cr"], result["ber_pct"])
                _record_monthly_facts(result)
                inserted = upsert_fund_holdings(result["holdings"])
                if inserted > 0:
                    synced += 1
                    total_rows += inserted
                    snapshots.append((code, result["as_of_date"]))
            time.sleep(0.25)  # Stay comfortably under 1,000 req/hr limit

        for key, value in refresh_derived_security_data().items():
            run.record(key, value)
        stats_written = refresh_portfolio_stats(snapshots)
        run.record("schemes_synced", synced)
        run.record("holding_rows", total_rows)
        run.record("portfolio_stats", stats_written)

    # Clear API cache after holdings sync
    clear_api_cache()

    logger.info(
        "=== Monthly Holdings Sync Finished | Schemes synced: %d | Holding rows: %d | "
        "Portfolio stats: %d ===",
        synced,
        total_rows,
        stats_written,
    )


if __name__ == "__main__":
    cli_codes = [int(arg) for arg in sys.argv[1:]] if len(sys.argv) > 1 else None
    try:
        run_monthly_holdings(cli_codes)
    finally:
        close_pool()
