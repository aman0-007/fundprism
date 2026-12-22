"""
Imports reference datasets (official index TRI, constituents, security master, valuations,
factsheet facts, managers, scheme profiles, risk-free rates, factor returns).

Usage:
    python -m jobs.import_reference_data --list
    python -m jobs.import_reference_data <dataset> <path-or-url> [--source NAME] [--force]
    python -m jobs.import_reference_data --sync      # drop folder + REFERENCE_FEEDS

Drop-folder convention (``REFERENCE_DATA_DIR``, default ``worker/data/reference``):
files named ``<dataset>*.csv|json`` or placed in a ``<dataset>/`` sub-folder. Each distinct
file content is imported once (tracked in ``reference_imports``).
"""

import argparse
import sys

from core import close_pool
from core.cache import clear_api_cache
from core.job_tracking import track_job
from ingest.reference_data import DATASETS
from services.benchmark_mapping import apply_benchmark_mappings
from services.reference_import import MAPPING_DATASETS, import_dataset, sync_reference_data


def _print_catalog() -> None:
    for spec in DATASETS.values():
        print(f"\n{spec.name}: {spec.description}")
        for f in spec.fields:
            flags = "required" if f.required else "optional"
            alias = f" (aliases: {', '.join(f.aliases)})" if f.aliases else ""
            print(f"  - {f.name:<24} {f.kind:<6} {flags}{alias}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", nargs="?", choices=sorted(DATASETS))
    parser.add_argument("uri", nargs="?", help="Local path or http(s) URL (CSV or JSON)")
    parser.add_argument("--source", help="Provenance label stored with the rows")
    parser.add_argument("--force", action="store_true", help="Re-import identical content")
    parser.add_argument("--sync", action="store_true", help="Import drop folder + feeds")
    parser.add_argument("--list", action="store_true", help="Show dataset schemas")
    args = parser.parse_args(argv)

    if args.list:
        _print_catalog()
        return 0

    with track_job("import_reference_data") as run:
        if args.sync:
            run.record("imported", sync_reference_data())
        elif args.dataset and args.uri:
            written = import_dataset(args.dataset, args.uri, args.source, args.force)
            if written and args.dataset in MAPPING_DATASETS:
                apply_benchmark_mappings()
            run.record("imported", {args.dataset: written})
        else:
            parser.error("provide <dataset> <uri>, --sync or --list")
    clear_api_cache()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    finally:
        close_pool()
