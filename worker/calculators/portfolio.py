"""
Portfolio statistics computed from one monthly holdings snapshot.

Holdings carry ``weight_pct`` in percent of net assets. Security attributes (sector,
market-cap class, rating, maturity, issuer, P/E, P/B) come from the disclosure itself or are
filled from ``security_master`` / ``security_valuations`` by the caller.
"""

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from domain.isin import is_sovereign, sovereign_issuer

UNCLASSIFIED = "UNCLASSIFIED"
_SIZE_SCORE = {"LARGE": 1.0, "MID": 2.0, "SMALL": 3.0}
_MATURITY_BUCKETS: tuple[tuple[str, float], ...] = (
    ("<1Y", 1.0),
    ("1-3Y", 3.0),
    ("3-5Y", 5.0),
    ("5-10Y", 10.0),
    (">10Y", math.inf),
)
_COMPLETE_RANGE = (95.0, 105.0)
_STYLE_TILT = 0.10  # +/-10 % valuation premium vs market separates value/blend/growth
# Style box only for portfolios with a real equity sleeve: debt/liquid funds holding 1-2 %
# equity (or index-membership noise) must not be labelled LARGE/MID/SMALL.
_MIN_STYLE_EQUITY_PCT = 10.0


@dataclass(frozen=True)
class Holding:
    isin: str
    name: str
    asset_class: str
    weight_pct: float
    sector: str | None = None
    market_cap: str | None = None
    credit_rating: str | None = None
    maturity_date: date | None = None
    ytm_pct: float | None = None
    issuer: str | None = None
    pe: float | None = None
    pb: float | None = None


@dataclass
class PortfolioStats:
    n_holdings: int
    n_equity_holdings: int
    weight_sum_pct: float
    equity_pct: float
    debt_pct: float
    cash_pct: float
    other_pct: float
    top10_pct: float
    large_cap_pct: float | None
    mid_cap_pct: float | None
    small_cap_pct: float | None
    sector_coverage_pct: float | None
    ytm_pct: float | None
    avg_maturity_yrs: float | None
    portfolio_pe: float | None
    portfolio_pb: float | None
    style_size: str | None
    style_value: str | None
    turnover_est_pct: float | None
    is_complete: bool
    breakdowns: dict[str, Any] = field(default_factory=dict)


def rating_bucket(rating: str | None, isin: str | None = None) -> str:
    """Collapses agency ratings into SOV / AAA / AA / A / BELOW_A / UNRATED."""
    if is_sovereign(isin):
        return "SOV"
    if not rating:
        return "UNRATED"
    r = rating.upper().replace("(SO)", "").replace("(CE)", "").strip()
    r = r.split()[-1] if r else r
    if r in {"SOV", "SOVEREIGN", "GOI"}:
        return "SOV"
    if r.startswith("AAA") or r.startswith("A1+") or r == "A1":
        return "AAA"
    if r.startswith("AA"):
        return "AA"
    if r.startswith("A"):
        return "A"
    if r in {"UNRATED", "NR", "NOT RATED"}:
        return "UNRATED"
    return "BELOW_A"


def _pct(value: float) -> float:
    return round(value, 4)


def _weights_by(items: list[Holding], key) -> dict[str, float]:
    out: dict[str, float] = {}
    for h in items:
        label = key(h) or UNCLASSIFIED
        out[label] = out.get(label, 0.0) + h.weight_pct
    return {k: _pct(v) for k, v in sorted(out.items(), key=lambda kv: -kv[1])}


def _harmonic_weighted(items: list[tuple[float, float]]) -> tuple[float | None, float]:
    """Weighted harmonic mean of positive ratios; returns (value, covered_weight)."""
    valid = [(w, v) for w, v in items if v is not None and v > 0 and w > 0]
    covered = sum(w for w, _ in valid)
    if covered <= 0:
        return None, 0.0
    return covered / sum(w / v for w, v in valid), covered


def _maturity_years(as_of: date, maturity: date | None) -> float | None:
    if maturity is None:
        return None
    return max((maturity - as_of).days / 365.25, 0.0)


