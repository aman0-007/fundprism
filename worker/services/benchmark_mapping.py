from core.logging import get_logger
from domain.benchmarks import MIN_BENCHMARK_POINTS, resolve_benchmark
from repositories.benchmark_repo import (
    apply_benchmark_assignments,
    get_benchmarks_with_history,
    get_schemes_for_mapping,
)

logger = get_logger(__name__)

# Mappings created by rules (or by the pre-0003 ILIKE mapping, recorded as NULL source) may be
# replaced or cleared; nothing else is touched.
_RULE_SOURCES = {None, "CATEGORY_RULE", "PASSIVE_RULE", "OFFICIAL"}


def apply_benchmark_mappings() -> int:
    """
    Re-evaluates the benchmark of every active scheme (official SID benchmark, then passive
    index rules, then SEBI-category preferences) and writes only the changes.
    Returns the number of schemes whose mapping changed.
    """
    available, names = get_benchmarks_with_history(MIN_BENCHMARK_POINTS)
    changes: list[tuple[int, int | None, str | None]] = []

    for scheme, current_id, current_source in get_schemes_for_mapping():
        if current_source not in _RULE_SOURCES:
            continue
        resolved = resolve_benchmark(scheme, available, names)
        new_id, new_source = resolved if resolved else (None, None)
        if (new_id, new_source) != (current_id, current_source):
            changes.append((scheme.scheme_code, new_id, new_source))

    updated = apply_benchmark_assignments(changes)
    logger.info("Benchmark mapping: %d schemes updated (%d benchmarks usable).",
                updated, len(available))
    return updated
