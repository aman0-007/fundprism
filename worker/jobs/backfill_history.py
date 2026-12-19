import sys
import time

from core import close_pool, get_logger
from ingest import fetch_amfi_daily_navs, fetch_scheme_history
from repositories import get_active_funds, upsert_funds, upsert_nav_history

logger = get_logger("jobs.backfill_history")


def run_backfill(scheme_codes: list[int] | None = None, delay_sec: float = 0.25) -> None:
    """
    Seeds master fund metadata from AMFI, then backfills full 10+ yr NAV history
    from MFapi.in for the specified scheme_codes (or all active Growth funds).
    """
    logger.info("Starting historical backfill job...")

    # 1. Ensure master funds table is populated
    funds, _ = fetch_amfi_daily_navs()
    upsert_funds(funds)

    if scheme_codes is None:
        active = get_active_funds(option_type="GROWTH")
        scheme_codes = [f["scheme_code"] for f in active]

    logger.info("Backfilling history for %d schemes...", len(scheme_codes))
    total_rows = 0
    failed: list[int] = []

    for idx, code in enumerate(scheme_codes, start=1):
        try:
            records = fetch_scheme_history(code)
            inserted = upsert_nav_history(records)
            total_rows += inserted
            if idx % 25 == 0 or idx == len(scheme_codes):
                logger.info("Progress: %d/%d schemes (%d rows)", idx, len(scheme_codes), total_rows)
        except Exception as exc:
            logger.error("Failed backfill for scheme %d: %s", code, exc)
            failed.append(code)
        time.sleep(delay_sec)

    logger.info("Backfill complete. Total rows: %d | Failed schemes: %d", total_rows, len(failed))


if __name__ == "__main__":
    try:
        # Optional CLI args: python -m jobs.backfill_history 122639 119551
        cli_codes = [int(arg) for arg in sys.argv[1:]] if len(sys.argv) > 1 else None
        run_backfill(scheme_codes=cli_codes)
    finally:
        close_pool()
