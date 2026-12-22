"""
Loads AMFI statutory disclosures into the warehouse:

* scheme-wise **quarterly average AUM** -> ``fund_aum_quarterly`` (+ ``funds.aum_cr`` snapshot)
* scheme-wise **monthly TER** (Regular and Direct) -> ``fund_facts_monthly.ter_pct``
  (+ ``funds.ber_pct`` / ``total_cost_pct`` snapshot)

Each loaded period is recorded in ``amfi_disclosure_loads``, so runs are resumable and only
fetch what is new. A closed TER month is final once loaded after it ended; the running month
is re-read every ``AMFI_TER_REFRESH_DAYS``.
"""

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta

import httpx

from core.config import get_settings
from core.logging import get_logger
from domain.scheme_names import SchemePlan, build_scheme_index, scheme_match_key
from ingest.amfi_disclosures import (
    TerRecord,
    fetch_aaum,
    fetch_ter_month,
    list_aaum_periods,
    ter_month_published,
)
from repositories.disclosure_repo import (
    DATASET_AAUM,
    DATASET_TER,
    funds_for_name_matching,
    known_scheme_codes,
    loaded_periods,
    record_period_load,
    update_fund_cost_snapshot,
    upsert_monthly_ter,
    upsert_quarterly_aum,
)
from repositories.fund_repo import refresh_fund_aum_snapshot
from repositories.industry_repo import industry_table_is_empty
from services.category_tables import refresh_industry_aum

logger = get_logger(__name__)

SOURCE_AAUM = "AMFI_AAUM"
SOURCE_TER = "AMFI_TER"

_FETCH_ERRORS = (httpx.HTTPError, ValueError, KeyError)


# --- Pure helpers ---------------------------------------------------------------------------

def _month_end(day: date) -> date:
    first_next = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first_next - timedelta(days=1)


def ter_months_to_sync(
    today: date,
    months_back: int,
    loaded: Mapping[date, datetime],
    refresh_days: int,
) -> list[date]:
    """
    Month ends to (re)load, oldest first: the running month and ``months_back`` closed months.
    A month is skipped when it was loaded after it ended (final) or, for a month loaded while
    still running, less than ``refresh_days`` ago.
    """
    months = [_month_end(today)]
    for _ in range(months_back):
        months.append(_month_end(months[-1].replace(day=1) - timedelta(days=1)))
    def is_due(month_end: date) -> bool:
        loaded_at = loaded.get(month_end)
        if loaded_at is None:
            return True
        loaded_on = loaded_at.date()
        return loaded_on <= month_end and (today - loaded_on).days >= refresh_days

    return [m for m in reversed(months) if is_due(m)]


def ter_rows_for_month(
    records: Iterable[TerRecord], index: Mapping[str, list[SchemePlan]]
) -> tuple[list[dict], list[dict], int]:
    """
    Matches one month's TER records to plan-level schemes. Every option (Growth / IDCW) of a
    plan carries that plan's TER, dated by its last publication in the month. Returns
    (fact rows, fund cost rows, unmatched record count).
    """
    facts: list[dict] = []
    costs: list[dict] = []
    unmatched = 0
    for rec in records:
        plans = index.get(scheme_match_key(rec.scheme_name))
        if not plans:
            unmatched += 1
            continue
        for plan in plans:
            ter = rec.total_pct.get(plan.plan_type)
            if ter is None:
                continue
            facts.append({"scheme_code": plan.scheme_code, "as_of_date": rec.ter_date,
                          "ter_pct": ter})
            costs.append({"scheme_code": plan.scheme_code, "ter_date": rec.ter_date,
                          "ter_pct": ter, "ber_pct": rec.base_pct.get(plan.plan_type)})
    return facts, costs, unmatched


# --- Sync steps -----------------------------------------------------------------------------

