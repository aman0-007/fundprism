"""
Reference series derived from data the pipeline already has, used when no official data has
been imported: risk-free rate (liquid fund yield), factor spreads (index proxies), SEBI
market-cap classes (index membership) and index constituents (index-fund portfolios).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

import pandas as pd

from domain.factors import RISK_FREE_LEG, FactorSpec

# Trailing window for the money-market yield; liquid funds hold paper of up to 91 days.
RF_WINDOW_DAYS = 91
_MAX_LAG_DAYS = 7

# Minimum index sizes before membership is trusted (Nifty 100 / Midcap 150 can be slightly
# under-reported by a disclosure that groups or omits a few lines).
_MIN_LARGE_MEMBERS = 90
_MIN_MID_MEMBERS = 135

# An index fund's disclosure stands in for the index only if it is (nearly) complete.
_MIN_EQUITY_WEIGHT_PCT = 90.0
_MIN_CONSTITUENT_SHARE = 0.9


def risk_free_from_liquid_nav(
    nav: pd.Series, window_days: int = RF_WINDOW_DAYS
) -> list[tuple[date, float]]:
    """
    Month-end annualised trailing ``window_days`` return (%) of a liquid fund: a market proxy
    for the 91-day T-bill yield (slightly understated by the fund's expense ratio).
    """
    clean = nav.sort_index().dropna()
    clean = clean[clean > 0]
    if len(clean) < 2:
        return []
    month_ends = clean.groupby(clean.index.to_period("M")).tail(1)
    out: list[tuple[date, float]] = []
    for ts, value in month_ends.items():
        start_target = ts - pd.Timedelta(days=window_days)
        prior = clean.loc[:start_target]
        if prior.empty or (start_target - prior.index[-1]).days > _MAX_LAG_DAYS:
            continue
        days = (ts - prior.index[-1]).days
        rate = ((value / prior.iloc[-1]) ** (365.0 / days) - 1.0) * 100.0
        out.append((ts.date(), round(float(rate), 4)))
    return out


def _leg(frame: pd.DataFrame, preferences: tuple[str, ...]) -> pd.Series | None:
    """Return series of a factor leg: each month from the first preferred index with data."""
    series: pd.Series | None = None
    for code in preferences:
        if code in frame.columns:
            series = frame[code] if series is None else series.combine_first(frame[code])
    return series


def factor_spreads(
    index_monthly_pct: pd.DataFrame,
    rf_monthly_pct: pd.Series,
    specs: Iterable[FactorSpec],
) -> pd.DataFrame:
    """
    Long-short monthly factor returns (%) from index returns (columns = index codes, index =
    month end). Each leg uses, month by month, the first preferred index with data. Factors
    whose legs have no data are omitted.
    """
    factors: dict[str, pd.Series] = {}
    for spec in specs:
        long = _leg(index_monthly_pct, spec.long)
        if long is None:
            continue
        if spec.short == (RISK_FREE_LEG,):
            short = rf_monthly_pct.reindex(index_monthly_pct.index).ffill()
        else:
            short = _leg(index_monthly_pct, spec.short)
            if short is None or set(spec.short) & set(spec.long):
                continue
        spread = (long - short).dropna()
        if not spread.empty:
            factors[spec.code] = spread.round(4)
    return pd.DataFrame(factors)


def _complete_set(
    members: Mapping[str, set[str]], alternatives: tuple[tuple[str, ...], ...]
) -> set[str]:
    """Union of the first alternative whose indices all have members."""
    for codes in alternatives:
        if all(members.get(code) for code in codes):
            return set().union(*(members[code] for code in codes))
    return set()


@dataclass(frozen=True)
class CapIndexSets:
    large: tuple[tuple[str, ...], ...]
    mid: tuple[tuple[str, ...], ...]
    small: tuple[tuple[str, ...], ...]


def market_cap_classes(
    members: Mapping[str, set[str]],
    index_sets: CapIndexSets,
    domestic_equity_isins: Iterable[str] = (),
) -> dict[str, str]:
    """
    ISIN -> LARGE / MID / SMALL from index membership. When the large and mid universes are
    both complete, every other listed Indian equity (``INE…`` ISIN) is SMALL by SEBI's
    definition (rank > 250), so ``domestic_equity_isins`` are classified too.
    """
    large = _complete_set(members, index_sets.large)
    mid = _complete_set(members, index_sets.mid) - large
    small = _complete_set(members, index_sets.small) - large - mid

    classes = {isin: "SMALL" for isin in small}
    classes.update({isin: "MID" for isin in mid})
    classes.update({isin: "LARGE" for isin in large})
    if len(large) >= _MIN_LARGE_MEMBERS and len(mid) >= _MIN_MID_MEMBERS:
        for isin in domestic_equity_isins:
            if isin.startswith("INE") and isin not in classes:
                classes[isin] = "SMALL"
    return classes


def constituents_from_holdings(
    holdings: Iterable[Mapping[str, object]],
    expected_count: int | None = None,
) -> list[dict[str, object]]:
    """
    Index constituents implied by an index fund's portfolio: equity lines only, weights
    rescaled to sum to 100 (the fund's cash/futures sleeve is removed). Returns [] when the
    disclosure is partial (< 90 % in equity) or holds fewer than 90 % of the index's
    ``expected_count`` stocks (sampled replication).
    """
    equity = [
        h for h in holdings
        if h.get("asset_class") == "EQUITY" and str(h.get("stock_isin", "")).startswith("IN")
        and float(h.get("weight_pct") or 0) > 0
    ]
    total = sum(float(h["weight_pct"]) for h in equity)
    if total < _MIN_EQUITY_WEIGHT_PCT:
        return []
    if expected_count and len(equity) < _MIN_CONSTITUENT_SHARE * expected_count:
        return []
    return [
        {
            "isin": h["stock_isin"],
            "security_name": h.get("stock_name"),
            "weight_pct": round(float(h["weight_pct"]) * 100.0 / total, 4),
        }
        for h in equity
    ]


def blend_constituents(
    legs: Iterable[tuple[float, Iterable[Mapping[str, object]]]],
) -> list[dict[str, object]]:
    """
    A blended index list from ``(share, constituents)`` legs, e.g. 50 % Nifty 100 + 50 %
    Nifty Midcap 150. Each leg is first scaled to 100; companies in several legs are added
    up and the result is scaled to exactly 100 (any rounding residue goes to the largest
    line). Returns [] if any leg is empty.
    """
    merged: dict[str, dict[str, object]] = {}
    for share, members in legs:
        rows = [m for m in members if float(m.get("weight_pct") or 0) > 0]
        leg_total = sum(float(m["weight_pct"]) for m in rows)
        if leg_total <= 0:
            return []
        for m in rows:
            isin = str(m["isin"])
            weight = share * float(m["weight_pct"]) / leg_total
            if isin in merged:
                merged[isin]["weight_pct"] = float(merged[isin]["weight_pct"]) + weight
            else:
                merged[isin] = {"isin": isin, "security_name": m.get("security_name"),
                                "sector": m.get("sector"), "weight_pct": weight}
    total = sum(float(r["weight_pct"]) for r in merged.values())
    if total <= 0:
        return []
    out = sorted(merged.values(), key=lambda r: -float(r["weight_pct"]))
    for r in out:
        r["weight_pct"] = round(float(r["weight_pct"]) * 100.0 / total, 4)
    out[0]["weight_pct"] = round(
        float(out[0]["weight_pct"]) + 100.0 - sum(float(r["weight_pct"]) for r in out), 4
    )
    return out
