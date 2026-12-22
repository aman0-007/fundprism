"""
Peer-group ranking within normalized SEBI categories.

Input is a month-end NAV matrix (rows = month ends, columns = scheme codes) plus each
scheme's (sebi_category, plan_type). Direct and Regular plans are ranked separately so that
expense-ratio differences do not distort quartiles.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

TRAILING_METRICS: dict[str, int] = {"TRAILING_1Y": 12, "TRAILING_3Y": 36, "TRAILING_5Y": 60}
CALENDAR_METRIC = "CAL_YEAR"


@dataclass(frozen=True)
class PeerRankRow:
    scheme_code: int
    metric: str
    period_end: Any
    sebi_category: str
    plan_type: str
    return_pct: float
    rank: int
    peer_count: int
    quartile: int
    percentile: float


@dataclass(frozen=True)
class CategoryStatRow:
    sebi_category: str
    plan_type: str
    metric: str
    period_end: Any
    peer_count: int
    mean_pct: float
    median_pct: float
    p25_pct: float
    p75_pct: float


def trailing_returns(month_end_nav: pd.DataFrame, months: int) -> pd.DataFrame:
    """Annualized (CAGR) trailing returns in % for every month end with a full window."""
    ratio = month_end_nav / month_end_nav.shift(months)
    years = months / 12.0
    return (ratio ** (1.0 / years) - 1.0) * 100.0 if years > 1 else (ratio - 1.0) * 100.0


def calendar_returns(month_end_nav: pd.DataFrame) -> pd.DataFrame:
    """Full calendar-year returns in % indexed by the December month end."""
    december = month_end_nav[month_end_nav.index.month == 12]
    return (december / december.shift(1) - 1.0) * 100.0


def assign_ranks(long: pd.DataFrame, keys: list[str], min_peers: int) -> pd.DataFrame:
    """
    Ranks ``return_pct`` within each group of ``keys`` (1 = best, ties share the best rank)
    and adds ``peer_count``, ``quartile`` (1 = top: ceil(4 x rank / peers), at most 4) and
    ``percentile`` (100 = best). Groups with fewer than ``min_peers`` funds are dropped.
    """
    if long.empty:
        return long
    long = long.copy()
    long["peer_count"] = long.groupby(keys)["return_pct"].transform("count")
    long = long[long["peer_count"] >= min_peers].copy()
    if long.empty:
        return long
    long["rank"] = long.groupby(keys)["return_pct"].rank(ascending=False, method="min")
    long["rank"] = long["rank"].astype(int)
    n = long["peer_count"]
    long["quartile"] = np.minimum(4, np.ceil(4 * long["rank"] / n)).astype(int)
    long["percentile"] = np.where(n > 1, 100.0 * (n - long["rank"]) / (n - 1), 100.0).round(2)
    return long


def _rank_frame(
    returns: pd.DataFrame,
    meta: pd.DataFrame,
    metric: str,
    min_peers: int,
) -> tuple[list[PeerRankRow], list[CategoryStatRow]]:
    long = returns.stack().rename("return_pct").reset_index()
    long.columns = ["period_end", "scheme_code", "return_pct"]
    long = long[np.isfinite(long["return_pct"])]
    if long.empty:
        return [], []

    long = long.join(meta, on="scheme_code", how="inner")
    keys = ["sebi_category", "plan_type", "period_end"]
    long = assign_ranks(long, keys, min_peers)
    if long.empty:
        return [], []

    ranks = [
        PeerRankRow(
            scheme_code=int(r.scheme_code),
            metric=metric,
            period_end=r.period_end.date(),
            sebi_category=r.sebi_category,
            plan_type=r.plan_type,
            return_pct=round(float(r.return_pct), 4),
            rank=int(r.rank),
            peer_count=int(r.peer_count),
            quartile=int(r.quartile),
            percentile=float(r.percentile),
        )
        for r in long.itertuples(index=False)
    ]

    stats_df = long.groupby(keys)["return_pct"].agg(
        peer_count="count",
        mean_pct="mean",
        median_pct="median",
        p25_pct=lambda s: s.quantile(0.25),
        p75_pct=lambda s: s.quantile(0.75),
    )
    stats = [
        CategoryStatRow(
            sebi_category=cat,
            plan_type=plan,
            metric=metric,
            period_end=period_end.date(),
            peer_count=int(row.peer_count),
            mean_pct=round(float(row.mean_pct), 4),
            median_pct=round(float(row.median_pct), 4),
            p25_pct=round(float(row.p25_pct), 4),
            p75_pct=round(float(row.p75_pct), 4),
        )
        for (cat, plan, period_end), row in stats_df.iterrows()
    ]
    return ranks, stats


def _select_periods(frame: pd.DataFrame, since: pd.Timestamp | None) -> pd.DataFrame:
    """Keeps every month end on or after ``since``."""
    if frame.empty or since is None:
        return frame
    return frame[frame.index >= since]


def compute_peer_ranks(
    month_end_nav: pd.DataFrame,
    meta: pd.DataFrame,
    min_peers: int = 5,
    since: pd.Timestamp | None = None,
) -> tuple[list[PeerRankRow], list[CategoryStatRow]]:
    """
    ``meta`` is indexed by scheme_code with columns ``sebi_category`` and ``plan_type``.
    Returns peer ranks for full calendar years and for trailing 1Y/3Y/5Y returns at every
    month end, limited to periods on/after ``since``. ``month_end_nav`` must hold completed
    months only (see ``calculators.sampling.complete_months``).
    """
    if month_end_nav.empty:
        return [], []
    month_end_nav = month_end_nav.sort_index()
    all_ranks: list[PeerRankRow] = []
    all_stats: list[CategoryStatRow] = []

    cal = calendar_returns(month_end_nav)
    frames = {CALENDAR_METRIC: cal[cal.index >= since] if since is not None else cal}
    frames.update(
        {
            m: _select_periods(trailing_returns(month_end_nav, n), since)
            for m, n in TRAILING_METRICS.items()
        }
    )
    for metric, frame in frames.items():
        ranks, stats = _rank_frame(frame, meta, metric, min_peers)
        all_ranks.extend(ranks)
        all_stats.extend(stats)
    return all_ranks, all_stats
