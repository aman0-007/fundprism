"""Reference-data import: single files/URLs, drop folder and configured feeds."""

import json
from pathlib import Path

from core import get_logger, get_settings
from ingest.reference_data import (
    DATASETS,
    ReferenceDataError,
    content_hash,
    decode_records,
    parse_records,
    read_source,
)
from repositories.reference_repo import WRITERS, already_imported, record_import
from services.benchmark_mapping import apply_benchmark_mappings

logger = get_logger(__name__)

# Imports of these datasets can change scheme -> benchmark mappings.
MAPPING_DATASETS = frozenset({"benchmark_tri", "fund_profile"})

_SUFFIXES = {".csv", ".json"}


def import_dataset(dataset: str, uri: str, source: str | None = None, force: bool = False) -> int:
    """Imports one file/URL into ``dataset``. Returns rows written (0 if already imported)."""
    if dataset not in DATASETS:
        raise ReferenceDataError(f"Unknown dataset '{dataset}'. Known: {', '.join(DATASETS)}")

    content = read_source(uri)
    digest = content_hash(content)
    if not force and already_imported(dataset, digest):
        logger.info("%s: %s already imported (same content); skipping.", dataset, uri)
        return 0

    batch = parse_records(dataset, decode_records(content, uri))
    for err in batch.errors[:20]:
        logger.warning("%s: %s", dataset, err)
    label = (source or Path(uri).name or uri)[:60]
    written = WRITERS[dataset](batch.rows, label)
    record_import(dataset, uri, digest, written)
    logger.info("%s: imported %d/%d rows from %s (%d invalid).",
                dataset, written, batch.total, uri, len(batch.errors))
    return written


def _drop_folder_files(root: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    if not root.is_dir():
        return found
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _SUFFIXES:
            continue
        rel = path.relative_to(root)
        candidates = [rel.parts[0]] if len(rel.parts) > 1 else []
        candidates.append(path.stem.lower())
        dataset = next(
            (d for d in DATASETS for c in candidates if c == d or c.startswith(f"{d}_")), None
        )
        if dataset:
            found.append((dataset, path))
    return found


def _configured_feeds(raw: str) -> list[tuple[str, str]]:
    if not raw.strip():
        return []
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("REFERENCE_FEEDS is not valid JSON: %s", exc)
        return []
    feeds: list[tuple[str, str]] = []
    for dataset, urls in mapping.items():
        for url in [urls] if isinstance(urls, str) else urls:
            feeds.append((dataset, url))
    return feeds


def sync_reference_data() -> dict[str, int]:
    """Imports every new file in the drop folder and every configured feed URL."""
    settings = get_settings()
    sources: list[tuple[str, str]] = [
        (d, str(p)) for d, p in _drop_folder_files(Path(settings.reference_data_dir))
    ]
    sources += _configured_feeds(settings.reference_feeds)

    totals: dict[str, int] = {}
    for dataset, uri in sources:
        try:
            written = import_dataset(dataset, uri)
        except Exception as exc:  # one bad file must not block the others
            logger.error("%s: import of %s failed: %s", dataset, uri, exc)
            continue
        if written:
            totals[dataset] = totals.get(dataset, 0) + written

    if MAPPING_DATASETS & totals.keys():
        apply_benchmark_mappings()
    return totals
