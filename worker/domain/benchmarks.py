"""
Benchmark catalog and scheme -> benchmark mapping rules.

Benchmarks are identified by a stable ``code``. Official TRI series loaded through the
``benchmark_tri`` reference dataset must use these codes so that the category rules below
can pick them up. When an official TRI is loaded for a code that is currently served by an
index-fund proxy (e.g. ``NIFTY50_TRI``), the proxy history is replaced by the TRI.

Mapping precedence for each active scheme:
1. ``OFFICIAL``      - benchmark named in the scheme's profile (SID), if loaded
2. ``PASSIVE_RULE``  - index funds / ETFs matched by the index named in the scheme name
3. ``CATEGORY_RULE`` - first *available* benchmark in the SEBI-category preference list
"""

import re
from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class ProxyBenchmark:
    code: str
    name: str
    proxy_scheme_code: int


@dataclass(frozen=True)
class PassiveRule:
    code: str
    pattern: re.Pattern[str]
    excludes: tuple[str, ...] = field(default_factory=tuple)

    def matches(self, scheme_name: str) -> bool:
        lower = scheme_name.lower()
        return bool(self.pattern.search(lower)) and not any(x in lower for x in self.excludes)


# Index-fund NAV proxies pinned to a specific fund (history since 2013). Further proxies are
# discovered automatically (``choose_proxy_funds``) for every index in ``BENCHMARK_LABELS``.
PROXY_BENCHMARKS: tuple[ProxyBenchmark, ...] = (
    ProxyBenchmark("NIFTY50_TRI", "Nifty 50 TRI (Proxy)", 120716),
    ProxyBenchmark("NIFTY_MIDCAP150_TRI", "Nifty Midcap 150 TRI (Proxy)", 147622),
    ProxyBenchmark("NIFTY_SMALLCAP250_TRI", "Nifty Smallcap 250 TRI (Proxy)", 147623),
)

_BROAD_EQUITY = ("NIFTY500_TRI", "NIFTY50_TRI")

# SEBI category -> benchmark codes in order of preference (first one with data wins).
CATEGORY_BENCHMARKS: dict[str, tuple[str, ...]] = {
    "Large Cap Fund": ("NIFTY100_TRI", "NIFTY50_TRI"),
    "Large & Mid Cap Fund": ("NIFTY_LARGEMIDCAP250_TRI",),
    "Mid Cap Fund": ("NIFTY_MIDCAP150_TRI",),
    "Small Cap Fund": ("NIFTY_SMALLCAP250_TRI",),
    "Multi Cap Fund": ("NIFTY500_MULTICAP_502525_TRI", *_BROAD_EQUITY),
    "Flexi Cap Fund": _BROAD_EQUITY,
    "ELSS": _BROAD_EQUITY,
    "Focused Fund": _BROAD_EQUITY,
    "Value Fund": _BROAD_EQUITY,
    "Contra Fund": _BROAD_EQUITY,
    "Dividend Yield Fund": ("NIFTY500_TRI",),
    "Aggressive Hybrid Fund": ("CRISIL_HYBRID_35_65_AGGRESSIVE_TRI",),
    "Balanced Hybrid Fund": ("CRISIL_HYBRID_50_50_MODERATE_TRI",),
    "Conservative Hybrid Fund": ("CRISIL_HYBRID_85_15_CONSERVATIVE_TRI",),
    "Dynamic Asset Allocation / Balanced Advantage Fund": ("CRISIL_HYBRID_50_50_MODERATE_TRI",),
    "Equity Savings Fund": ("NIFTY_EQUITY_SAVINGS_TRI",),
    "Arbitrage Fund": ("NIFTY50_ARBITRAGE_TRI",),
    "Overnight Fund": ("CRISIL_LIQUID_OVERNIGHT_TRI",),
    "Liquid Fund": ("CRISIL_LIQUID_DEBT_TRI",),
    "Money Market Fund": ("CRISIL_MONEY_MARKET_TRI",),
    "Ultra Short Duration Fund": ("CRISIL_ULTRA_SHORT_DURATION_TRI",),
    "Low Duration Fund": ("CRISIL_LOW_DURATION_TRI",),
    "Short Duration Fund": ("CRISIL_SHORT_DURATION_TRI",),
    "Medium Duration Fund": ("CRISIL_MEDIUM_DURATION_TRI",),
    "Medium to Long Duration Fund": ("CRISIL_MEDIUM_TO_LONG_DURATION_TRI",),
    "Long Duration Fund": ("CRISIL_LONG_DURATION_TRI",),
    "Dynamic Bond Fund": ("CRISIL_DYNAMIC_BOND_TRI",),
    "Corporate Bond Fund": ("CRISIL_CORPORATE_BOND_TRI",),
    "Credit Risk Fund": ("CRISIL_CREDIT_RISK_TRI",),
    "Banking and PSU Fund": ("CRISIL_BANKING_PSU_TRI",),
    "Gilt Fund": ("CRISIL_DYNAMIC_GILT_TRI",),
    "Gilt Fund with 10 year Constant Duration": ("CRISIL_10Y_GILT_TRI",),
}

