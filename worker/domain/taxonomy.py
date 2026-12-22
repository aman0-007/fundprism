"""
Normalizes AMFI section headers into canonical SEBI categories.

AMFI's NAVAll.txt groups schemes under headers such as
``Open Ended Schemes(Equity Scheme - Large Cap Fund)``. Over the years AMFI has used
several spellings and the pre-2018 taxonomy ("Income/Debt Oriented Scheme - ...") still
appears for old schemes. This module maps every variant onto the SEBI (Oct-2017)
category names so that peer groups are built from exact matches.
"""

import re
from dataclasses import dataclass

_HEADER_RE = re.compile(r"^\s*(?:open|close|interval)\s+ended\s+schemes?\s*\((.*)\)\s*$", re.I)


@dataclass(frozen=True)
class CategoryInfo:
    sebi_category: str
    category_group: str  # EQUITY / DEBT / HYBRID / SOLUTION / INDEX / ETF / FOF / OTHER


# (keyword in lower-cased sub-category, canonical name); first match wins.
_EQUITY_RULES: tuple[tuple[str, str], ...] = (
    ("large & mid", "Large & Mid Cap Fund"),
    ("large and mid", "Large & Mid Cap Fund"),
    ("large cap", "Large Cap Fund"),
    ("mid cap", "Mid Cap Fund"),
    ("small cap", "Small Cap Fund"),
    ("multi cap", "Multi Cap Fund"),
    ("flexi cap", "Flexi Cap Fund"),
    ("elss", "ELSS"),
    ("focused", "Focused Fund"),
    ("dividend yield", "Dividend Yield Fund"),
    ("value", "Value Fund"),
    ("contra", "Contra Fund"),
    ("sectoral", "Sectoral/Thematic Fund"),
    ("thematic", "Sectoral/Thematic Fund"),
)

_DEBT_RULES: tuple[tuple[str, str], ...] = (
    ("overnight", "Overnight Fund"),
    ("liquid", "Liquid Fund"),
    ("money market", "Money Market Fund"),
    ("ultra short", "Ultra Short Duration Fund"),
    ("low duration", "Low Duration Fund"),
    ("medium to long", "Medium to Long Duration Fund"),
    ("medium", "Medium Duration Fund"),
    ("short", "Short Duration Fund"),
    ("long", "Long Duration Fund"),
    ("dynamic", "Dynamic Bond Fund"),
    ("corporate bond", "Corporate Bond Fund"),
    ("credit risk", "Credit Risk Fund"),
    ("banking and psu", "Banking and PSU Fund"),
    ("10-year constant", "Gilt Fund with 10 year Constant Duration"),
    ("constant maturity", "Gilt Fund with 10 year Constant Duration"),
    ("gilt", "Gilt Fund"),
    ("floating", "Floater Fund"),
    ("floater", "Floater Fund"),
    ("fixed term", "Fixed Term Plan"),
)

_HYBRID_RULES: tuple[tuple[str, str], ...] = (
    ("aggressive", "Aggressive Hybrid Fund"),
    ("balanced hybrid", "Balanced Hybrid Fund"),
    ("conservative", "Conservative Hybrid Fund"),
    ("arbitrage", "Arbitrage Fund"),
    ("balanced advantage", "Dynamic Asset Allocation / Balanced Advantage Fund"),
    ("dynamic asset", "Dynamic Asset Allocation / Balanced Advantage Fund"),
    ("multi asset", "Multi Asset Allocation Fund"),
    ("equity savings", "Equity Savings Fund"),
)

_ETF_RULES: tuple[tuple[str, str], ...] = (
    ("gold", "Gold ETF"),
    ("silver", "Silver ETF"),
    ("debt", "Debt ETF"),
    ("overseas", "Overseas ETF"),
    ("hybrid", "Hybrid ETF"),
    ("equity", "Equity ETF"),
)

