import csv
from datetime import date, datetime
from pathlib import Path

from core.logging import get_logger

logger = get_logger(__name__)


def fetch_benchmark_history(
    benchmark_id: int,
    csv_path: str | Path,
) -> list[tuple[int, date, float]]:
    """
    Loads historical TRI benchmark closes from a CSV file (columns: Date, Close).
    Supports both YYYY-MM-DD and DD-MMM-YYYY date formats (standard NSE/Nifty TRI exports).
    """
    path = Path(csv_path)
    if not path.exists():
        logger.warning("Benchmark CSV not found at %s", path)
        return []

    rows: list[tuple[int, date, float]] = []
    with path.open("r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for item in reader:
            raw_date = (item.get("Date") or item.get("date") or "").strip()
            raw_close = (
                item.get("Close") or item.get("Total Returns Index") or item.get("close") or ""
            ).strip()

            if not raw_date or not raw_close:
                continue

            parsed_date: date | None = None
            for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
                try:
                    parsed_date = datetime.strptime(raw_date, fmt).date()
                    break
                except ValueError:
                    continue

            if parsed_date is None:
                continue

            try:
                close_val = float(raw_close.replace(",", ""))
                rows.append((benchmark_id, parsed_date, close_val))
            except ValueError:
                continue

    logger.info("Loaded %d benchmark rows for benchmark_id=%d.", len(rows), benchmark_id)
    return rows
