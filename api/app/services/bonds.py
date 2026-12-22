"""
Bond helpers: modified duration from coupon, maturity and yield, and the rating / maturity
buckets used by portfolio breakdowns (same labels as worker/calculators/portfolio.py).
"""

import math
from datetime import date

_MATURITY_BUCKETS: tuple[tuple[str, float], ...] = (
    ("<1Y", 1.0), ("1-3Y", 3.0), ("3-5Y", 5.0), ("5-10Y", 10.0), (">10Y", math.inf),
)
UNCLASSIFIED = "UNCLASSIFIED"


def is_sovereign(isin: str | None) -> bool:
    """Government of India securities, SDLs and T-bills (``IN0``-``IN3``)."""
    return bool(isin) and len(isin) == 12 and isin.startswith("IN") and isin[2] in "0123"


def modified_duration(
    coupon_pct: float | None,
    maturity: date | None,
    ytm_pct: float | None,
    as_of: date,
    payments_per_year: int = 1,
) -> float | None:
    """
    Modified duration (years) of a fixed-coupon bond priced at ``ytm_pct``; coupons are paid
    ``payments_per_year`` times a year, counted back from maturity. None when coupon,
    maturity or yield is missing, or the bond has matured.
    """
    if coupon_pct is None or maturity is None or ytm_pct is None or maturity <= as_of:
        return None
    f = payments_per_year
    y = ytm_pct / 100.0 / f
    if y <= -1.0:
        return None
    coupon = coupon_pct / f
    price = weighted = 0.0
    step = 0
    while (pay_date := _months_before(maturity, step * 12 // f)) > as_of:
        t = (pay_date - as_of).days / 365.25
        cash = coupon + (100.0 if step == 0 else 0.0)
        pv = cash / (1.0 + y) ** (t * f)
        price += pv
        weighted += t * pv
        step += 1
    if price <= 0:
        return None
    return round((weighted / price) / (1.0 + y), 4)


def _months_before(day: date, months: int) -> date:
    """Same day ``months`` earlier (clamped to the month's last day)."""
    total = day.year * 12 + day.month - 1 - months
    year, month = divmod(total, 12)
    month += 1
    for d in (day.day, 30, 29, 28):
        try:
            return date(year, month, d)
        except ValueError:
            continue
    raise ValueError(day)


ZERO_COUPON_TYPES = frozenset({"TBILL", "CP", "CD"})
# ISIN security types of commercial paper (14) and certificates of deposit (16).
_ZERO_COUPON_ISIN_TYPES = frozenset({"14", "16"})


def is_zero_coupon(isin: str | None, instrument_type: str | None = None) -> bool:
    """
    T-bills, commercial paper and certificates of deposit: issued at a discount, no coupon.
    Uses ``instrument_type`` (security master) when given, else the ISIN: T-bills are
    sovereign ISINs with X / Y / Z (91 / 182 / 364 days) as the 9th character.
    """
    if instrument_type:
        return instrument_type.upper() in ZERO_COUPON_TYPES
    if not isin or len(isin) != 12:
        return False
    if is_sovereign(isin):
        return isin[8] in "XYZ"
    return isin[7:9] in _ZERO_COUPON_ISIN_TYPES


def holding_modified_duration(
    isin: str, coupon_pct: float | None, maturity: date | None, ytm_pct: float | None,
    as_of: date, instrument_type: str | None = None,
) -> float | None:
    """
    Government securities pay half-yearly coupons; other bonds are taken as yearly.
    T-bills, CP and CD have no coupon (taken as 0); any other bond without a coupon gives
    None.
    """
    if coupon_pct is None and is_zero_coupon(isin, instrument_type):
        coupon_pct = 0.0
    return modified_duration(coupon_pct, maturity, ytm_pct, as_of,
                             payments_per_year=2 if is_sovereign(isin) else 1)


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


def maturity_bucket(as_of: date, maturity: date | None) -> str:
    if maturity is None:
        return UNCLASSIFIED
    years = max((maturity - as_of).days / 365.25, 0.0)
    return next(name for name, limit in _MATURITY_BUCKETS if years < limit)