def _style_value(
    pe: float | None, pb: float | None, market_pe: float | None, market_pb: float | None
) -> str | None:
    tilts = [
        math.log(p / m)
        for p, m in ((pe, market_pe), (pb, market_pb))
        if p and m and p > 0 and m > 0
    ]
    if not tilts:
        return None
    score = sum(tilts) / len(tilts)
    if score < -_STYLE_TILT:
        return "VALUE"
    if score > _STYLE_TILT:
        return "GROWTH"
    return "BLEND"


def _style_size(cap_weights: dict[str, float]) -> str | None:
    known = {k: v for k, v in cap_weights.items() if k in _SIZE_SCORE and v > 0}
    total = sum(known.values())
    if total < _MIN_STYLE_EQUITY_PCT:
        return None
    score = sum(_SIZE_SCORE[k] * v for k, v in known.items()) / total
    if score <= 1.5:
        return "LARGE"
    if score <= 2.25:
        return "MID"
    return "SMALL"


def style_weights(
    equity: list[Holding], market_pe: float | None, market_pb: float | None
) -> dict[str, float]:
    """
    Weight (% of NAV) per 9-box cell "SIZE|VALUE": each stock's size is its market-cap
    class and its value class comes from its own P/E and P/B against the market (same rule
    as the portfolio's ``style_value``). Stocks missing either are left out.
    """
    out: dict[str, float] = {}
    for h in equity:
        style = _style_value(h.pe, h.pb, market_pe, market_pb)
        if h.market_cap not in _SIZE_SCORE or style is None:
            continue
        key = f"{h.market_cap}|{style}"
        out[key] = _pct(out.get(key, 0.0) + h.weight_pct)
    return out


# Turnover needs prices for at least this share of the previous snapshot's weight.
MIN_TURNOVER_PRICED_PCT = 80.0


def is_complete_weight_sum(weight_sum_pct: float) -> bool:
    """A disclosure is complete when its weights (cash included) sum to 95-105 %."""
    lo, hi = _COMPLETE_RANGE
    return lo <= weight_sum_pct <= hi


def estimate_turnover(
    current: dict[str, float],
    previous: dict[str, float] | None,
    price_returns: dict[str, float] | None = None,
) -> float | None:
    """
    One-way turnover estimate (%) between two snapshots of non-cash weights (% of NAV).

    The previous weights are first moved by each security's price return over the gap
    (``price_returns``, %), with the rest of the portfolio (cash, unpriced) held flat, and
    rescaled so the whole portfolio is 100 again. Then 0.5 x sum(|w_t - drifted w_t-1|).
    None when less than 80 % of the previous weight is priced.
    """
    if not previous:
        return None
    returns = price_returns or {}
    total = sum(previous.values())
    priced = sum(w for k, w in previous.items() if k in returns)
    if total <= 0 or 100.0 * priced / total < MIN_TURNOVER_PRICED_PCT:
        return None
    moved = {k: w * (1.0 + returns.get(k, 0.0) / 100.0) for k, w in previous.items()}
    rest = max(100.0 - total, 0.0)  # cash and anything not listed, held flat
    scale = 100.0 / (rest + sum(moved.values()))
    drifted = {k: w * scale for k, w in moved.items()}
    keys = set(current) | set(drifted)
    return round(0.5 * sum(abs(current.get(k, 0.0) - drifted.get(k, 0.0)) for k in keys), 2)


