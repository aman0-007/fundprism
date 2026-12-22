"""
Seeds the index-fund proxy benchmarks (full history from MFapi.in) and maps schemes.

Usage:
    python -m jobs.seed_benchmarks            # load proxy history + remap
    python -m jobs.seed_benchmarks --map-only # only re-evaluate scheme -> benchmark mapping

Official TRI series are loaded with ``python -m jobs.import_reference_data benchmark_tri``;
a proxy whose code receives an official TRI is upgraded in place and no longer refreshed
from the proxy fund.
"""

import sys

from core import close_pool, get_logger
from core.cache import clear_api_cache
from domain.benchmarks import PROXY_BENCHMARKS
from ingest.benchmark_client import fetch_benchmark_history
from repositories.benchmark_repo import (
    get_benchmark_source,
    upsert_benchmark,
    upsert_benchmark_history,
)
from services.benchmark_mapping import apply_benchmark_mappings

logger = get_logger("jobs.seed_benchmarks")


def run_seed_benchmarks() -> None:
    logger.info("=== Seeding Automated Proxy Benchmarks ===")
    for proxy in PROXY_BENCHMARKS:
        existing = get_benchmark_source(proxy.code)
        if existing and existing[1] != "PROXY_FUND":
            logger.info("%s already uses an official series; proxy skipped.", proxy.code)
            continue
        bench_id = upsert_benchmark(
            proxy.name, proxy.code, source="PROXY_FUND",
            proxy_scheme_code=proxy.proxy_scheme_code, asset_class="EQUITY",
        )
        rows = fetch_benchmark_history(bench_id, proxy.proxy_scheme_code)
        inserted = upsert_benchmark_history(rows)
        logger.info(
            "Seeded %s (id=%d, proxy=%d): %d rows.",
            proxy.code, bench_id, proxy.proxy_scheme_code, inserted,
        )

    mapped_total = apply_benchmark_mappings()
    logger.info("Total scheme benchmark assignments changed: %d.", mapped_total)


if __name__ == "__main__":
    try:
        if "--map-only" in sys.argv:
            mapped = apply_benchmark_mappings()
            logger.info("Benchmark remap complete: %d assignments updated.", mapped)
        else:
            run_seed_benchmarks()
        clear_api_cache()
    finally:
        close_pool()
