import sys
import time

from core import close_pool, get_logger
from core.cache import clear_api_cache
from ingest.holdings_client import fetch_scheme_holdings
from repositories.fund_repo import get_active_growth_scheme_codes
from repositories.holdings_repo import update_fund_aum_and_ter, upsert_fund_holdings

logger = get_logger("jobs.monthly_holdings")


def run_monthly_holdings(scheme_codes: list[int] | None = None) -> None:
    codes = scheme_codes or get_active_growth_scheme_codes()
    logger.info("=== Monthly Holdings Sync Started for %d schemes ===", len(codes))

    synced = 0
    total_rows = 0

    for code in codes:
        result = fetch_scheme_holdings(code)
        if result:
            update_fund_aum_and_ter(code, result["aum_cr"], result["ber_pct"])
            inserted = upsert_fund_holdings(result["holdings"])
            if inserted > 0:
                synced += 1
                total_rows += inserted
        time.sleep(0.25)  # Stay comfortably under 1,000 req/hr limit

    # Clear API cache after holdings sync
    clear_api_cache()
    
    logger.info(
        "=== Monthly Holdings Sync Finished | Schemes synced: %d | Holding rows: %d ===",
        synced,
        total_rows,
    )


if __name__ == "__main__":
    cli_codes = [int(arg) for arg in sys.argv[1:]] if len(sys.argv) > 1 else None
    try:
        run_monthly_holdings(cli_codes)
    finally:
        close_pool()