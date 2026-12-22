"""
Turns NSE's Nifty Total Market constituents CSV (``Company Name, Industry, Symbol, Series,
ISIN Code``) into a ``security_master`` import file (``isin, security_name, sector``), with
``sector`` taken from ``Industry``.

Usage:
    python -m scripts.nse_security_master ind_niftytotalmarket_list.csv \\
        data/reference/security_master_nse.csv
"""

import csv
import io
import sys
from collections.abc import Iterable
from pathlib import Path

OUTPUT_COLUMNS = ("isin", "security_name", "sector")


def _canon(name: str) -> str:
    return " ".join(name.strip().lower().split())


def convert(records: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """security_master rows, one per ISIN (first wins); rows without an ISIN are skipped."""
    out: dict[str, dict[str, str]] = {}
    for raw in records:
        row = {_canon(k): (v or "").strip() for k, v in raw.items() if k}
        isin = row.get("isin code", "").upper()
        if not isin or isin in out:
            continue
        out[isin] = {
            "isin": isin,
            "security_name": row.get("company name", ""),
            "sector": row.get("industry", ""),
        }
    return list(out.values())


def convert_text(text: str) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(convert(csv.DictReader(io.StringIO(text))))
    return buf.getvalue()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    source, target = Path(argv[0]), Path(argv[1])
    result = convert_text(source.read_text(encoding="utf-8-sig"))
    target.write_text(result, encoding="utf-8")
    print(f"Wrote {result.count(chr(10)) - 1} securities to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
