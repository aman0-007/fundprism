"""
Category-level tables refreshed by the worker so the API never computes them per request:

* ``fund_period_ranks``: returns and ranks of every fund for 1M ... 10Y (nightly)
* ``industry_aum_quarterly``: AUM and estimated flows per category and AMC (after AMFI loads)
"""

from calculators.aum_flows import industry_rows
from calculators.period_ranks import build_period_rank_rows, dates_needed
from core.config import get_settings
from core.logging import get_logger
from repositories.analytics_repo import load_peer_universe
from repositories.industry_repo import (
    load_plan_aaum,
    load_quarter_average_navs,
    replace_industry_aum,
)
from repositories.period_ranks_repo import (
    latest_universe_nav_date,
    navs_on_or_before,
    replace_period_ranks,
)

logger = get_logger(__name__)


def refresh_period_ranks() -> int:
    """Ranks every period ending on the latest NAV date (one end date for every fund)."""
    end = latest_universe_nav_date()
    universe = load_peer_universe()
    if end is None or universe.empty:
        return 0
    navs_on = {d: navs_on_or_before(d) for d in dates_needed(end)}
    rows = build_period_rank_rows(universe, end, navs_on, get_settings().min_peer_group_size)
    written = replace_period_ranks(rows)
    logger.info("Period ranks: %d rows ending %s.", written, end)
    return written


def refresh_industry_aum() -> int:
    rows = industry_rows(load_plan_aaum(), load_quarter_average_navs())
    written = replace_industry_aum(rows)
    logger.info("Industry AUM: %d (quarter, category, AMC) rows.", written)
    return written
