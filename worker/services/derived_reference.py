"""
Derives reference data from what the pipeline already stores, so analytics work before (and
alongside) official imports. All rows are labelled ``DERIVED_*``; imported data always takes
precedence and is never overwritten.

* index-fund proxies for every index in ``domain.benchmarks.BENCHMARK_LABELS``
* risk-free rate from the longest-running liquid fund
* factor returns (market, size, value, momentum, quality, low-vol) from index proxies
* benchmark constituents from proxy index funds' monthly portfolios
* Nifty LargeMidcap 250 constituents as 50 % Nifty 100 + 50 % Nifty Midcap 150 (fallback)
* SEBI market-cap classes from Nifty 100 / Midcap 150 / Smallcap 250 membership
"""

from collections import defaultdict

from calculators.derived_reference import (
    CapIndexSets,
    blend_constituents,
    constituents_from_holdings,
    factor_spreads,
    market_cap_classes,
    risk_free_from_liquid_nav,
)
from core.logging import get_logger
from domain.benchmarks import (
    BENCHMARK_LABELS,
    INDEX_CONSTITUENT_COUNTS,
    PROXY_BENCHMARKS,
    choose_proxy_funds,
)
from domain.factors import FACTOR_SPECS, LARGE_CAP_INDICES, MID_CAP_INDICES, SMALL_CAP_INDICES
from repositories.benchmark_repo import delete_benchmark_history, upsert_benchmark
from repositories.derived_repo import (
    choose_liquid_fund,
    copy_proxy_history,
    get_benchmark_sources,
    has_constituents_other_than,
    held_domestic_equity_isins,
    imported_factor_codes,
    latest_constituent_members,
    latest_constituents,
    latest_proxy_fund_holdings,
    list_index_fund_candidates,
    load_index_monthly_returns,
    load_monthly_risk_free_pct,
    replace_blend_constituents,
    replace_derived_constituents,
    write_derived_cap_classes,
    write_derived_factor_returns,
    write_derived_risk_free,
)
from repositories.nav_repo import get_nav_series

logger = get_logger(__name__)

SOURCE_RISK_FREE = "DERIVED_LIQUID_FUND"
SOURCE_FACTORS = "DERIVED_INDEX_PROXY"
SOURCE_CONSTITUENTS = "DERIVED_PROXY_HOLDINGS"
SOURCE_CAP_CLASS = "DERIVED_INDEX_MEMBERSHIP"
SOURCE_BLEND = "DERIVED_BLEND"

# Indices whose company list can be built from others when no real list exists:
# code -> ((share, leg index code), ...). Nifty LargeMidcap 250 = 50 % Nifty 100 +
# 50 % Nifty Midcap 150.
BLENDED_INDICES: dict[str, tuple[tuple[float, str], ...]] = {
    "NIFTY_LARGEMIDCAP250_TRI": ((50.0, "NIFTY100_TRI"), (50.0, "NIFTY_MIDCAP150_TRI")),
}


def ensure_index_proxies() -> int:
    """
    Creates a proxy benchmark (with full history copied from the fund's stored NAVs) for each
    labelled index that has no benchmark yet, and re-selects automatically chosen proxies
    whose fund is no longer an eligible active Direct Growth index fund (e.g. reclassified
    as IDCW, or wound up). Pinned proxies and official series are left untouched.
    Returns the number of proxies created or replaced.
    """
    existing = get_benchmark_sources()
    candidates = list_index_fund_candidates()
    eligible = {c.scheme_code for c in candidates}
    pinned = {p.code for p in PROXY_BENCHMARKS}
    stale = {
        code for code, row in existing.items()
        if code in BENCHMARK_LABELS and code not in pinned and row["source"] == "PROXY_FUND"
        and row["proxy_scheme_code"] not in eligible
    }
    wanted = {code for code in BENCHMARK_LABELS if code not in existing} | stale
    if not wanted:
        return 0
    created = 0
    for code, fund in sorted(choose_proxy_funds(candidates, wanted).items()):
        if code in stale:
            delete_benchmark_history(int(existing[code]["benchmark_id"]))
            logger.info("Replacing proxy for %s (scheme %s no longer eligible).",
                        code, existing[code]["proxy_scheme_code"])
        bench_id = upsert_benchmark(
            f"{BENCHMARK_LABELS[code]} (Proxy)", code, source="PROXY_FUND",
            proxy_scheme_code=fund.scheme_code, asset_class="EQUITY",
        )
        rows = copy_proxy_history(bench_id, fund.scheme_code)
        logger.info("Proxy benchmark %s <- scheme %d (%s, from %s): %d points.",
                    code, fund.scheme_code, fund.scheme_name, fund.first_nav_date, rows)
        created += 1
    return created


