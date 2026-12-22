"""
Industry AUM and estimated flows from AMFI quarterly average AUM (AAUM).

Per plan, with the same formula as the API's ``/funds/{c}/aum-history``:

    net_flow_est  = AAUM_q - AAUM_q-1 x (avg NAV_q / avg NAV_q-1)
    market_change = AAUM_q-1 x (avg NAV_q / avg NAV_q-1 - 1)

Only consecutive quarters are compared. A plan without its own NAVs borrows a sibling plan's
average-NAV growth (same option type first): plans of one fund hold the same portfolio. Plan
figures are then summed per (quarter, SEBI category, AMC); schemes without a category are
grouped under ``Unclassified``.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

UNCLASSIFIED = "Unclassified"


@dataclass
class IndustryAumRow:
    period_end: date
    sebi_category: str
    amc_name: str
    aaum_cr: float = 0.0
    net_flow_est_cr: float | None = None
    market_change_cr: float | None = None
    flow_covered_aaum_cr: float = 0.0  # AAUM of plans that have a flow estimate


def _growth(code: int, start: date, prev_start: date,
            avg_navs: dict[tuple[int, date], float]) -> float | None:
    now, before = avg_navs.get((code, start)), avg_navs.get((code, prev_start))
    return now / before if now and before else None


def plan_flows(
    plan_rows: list[dict[str, Any]], avg_navs: dict[tuple[int, date], float]
) -> dict[tuple[int, date], tuple[float, float]]:
    """
    {(scheme_code, period_end): (net_flow_est_cr, market_change_cr)} for the plans of ONE
    fund. ``plan_rows`` carry scheme_code, option_type, period_start, period_end, aaum_cr.
    """
    by_period: dict[date, dict[int, dict[str, Any]]] = defaultdict(dict)
    for r in plan_rows:
        by_period[r["period_end"]][int(r["scheme_code"])] = r

    out: dict[tuple[int, date], tuple[float, float]] = {}
    prev_end: date | None = None
    prev_rows: dict[int, dict[str, Any]] = {}
    for period_end in sorted(by_period):
        rows = by_period[period_end]
        start = next(iter(rows.values()))["period_start"]
        if prev_end is not None and prev_end + timedelta(days=1) == start:
            own = {
                code: g for code, row in rows.items() if code in prev_rows
                if (g := _growth(code, row["period_start"], prev_rows[code]["period_start"],
                                 avg_navs)) is not None
            }
            growths = dict(own)
            for code, row in rows.items():
                if code in own or code not in prev_rows or not own:
                    continue
                same_option = [g for c, g in own.items()
                               if rows[c].get("option_type") == row.get("option_type")]
                growths[code] = (same_option or list(own.values()))[0]
            for code, growth in growths.items():
                prev_aum = float(prev_rows[code]["aaum_cr"])
                out[(code, period_end)] = (float(rows[code]["aaum_cr"]) - prev_aum * growth,
                                           prev_aum * (growth - 1.0))
        prev_end, prev_rows = period_end, rows
    return out


def industry_rows(
    plan_rows: list[dict[str, Any]], avg_navs: dict[tuple[int, date], float]
) -> list[IndustryAumRow]:
    """
    Sums AAUM and flow estimates per (period_end, category, AMC). ``plan_rows`` also carry
    parent_fund_id, sebi_category and amc_name.
    """
    by_fund: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in plan_rows:
        by_fund[r["parent_fund_id"]].append(r)

    groups: dict[tuple[date, str, str], IndustryAumRow] = {}
    for rows in by_fund.values():
        flows = plan_flows(rows, avg_navs)
        for r in rows:
            key = (r["period_end"], r["sebi_category"] or UNCLASSIFIED, r["amc_name"])
            row = groups.setdefault(key, IndustryAumRow(*key))
            aaum = float(r["aaum_cr"])
            row.aaum_cr += aaum
            flow = flows.get((int(r["scheme_code"]), r["period_end"]))
            if flow is not None:
                row.net_flow_est_cr = (row.net_flow_est_cr or 0.0) + flow[0]
                row.market_change_cr = (row.market_change_cr or 0.0) + flow[1]
                row.flow_covered_aaum_cr += aaum
    return [
        IndustryAumRow(
            r.period_end, r.sebi_category, r.amc_name, round(r.aaum_cr, 2),
            None if r.net_flow_est_cr is None else round(r.net_flow_est_cr, 2),
            None if r.market_change_cr is None else round(r.market_change_cr, 2),
            round(r.flow_covered_aaum_cr, 2),
        )
        for r in sorted(groups.values(),
                        key=lambda g: (g.period_end, g.sebi_category, g.amc_name))
    ]