def sync_quarterly_aum(max_years: int | None = None, reload: bool = False) -> dict[str, int]:
    """Loads AAUM quarters not loaded yet (all published quarters when ``max_years`` is None)."""
    periods = list_aaum_periods(max_years)
    done = {} if reload else loaded_periods(DATASET_AAUM)
    known = known_scheme_codes()
    quarters = rows = failed = 0
    for period in sorted(periods, key=lambda p: p.end):
        if period.end in done:
            continue
        try:
            records = fetch_aaum(period)
        except _FETCH_ERRORS as exc:
            logger.warning("AAUM %s: fetch failed (%s); will retry next run.", period.label, exc)
            failed += 1
            continue
        if not records:
            logger.info("AAUM %s: not published yet.", period.label)
            continue
        matched = [r for r in records if r["scheme_code"] in known]
        written = upsert_quarterly_aum(matched, period.start, period.end, SOURCE_AAUM)
        record_period_load(DATASET_AAUM, period.end, period.label, written,
                           len(records) - len(matched))
        logger.info("AAUM %s: %d schemes (%d not in fund master).",
                    period.label, written, len(records) - len(matched))
        quarters += 1
        rows += written
    refreshed = refresh_fund_aum_snapshot() if quarters else 0
    return {"aaum_quarters": quarters, "aaum_rows": rows, "aaum_failed": failed,
            "funds_aum_refreshed": refreshed}


def sync_monthly_ter(
    months_back: int, today: date | None = None, reload: bool = False
) -> dict[str, int]:
    """Loads TER for the running month and ``months_back`` closed months when due."""
    settings = get_settings()
    today = today or date.today()
    loaded = {} if reload else loaded_periods(DATASET_TER)
    due = ter_months_to_sync(today, months_back, loaded, settings.amfi_ter_refresh_days)
    if not due:
        return {"ter_months": 0, "ter_rows": 0, "ter_failed": 0}

    index = build_scheme_index(funds_for_name_matching())
    months = rows = failed = 0
    for month_end in due:
        label = month_end.strftime("%B %Y")
        try:
            if not ter_month_published(month_end):
                logger.info("TER %s: not published yet.", label)
                continue
            records = fetch_ter_month(month_end)
        except _FETCH_ERRORS as exc:
            logger.warning("TER %s: fetch failed (%s); will retry next run.", label, exc)
            failed += 1
            continue
        facts, costs, unmatched = ter_rows_for_month(records, index)
        written = upsert_monthly_ter(facts, SOURCE_TER)
        update_fund_cost_snapshot(costs)
        record_period_load(DATASET_TER, month_end, label, written, unmatched)
        logger.info("TER %s: %d plan rows from %d schemes (%d scheme names unmatched).",
                    label, written, len(records) - unmatched, unmatched)
        months += 1
        rows += written
    return {"ter_months": months, "ter_rows": rows, "ter_failed": failed}


def sync_amfi_disclosures(
    full: bool = False, reload: bool = False, rebuild_industry: bool = False
) -> dict[str, int]:
    """
    Incremental sync (nightly): AAUM of the latest ``AMFI_AAUM_RECENT_YEARS`` financial years
    and TER of the last ``AMFI_TER_RECENT_MONTHS`` months. ``full`` loads every published
    AAUM quarter and ``AMFI_TER_HISTORY_MONTHS`` of TER. ``industry_aum_quarterly`` is rebuilt
    when a quarter was loaded, when it is empty, or when ``rebuild_industry`` is set (e.g.
    after ``backfill_history`` added the NAVs its flow estimates need).
    """
    settings = get_settings()
    aum = sync_quarterly_aum(
        max_years=None if full else settings.amfi_aaum_recent_years, reload=reload
    )
    ter = sync_monthly_ter(
        settings.amfi_ter_history_months if full else settings.amfi_ter_recent_months,
        reload=reload,
    )
    industry = (
        refresh_industry_aum()
        if rebuild_industry or aum["aaum_quarters"] or industry_table_is_empty() else 0
    )
    return {**aum, **ter, "industry_aum_rows": industry}
