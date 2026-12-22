"""
AMFI disclosures sync: scheme-wise quarterly average AUM and monthly TER.

  python -m jobs.amfi_disclosures                  # incremental (also run by the nightly job)
  python -m jobs.amfi_disclosures --full           # all AAUM quarters + TER history backfill
  python -m jobs.amfi_disclosures --full --reload  # re-read periods already loaded
  python -m jobs.amfi_disclosures --ter-months 12  # TER for the last 12 months only
  python -m jobs.amfi_disclosures --rebuild-industry  # also rebuild industry_aum_quarterly
"""

import argparse
import sys

from core import close_pool, get_logger
from core.cache import clear_api_cache
from core.job_tracking import track_job
from services.amfi_disclosures import sync_amfi_disclosures, sync_monthly_ter
from services.category_tables import refresh_industry_aum

logger = get_logger("jobs.amfi_disclosures")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--full", action="store_true",
                        help="Every published AAUM quarter and AMFI_TER_HISTORY_MONTHS of TER")
    parser.add_argument("--reload", action="store_true",
                        help="Re-read periods already recorded as loaded")
    parser.add_argument("--ter-months", type=int, metavar="N",
                        help="Only TER: the running month and N closed months")
    parser.add_argument("--rebuild-industry", action="store_true",
                        help="Rebuild industry_aum_quarterly even when no new quarter is loaded "
                             "(run after backfill_history)")
    args = parser.parse_args(argv)

    with track_job("amfi_disclosures") as run:
        if args.ter_months is not None:
            counts = sync_monthly_ter(args.ter_months, reload=args.reload)
            if args.rebuild_industry:
                counts["industry_aum_rows"] = refresh_industry_aum()
        else:
            counts = sync_amfi_disclosures(full=args.full, reload=args.reload,
                                           rebuild_industry=args.rebuild_industry)
        for key, value in counts.items():
            run.record(key, value)
    clear_api_cache()
    logger.info("AMFI disclosures sync finished: %s", counts)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    finally:
        close_pool()