_FACTOR_EXCLUDES = ("momentum", "quality", "value", "alpha", "low vol", "equal weight")
_NOT_PURE_EQUITY = ("g-sec", "gsec", "70:30", "sdl", "bond")

PASSIVE_RULES: tuple[PassiveRule, ...] = (
    PassiveRule(
        "NIFTY50_TRI",
        re.compile(r"nifty\s*50\b"),
        (
            "equal weight", "value 20", "value", "momentum", "quality", "alpha", "low vol",
            "next 50", "dividend", "shariah", "gilt", "sdl", "bond", "hybrid", "arbitrage",
            "usd", "growth sectors",
        ),
    ),
    PassiveRule("NIFTY_NEXT50_TRI", re.compile(r"nifty\s*next\s*50\b"), _FACTOR_EXCLUDES),
    PassiveRule("NIFTY100_TRI", re.compile(r"nifty\s*100\b"), _FACTOR_EXCLUDES),
    PassiveRule("NIFTY500_TRI", re.compile(r"nifty\s*500\b"), (*_FACTOR_EXCLUDES, "multicap")),
    PassiveRule("NIFTY_MIDCAP150_TRI", re.compile(r"nifty\s*midcap\s*150\b"), _FACTOR_EXCLUDES),
    PassiveRule(
        "NIFTY_SMALLCAP250_TRI", re.compile(r"nifty\s*smallcap\s*250\b"), _FACTOR_EXCLUDES
    ),
    PassiveRule("SENSEX_TRI", re.compile(r"\bsensex\b"), ("next 30", "next 50")),
    PassiveRule(
        "NIFTY_LARGEMIDCAP250_TRI",
        re.compile(r"nifty\s*large\s*midcap\s*250\b"),
        (*_FACTOR_EXCLUDES, *_NOT_PURE_EQUITY),
    ),
    PassiveRule("NIFTY500_MULTICAP_502525_TRI", re.compile(r"multicap\s*50\s*:\s*25\s*:\s*25")),
    PassiveRule("NIFTY200_MOMENTUM30_TRI", re.compile(r"nifty\s*200\s*momentum\s*30\b")),
    PassiveRule("NIFTY500_VALUE50_TRI", re.compile(r"nifty\s*500\s*value\s*50\b")),
    PassiveRule(
        "NIFTY100_LOWVOL30_TRI", re.compile(r"nifty\s*100\s*low\s*volatility\s*30\b")
    ),
    PassiveRule("NIFTY100_QUALITY30_TRI", re.compile(r"nifty\s*100\s*quality\s*30\b")),
)