def derive_risk_free_rates() -> int:
    """Month-end risk-free rates from a liquid fund's 91-day yield (imports win)."""
    scheme = choose_liquid_fund()
    if scheme is None:
        return 0
    rows = risk_free_from_liquid_nav(get_nav_series(scheme))
    written = write_derived_risk_free(rows, f"{SOURCE_RISK_FREE}:{scheme}")
    logger.info("Derived risk-free rates: %d month ends from liquid fund %d.", written, scheme)
    return written


def derive_factor_returns() -> int:
    """Monthly factor spreads from index proxies for factors that were not imported."""
    specs = [s for s in FACTOR_SPECS if s.code not in imported_factor_codes()]
    index_returns = load_index_monthly_returns()
    if not specs or index_returns.empty:
        return 0
    factors = factor_spreads(index_returns, load_monthly_risk_free_pct(), specs)
    written = write_derived_factor_returns(factors, SOURCE_FACTORS)
    logger.info("Derived factor returns: %s (%d rows).", ", ".join(factors.columns), written)
    return written


def derive_benchmark_constituents() -> int:
    """
    Constituents of proxy-served indices from their proxy fund's latest disclosure. A partial
    or sampled disclosure yields no snapshot (and removes a previously derived one).
    """
    snapshots: dict[tuple[int, str, object], list[dict]] = defaultdict(list)
    for row in latest_proxy_fund_holdings():
        snapshots[(row["benchmark_id"], row["code"], row["as_of_date"])].append(row)
    written = 0
    derived_indices = 0
    for (bench_id, code, as_of), holdings in snapshots.items():
        rows = constituents_from_holdings(holdings, INDEX_CONSTITUENT_COUNTS.get(code))
        if not rows:
            logger.info("%s @ %s: proxy disclosure incomplete; no constituents derived.",
                        code, as_of)
        written += replace_derived_constituents(bench_id, as_of, rows, SOURCE_CONSTITUENTS)
        derived_indices += bool(rows)
    if written:
        logger.info("Derived benchmark constituents: %d rows for %d indices.",
                    written, derived_indices)
    return written


def derive_blended_constituents() -> int:
    """
    Company lists of ``BLENDED_INDICES`` built from their legs' latest lists, only while the
    index has no real list (official import or its own index fund's holdings), which always
    wins. Dated at the older leg's date. Stale blends are removed.
    """
    benchmarks = get_benchmark_sources()
    written = 0
    for code, legs in BLENDED_INDICES.items():
        if code not in benchmarks:
            continue
        bench_id = int(benchmarks[code]["benchmark_id"])
        if has_constituents_other_than(bench_id, SOURCE_BLEND):
            replace_blend_constituents(bench_id, None, [], SOURCE_BLEND)
            continue
        dates, leg_rows = [], []
        for share, leg_code in legs:
            as_of, rows = (latest_constituents(int(benchmarks[leg_code]["benchmark_id"]))
                           if leg_code in benchmarks else (None, []))
            dates.append(as_of)
            leg_rows.append((share, rows))
        blend = blend_constituents(leg_rows) if all(dates) else []
        as_of = min(dates) if blend else None
        n = replace_blend_constituents(bench_id, as_of, blend, SOURCE_BLEND)
        if n:
            logger.info("%s @ %s: blended %d companies from %s.", code, as_of, n,
                        " + ".join(f"{share:g}% {leg}" for share, leg in legs))
        written += n
    return written


def derive_market_cap_classes() -> int:
    """SEBI cap classes from index membership (imported classes are kept)."""
    classes = market_cap_classes(
        latest_constituent_members(),
        CapIndexSets(LARGE_CAP_INDICES, MID_CAP_INDICES, SMALL_CAP_INDICES),
        held_domestic_equity_isins(),
    )
    written = write_derived_cap_classes(classes, SOURCE_CAP_CLASS)
    if written:
        logger.info("Derived market-cap classes for %d ISINs.", written)
    return written


def refresh_derived_security_data() -> dict[str, int]:
    """Constituents then cap classes (cap classes read the constituents)."""
    return {
        "derived_constituents": derive_benchmark_constituents(),
        "blended_constituents": derive_blended_constituents(),
        "derived_cap_classes": derive_market_cap_classes(),
    }
