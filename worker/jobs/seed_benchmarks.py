from core import close_pool, get_logger
from ingest.benchmark_client import fetch_benchmark_history
from repositories.benchmark_repo import (
    map_funds_to_benchmark,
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


def run_seed_benchmarks() -> None:
    logger.info("=== Seeding Automated Proxy Benchmarks ===")
    for name, ticker, proxy_code, patterns in BENCHMARK_PROXIES:
        bench_id = upsert_benchmark(name, ticker)
        rows = fetch_benchmark_history(bench_id, proxy_code)
        inserted = upsert_benchmark_history(rows)

        mapped_total = 0
        for pat in patterns:
            mapped_total += map_funds_to_benchmark(bench_id, pat)

        logger.info(
            "Seeded %s (id=%d, proxy=%d): %d rows | %d funds mapped.",
            ticker,
            bench_id,
            proxy_code,
            inserted,
            mapped_total,
        )


if __name__ == "__main__":
    try:
        run_seed_benchmarks()
    finally:
        close_pool()