# Display names of the indices that can be served by an automatically chosen proxy fund.
BENCHMARK_LABELS: dict[str, str] = {
    "NIFTY50_TRI": "Nifty 50 TRI",
    "NIFTY_NEXT50_TRI": "Nifty Next 50 TRI",
    "NIFTY100_TRI": "Nifty 100 TRI",
    "NIFTY500_TRI": "Nifty 500 TRI",
    "NIFTY_MIDCAP150_TRI": "Nifty Midcap 150 TRI",
    "NIFTY_SMALLCAP250_TRI": "Nifty Smallcap 250 TRI",
    "SENSEX_TRI": "BSE Sensex TRI",
    "NIFTY_LARGEMIDCAP250_TRI": "Nifty LargeMidcap 250 TRI",
    "NIFTY500_MULTICAP_502525_TRI": "Nifty 500 Multicap 50:25:25 TRI",
    "NIFTY200_MOMENTUM30_TRI": "Nifty200 Momentum 30 TRI",
    "NIFTY500_VALUE50_TRI": "Nifty500 Value 50 TRI",
    "NIFTY100_LOWVOL30_TRI": "Nifty100 Low Volatility 30 TRI",
    "NIFTY100_QUALITY30_TRI": "Nifty100 Quality 30 TRI",
}

# Number of constituents of each index (used to reject partial or sampled portfolios when
# constituents are derived from an index fund's disclosure).
INDEX_CONSTITUENT_COUNTS: dict[str, int] = {
    "NIFTY50_TRI": 50, "NIFTY_NEXT50_TRI": 50, "NIFTY100_TRI": 100, "NIFTY500_TRI": 500,
    "NIFTY_MIDCAP150_TRI": 150, "NIFTY_SMALLCAP250_TRI": 250, "SENSEX_TRI": 30,
    "NIFTY_LARGEMIDCAP250_TRI": 250, "NIFTY500_MULTICAP_502525_TRI": 500,
    "NIFTY200_MOMENTUM30_TRI": 30, "NIFTY500_VALUE50_TRI": 50, "NIFTY100_LOWVOL30_TRI": 30,
    "NIFTY100_QUALITY30_TRI": 30,
}

# Proxy candidates need this much history to be considered.
MIN_PROXY_HISTORY_POINTS = 250

# A benchmark needs at least this many daily points before rules may select it.
MIN_BENCHMARK_POINTS = 250


@dataclass(frozen=True)
class SchemeForMapping:
    scheme_code: int
    scheme_name: str
    sebi_category: str | None
    is_passive: bool
    official_benchmark: str | None = None


@dataclass(frozen=True)
class ProxyCandidate:
    scheme_code: int
    scheme_name: str
    first_nav_date: date
    points: int


def choose_proxy_funds(
    candidates: list[ProxyCandidate], codes: set[str] | None = None
) -> dict[str, ProxyCandidate]:
    """
    Picks, per index code, the index fund that tracks it (``PASSIVE_RULES``) with the longest
    history (earliest first NAV, then most points). Only codes in ``codes`` (default: all
    labelled indices) are considered.
    """
    wanted = codes if codes is not None else set(BENCHMARK_LABELS)
    best: dict[str, ProxyCandidate] = {}
    for cand in candidates:
        if cand.points < MIN_PROXY_HISTORY_POINTS:
            continue
        rule = next((r for r in PASSIVE_RULES if r.matches(cand.scheme_name)), None)
        if rule is None or rule.code not in wanted:
            continue
        current = best.get(rule.code)
        key = (cand.first_nav_date, -cand.points, cand.scheme_code)
        if current is None or key < (current.first_nav_date, -current.points,
                                     current.scheme_code):
            best[rule.code] = cand
    return best


def resolve_benchmark(
    scheme: SchemeForMapping,
    available: dict[str, int],
    names_to_codes: dict[str, str],
) -> tuple[int, str] | None:
    """
    Returns (benchmark_id, source) for a scheme or None.
    ``available`` maps benchmark code -> id for benchmarks with enough history;
    ``names_to_codes`` maps lower-cased benchmark names and codes -> code.
    """
    if scheme.official_benchmark:
        code = names_to_codes.get(scheme.official_benchmark.strip().lower())
        if code in available:
            return available[code], "OFFICIAL"

    if scheme.is_passive:
        for rule in PASSIVE_RULES:
            if rule.code in available and rule.matches(scheme.scheme_name):
                return available[rule.code], "PASSIVE_RULE"

    for code in CATEGORY_BENCHMARKS.get(scheme.sebi_category or "", ()):
        if code in available:
            return available[code], "CATEGORY_RULE"
    return None