# Categories whose tax treatment is unambiguous (others are left NULL on purpose).
_EQUITY_TAXED = {
    "Large Cap Fund", "Large & Mid Cap Fund", "Mid Cap Fund", "Small Cap Fund", "Multi Cap Fund",
    "Flexi Cap Fund", "ELSS", "Focused Fund", "Dividend Yield Fund", "Value Fund", "Contra Fund",
    "Sectoral/Thematic Fund", "Arbitrage Fund", "Aggressive Hybrid Fund", "Equity Savings Fund",
    "Index Fund - Equity", "Equity ETF",
}

# Statutory lock-in (years) by category.
STATUTORY_LOCK_IN_YEARS: dict[str, float] = {
    "ELSS": 3.0,
    "Retirement Fund": 5.0,
    "Children's Fund": 5.0,
}


def _first_match(text: str, rules: tuple[tuple[str, str], ...]) -> str | None:
    return next((name for kw, name in rules if kw in text), None)


def _split_header(raw: str) -> tuple[str, str]:
    """Returns (scheme_type, sub_category) in lower case from an AMFI header."""
    match = _HEADER_RE.match(raw or "")
    inner = match.group(1) if match else (raw or "")
    inner = re.sub(r"\s+", " ", inner.replace("’", "'")).strip()
    head, _, tail = inner.partition(" - ")
    return head.lower(), (tail or head).lower()


def classify_category(raw_category: str) -> CategoryInfo:
    """Maps a raw AMFI section header onto a canonical SEBI category and group."""
    head, sub = _split_header(raw_category)
    text = f"{head} {sub}"

    if "index fund" in text:
        if "debt" in sub:
            return CategoryInfo("Index Fund - Debt", "INDEX")
        if "hybrid" in sub:
            return CategoryInfo("Index Fund - Hybrid", "INDEX")
        return CategoryInfo("Index Fund - Equity", "INDEX")
    if "exchange traded" in head or "etf" in sub:
        return CategoryInfo(_first_match(sub, _ETF_RULES) or "Other ETF", "ETF")
    if "fof" in text or "fund of funds" in text:
        overseas = "overseas" in text
        return CategoryInfo("FoF Overseas" if overseas else "FoF Domestic", "FOF")
    if "retirement" in text:
        return CategoryInfo("Retirement Fund", "SOLUTION")
    if "children" in text:
        return CategoryInfo("Children's Fund", "SOLUTION")
    if "life cycle" in text:
        return CategoryInfo("Life Cycle Fund", "SOLUTION")
    if "hybrid" in head:
        return CategoryInfo(_first_match(sub, _HYBRID_RULES) or "Other Hybrid Fund", "HYBRID")
    if "debt" in head or "income" in head or head == "gilt":
        return CategoryInfo(_first_match(sub, _DEBT_RULES) or "Other Debt Fund", "DEBT")
    if "equity" in head or head in {"growth", "elss"}:
        return CategoryInfo(_first_match(sub, _EQUITY_RULES) or "Other Equity Fund", "EQUITY")
    return CategoryInfo("Other Scheme", "OTHER")


# Listed non-equity ETFs: long term after 12 months (Finance (No. 2) Act 2024).
_LISTED_NON_EQUITY = {"Gold ETF", "Silver ETF", "Overseas ETF"}


def derive_tax_treatment(info: CategoryInfo) -> str | None:
    """
    EQUITY / DEBT_SLAB / OVERSEAS_FOF / LISTED_NON_EQUITY when unambiguous from the
    category, otherwise None (the treatment depends on what the fund holds).
    """
    if info.sebi_category in _EQUITY_TAXED:
        return "EQUITY"
    if info.category_group == "DEBT" or info.sebi_category in {"Index Fund - Debt", "Debt ETF"}:
        return "DEBT_SLAB"
    if info.sebi_category == "FoF Overseas":
        return "OVERSEAS_FOF"
    if info.sebi_category in _LISTED_NON_EQUITY:
        return "LISTED_NON_EQUITY"
    return None


def derive_lock_in_years(info: CategoryInfo) -> float | None:
    return STATUTORY_LOCK_IN_YEARS.get(info.sebi_category)