def compute_portfolio_stats(
    holdings: list[Holding],
    as_of: date,
    previous_weights: dict[str, float] | None = None,
    market_pe: float | None = None,
    market_pb: float | None = None,
    previous_returns: dict[str, float] | None = None,
    previous_is_complete: bool = True,
) -> PortfolioStats:
    """
    Turnover is only estimated when both this disclosure and the previous one are complete:
    a partial list would count missing holdings as trades.
    """
    equity = [h for h in holdings if h.asset_class == "EQUITY"]
    debt = [h for h in holdings if h.asset_class == "DEBT"]
    non_cash = [h for h in holdings if h.asset_class != "CASH"]

    by_class = {c: sum(h.weight_pct for h in holdings if h.asset_class == c) for c in
                ("EQUITY", "DEBT", "CASH", "OTHER")}
    weight_sum = sum(h.weight_pct for h in holdings)
    top10 = sum(sorted((h.weight_pct for h in non_cash), reverse=True)[:10])

    cap_weights = _weights_by(equity, lambda h: h.market_cap)
    sector_weights = _weights_by(equity, lambda h: h.sector)
    equity_total = by_class["EQUITY"]
    sector_known = equity_total - sector_weights.get(UNCLASSIFIED, 0.0)

    rating_weights = _weights_by(debt, lambda h: rating_bucket(h.credit_rating, h.isin))
    issuer_weights = _weights_by(debt, lambda h: h.issuer or sovereign_issuer(h.isin))

    maturity_weights: dict[str, float] = {}
    mat_pairs: list[tuple[float, float]] = []
    for h in debt:
        years = _maturity_years(as_of, h.maturity_date)
        if years is None:
            label = UNCLASSIFIED
        else:
            label = next(name for name, limit in _MATURITY_BUCKETS if years < limit)
            mat_pairs.append((h.weight_pct, years))
        maturity_weights[label] = _pct(maturity_weights.get(label, 0.0) + h.weight_pct)

    mat_total = sum(w for w, _ in mat_pairs)
    avg_maturity = sum(w * y for w, y in mat_pairs) / mat_total if mat_total > 0 else None
    ytm_pairs = [(h.weight_pct, h.ytm_pct) for h in debt if h.ytm_pct is not None]
    ytm_total = sum(w for w, _ in ytm_pairs)
    ytm = sum(w * y for w, y in ytm_pairs) / ytm_total if ytm_total > 0 else None

    pe, pe_cov = _harmonic_weighted([(h.weight_pct, h.pe) for h in equity])
    pb, pb_cov = _harmonic_weighted([(h.weight_pct, h.pb) for h in equity])

    current_weights = {h.isin: h.weight_pct for h in non_cash}
    is_complete = is_complete_weight_sum(weight_sum)
    caps_known = any(k in _SIZE_SCORE for k in cap_weights)

    def _cap(label: str) -> float | None:
        return cap_weights.get(label, 0.0) if caps_known else None

    return PortfolioStats(
        n_holdings=len(holdings),
        n_equity_holdings=len(equity),
        weight_sum_pct=_pct(weight_sum),
        equity_pct=_pct(by_class["EQUITY"]),
        debt_pct=_pct(by_class["DEBT"]),
        cash_pct=_pct(by_class["CASH"]),
        other_pct=_pct(by_class["OTHER"]),
        top10_pct=_pct(top10),
        large_cap_pct=_cap("LARGE"),
        mid_cap_pct=_cap("MID"),
        small_cap_pct=_cap("SMALL"),
        sector_coverage_pct=_pct(100.0 * sector_known / equity_total) if equity_total else None,
        ytm_pct=round(ytm, 4) if ytm is not None else None,
        avg_maturity_yrs=round(avg_maturity, 4) if avg_maturity is not None else None,
        portfolio_pe=round(pe, 4) if pe is not None else None,
        portfolio_pb=round(pb, 4) if pb is not None else None,
        style_size=_style_size(cap_weights),
        style_value=(
            _style_value(pe, pb, market_pe, market_pb)
            if equity_total >= _MIN_STYLE_EQUITY_PCT else None
        ),
        turnover_est_pct=(
            estimate_turnover(current_weights, previous_weights, previous_returns)
            if is_complete and previous_is_complete else None
        ),
        is_complete=is_complete,
        breakdowns={
            "sector": sector_weights,
            "market_cap": cap_weights,
            "credit_rating": rating_weights,
            "maturity": maturity_weights,
            "issuer": issuer_weights,
            "valuation_coverage_pct": {
                "pe": _pct(100.0 * pe_cov / equity_total) if equity_total else None,
                "pb": _pct(100.0 * pb_cov / equity_total) if equity_total else None,
            },
            "style": style_weights(equity, market_pe, market_pb),
        },
    )
