"""
Category ranks of point-to-point returns over fixed periods (1M ... 10Y) ending on one
common date, for the category returns table.

Up to 1Y the return is a plain return; longer periods are annualized (CAGR) over the actual
days between the two NAVs used. Quartiles and the minimum group size follow
``calculators.peers``.
"""

from dataclasses import dataclass
from datetime import date

import pandas as pd

from calculators.peers import assign_ranks

# Period -> length in months.
PERIOD_MONTHS: dict[str, int] = {
    "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "2Y": 24, "3Y": 36, "5Y": 60, "7Y": 84, "10Y": 120,
}
# A NAV older than this (days before the date it stands for) is treated as missing.
NAV_LAG_DAYS = 7


@dataclass(frozen=True)
class PeriodRankRow:
    scheme_code: int
    period: str
    sebi_category: str
    plan_type: str
    start_date: date
    end_date: date
    start_nav: float
    end_nav: float
    return_pct: float
    rank: int
    peer_count: int
    quartile: int
    previous_rank: int | None = None
    previous_quartile: int | None = None


NavPoint = tuple[date, float]  # (nav_date, nav)


def period_start(end: date, period: str) -> date:
    return (pd.Timestamp(end) - pd.DateOffset(months=PERIOD_MONTHS[period])).date()


def last_completed_month_end(end: date) -> date:
    """Last day of the month before ``end``'s month."""
    return (pd.Timestamp(end).replace(day=1) - pd.Timedelta(days=1)).date()


def period_return_pct(period: str, start: NavPoint, end: NavPoint) -> float | None:
    """Plain return up to 1Y, CAGR beyond (over the actual days between the two NAVs)."""
    (d0, v0), (d1, v1) = start, end
    if v0 <= 0 or v1 <= 0 or d1 <= d0:
        return None
    ratio = v1 / v0
    if PERIOD_MONTHS[period] <= 12:
        return (ratio - 1.0) * 100.0
    return (ratio ** (365.25 / (d1 - d0).days) - 1.0) * 100.0


def rank_period(
    meta: pd.DataFrame,
    period: str,
    start_navs: dict[int, NavPoint],
    end_navs: dict[int, NavPoint],
    min_peers: int,
) -> pd.DataFrame:
    """
    Returns, ranks and quartiles of one period within each (sebi_category, plan_type).
    ``meta`` is indexed by scheme_code; funds without a NAV at either end (too young, or no
    recent NAV) are left out.
    """
    rows = []
    for code, end in end_navs.items():
        start = start_navs.get(code)
        if start is None or code not in meta.index:
            continue
        ret = period_return_pct(period, start, end)
        if ret is None:
            continue
        rows.append({"scheme_code": code, "return_pct": ret, "start_nav": start[1],
                     "end_nav": end[1]})
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows).join(meta, on="scheme_code", how="inner")
    return assign_ranks(frame, ["sebi_category", "plan_type"], min_peers)


def build_period_rank_rows(
    meta: pd.DataFrame,
    end: date,
    navs_on: dict[date, dict[int, NavPoint]],
    min_peers: int,
) -> list[PeriodRankRow]:
    """
    Ranks every period ending on ``end`` and attaches the rank of the same period ending at
    the last completed month end. ``navs_on[d]`` holds each scheme's latest NAV within
    ``NAV_LAG_DAYS`` on or before ``d`` (for ``end``, its previous month end and every
    period start).
    """
    previous_end = last_completed_month_end(end)
    out: list[PeriodRankRow] = []
    for period in PERIOD_MONTHS:
        start = period_start(end, period)
        current = rank_period(meta, period, navs_on.get(start, {}), navs_on.get(end, {}),
                              min_peers)
        if current.empty:
            continue
        previous = rank_period(meta, period, navs_on.get(period_start(previous_end, period), {}),
                               navs_on.get(previous_end, {}), min_peers)
        prev_by_code = (
            previous.set_index("scheme_code")[["rank", "quartile"]].to_dict("index")
            if not previous.empty else {}
        )
        for r in current.itertuples(index=False):
            prev = prev_by_code.get(r.scheme_code, {})
            out.append(PeriodRankRow(
                scheme_code=int(r.scheme_code), period=period,
                sebi_category=r.sebi_category, plan_type=r.plan_type,
                start_date=start, end_date=end,
                start_nav=float(r.start_nav), end_nav=float(r.end_nav),
                return_pct=round(float(r.return_pct), 4),
                rank=int(r.rank), peer_count=int(r.peer_count), quartile=int(r.quartile),
                previous_rank=int(prev["rank"]) if prev else None,
                previous_quartile=int(prev["quartile"]) if prev else None,
            ))
    return out


def dates_needed(end: date) -> list[date]:
    """Every date whose NAVs ``build_period_rank_rows`` reads."""
    previous_end = last_completed_month_end(end)
    dates = {end, previous_end}
    for period in PERIOD_MONTHS:
        dates.add(period_start(end, period))
        dates.add(period_start(previous_end, period))
    return sorted(dates)
