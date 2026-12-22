"""
Seeds master fund metadata from AMFI, then backfills full NAV history from MFapi.in.

Usage:
    python -m jobs.backfill_history                 # every scheme not yet backfilled
    python -m jobs.backfill_history --direct-only   # skip Regular plans
    python -m jobs.backfill_history 122639 119551   # specific schemes (always re-fetched)

Progress is tracked per scheme in ``funds.history_backfilled_at`` so the job is resumable and
rows accumulated by the nightly pipeline never make a scheme look already backfilled.
"""

import argparse
import time

from core import close_pool, get_logger, get_settings
from core.cache import clear_api_cache
from core.job_tracking import track_job
from ingest import fetch_amfi_daily_navs, fetch_scheme_history
from repositories import upsert_funds, upsert_nav_history
from repositories.fund_repo import get_schemes_pending_backfill, mark_history_backfilled

logger = get_logger("jobs.backfill_history")


def run_backfill(
    scheme_codes: list[int] | None = None,
    delay_sec: float = 0.25,
    include_regular: bool | None = None,
) -> None:
    logger.info("Starting historical backfill job...")

    # 1. Ensure master funds table is populated
    funds, _ = fetch_amfi_daily_navs()
    upsert_funds(funds)

    if scheme_codes is None:
        if include_regular is None:
            include_regular = get_settings().backfill_include_regular
        scheme_codes = get_schemes_pending_backfill(include_regular=include_regular)

    logger.info("Backfilling history for %d schemes...", len(scheme_codes))
    total_rows = 0
    failed: list[int] = []

    with track_job("backfill_history") as run:
        for idx, code in enumerate(scheme_codes, start=1):
            try:
                records = fetch_scheme_history(code)
                total_rows += upsert_nav_history(records)
                if records:
                    mark_history_backfilled(code)
                if idx % 25 == 0 or idx == len(scheme_codes):
                    logger.info(
                        "Progress: %d/%d schemes (%d rows)", idx, len(scheme_codes), total_rows
                    )
            except Exception as exc:
                logger.error("Failed backfill for scheme %d: %s", code, exc)
                failed.append(code)
            time.sleep(delay_sec)
        run.record("schemes", len(scheme_codes))
        run.record("rows", total_rows)
        run.record("failed", len(failed))

    logger.info("Backfill complete. Total rows: %d | Failed schemes: %d", total_rows, len(failed))
    if total_rows:
        clear_api_cache()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scheme_codes", nargs="*", type=int)
    parser.add_argument("--direct-only", action="store_true", help="Skip Regular plans")
    args = parser.parse_args()
    try:
        run_backfill(
            scheme_codes=args.scheme_codes or None,
            include_regular=False if args.direct_only else None,
        )
    finally:
        close_pool()
