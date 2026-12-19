import time

from core import close_pool, get_logger
from ingest import fetch_scheme_holdings
from repositories import get_active_funds, upsert_holdings

logger = get_logger("jobs.monthly_holdings")


def run_monthly_holdings_sync(delay_sec: float = 0.25) -> None:
    logger.info("=== Monthly Holdings Sync Started ===")
    active_funds = get_active_funds(option_type="GROWTH")

    total_rows = 0
    errors = 0

    for fund in active_funds:
        code = fund["scheme_code"]
        try:
            holdings = fetch_scheme_holdings(code)
            if holdings:
                total_rows += upsert_holdings(holdings)
        except Exception as exc:
            logger.error("Holdings sync failed for scheme %d: %s", code, exc)
            errors += 1
        time.sleep(delay_sec)

    logger.info(
        "=== Monthly Holdings Sync Finished | Rows: %d | Errors: %d ===",
        total_rows,
        errors,
    )


if __name__ == "__main__":
    try:
        run_monthly_holdings_sync()
    finally:
        close_pool()
