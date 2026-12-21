import sys

from core import close_pool, get_logger
from ingest.benchmark_client import fetch_benchmark_history
from repositories.benchmark_repo import (
    clear_mismapped_large_mid_cap,
    map_funds_to_benchmark,
    map_passive_funds_to_benchmark,
    upsert_benchmark,
    upsert_benchmark_history,
)

logger = get_logger("jobs.seed_benchmarks")

# (Display Name, Ticker, Proxy AMFI Scheme Code, Category ILIKE patterns)
BENCHMARK_PROXIES = [
    (
        "Nifty 50 TRI (Proxy)",
        "NIFTY50_TRI",
        120716,
        ["%Large Cap%", "%ELSS%", "%Flexi Cap%", "%Multi Cap%", "%Focused%", "%Value%", "%Contra%"],
    ),
    (
        "Nifty Midcap 150 TRI (Proxy)",
        "NIFTY_MIDCAP150_TRI",
        147622,
        ["%Mid Cap%"],
    ),
    (
        "Nifty Smallcap 250 TRI (Proxy)",
        "NIFTY_SMALLCAP250_TRI",
        147623,
        ["%Small Cap%"],
    ),
]

CATEGORY_EXCLUDES: dict[str, list[str]] = {
    "NIFTY_MIDCAP150_TRI": ["%Large & Mid%", "%Large and Mid%"],
}

PASSIVE_BENCHMARK_RULES: dict[str, tuple[str, list[str]]] = {
    "NIFTY50_TRI": (
        r"nifty\s*50\y",
        [
            "%Equal Weight%",
            "%Value 20%",
            "%Value%",
            "%Momentum%",
            "%Quality%",
            "%Alpha%",
            "%Low Vol%",
            "%Next 50%",
            "%Dividend%",
            "%Shariah%",
            "%Gilt%",
            "%SDL%",
            "%Bond%",
            "%Hybrid%",
            "%Arbitrage%",
            "%USD%",
            "%Growth Sectors%",
        ],
    ),
    "NIFTY_MIDCAP150_TRI": (
        r"nifty\s*midcap\s*150\y",
        ["%Momentum%", "%Quality%", "%Value%", "%Alpha%", "%Low Vol%", "%Equal Weight%"],
    ),
    "NIFTY_SMALLCAP250_TRI": (
        r"nifty\s*smallcap\s*250\y",
        ["%Momentum%", "%Quality%", "%Value%", "%Alpha%", "%Low Vol%", "%Equal Weight%"],
    ),
}


def apply_benchmark_mappings(only_unmapped: bool = False) -> int:
    """Applies active category and passive index-name mappings across all proxy benchmarks."""
    if not only_unmapped:
        cleared = clear_mismapped_large_mid_cap()
        if cleared:
            logger.info("Cleared %d mis-mapped Large & Mid Cap schemes.", cleared)

    total_mapped = 0
    for name, ticker, _, patterns in BENCHMARK_PROXIES:
        bench_id = upsert_benchmark(name, ticker)
        excludes = CATEGORY_EXCLUDES.get(ticker, [])
        for pat in patterns:
            total_mapped += map_funds_to_benchmark(
                bench_id,
                pat,
                exclude_patterns=excludes,
                only_unmapped=only_unmapped,
            )

        passive_rule = PASSIVE_BENCHMARK_RULES.get(ticker)
        if passive_rule:
            regex, passive_excludes = passive_rule
            total_mapped += map_passive_funds_to_benchmark(
                bench_id,
                regex,
                exclude_name_patterns=passive_excludes,
                only_unmapped=only_unmapped,
            )

    return total_mapped


def run_seed_benchmarks() -> None:
    logger.info("=== Seeding Automated Proxy Benchmarks ===")
    for name, ticker, proxy_code, _ in BENCHMARK_PROXIES:
        bench_id = upsert_benchmark(name, ticker)
        rows = fetch_benchmark_history(bench_id, proxy_code)
        inserted = upsert_benchmark_history(rows)
        logger.info(
            "Seeded %s (id=%d, proxy=%d): %d rows.",
            ticker,
            bench_id,
            proxy_code,
            inserted,
        )

    mapped_total = apply_benchmark_mappings(only_unmapped=False)
    logger.info("Total scheme benchmark assignments applied: %d.", mapped_total)


if __name__ == "__main__":
    try:
        if "--map-only" in sys.argv:
            mapped = apply_benchmark_mappings(only_unmapped=False)
            logger.info("Benchmark remap complete: %d assignments updated.", mapped)
        else:
            run_seed_benchmarks()
    finally:
        close_pool()