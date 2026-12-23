"""
Writes the latest official riskometer of open-ended equity and hybrid schemes to a
``fund_profile`` import file (``scheme_code, riskometer``), read from AMFI's Fund Performance
page (https://www.amfiindia.com/otherdata/fund-performance). AMFI lists schemes by name, so
they are matched to scheme codes the same way as the TER disclosure.

Usage:
    python -m scripts.amfi_riskometer [target.csv]
"""

import csv
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from core import close_pool
from domain.scheme_names import SchemePlan, build_scheme_index, scheme_match_key
from ingest.reference_data import RISKOMETER_LEVELS
from repositories.disclosure_repo import funds_for_name_matching

URL = "https://www.amfiindia.com/gateway/pollingsebi/api/amfi/fundperformance"
HEADERS = {
    "Accept": "application/json",
    "Origin": "https://www.amfiindia.com",
    "Referer": "https://www.amfiindia.com/otherdata/fund-performance",
    "User-Agent": "Mozilla/5.0",
}
# AMFI's ids: category -> sub-categories.
SUB_CATEGORIES = {1: range(1, 13), 3: (30, 31, 32, 33, 34, 35, 40)}
DAYS_BACK = 10
DEFAULT_TARGET = "data/reference/fund_profile_amfi_riskometer.csv"
# "(erstwhile Value Discovery Fund)", also with brackets inside.
FORMER_NAME = re.compile(
    r"\((?=[^)]*(?:erstwhile|formerly|earlier|previously|known as))[^()]*(?:\([^()]*\)[^()]*)*\)?",
    re.IGNORECASE,
)


def loose_name(name: str) -> str:
    """
    Same text for "Large & Midcap Fund" and "Large and Mid Cap Fund (Formerly ...)": without
    former names, spaces, "and" and "fund". Used only when the exact name is not found.
    """
    words = scheme_match_key(FORMER_NAME.sub(" ", name)).split()
    return "".join(w for w in words if w not in ("and", "fund"))


def fetch(client: httpx.Client, category: int, sub_category: int, day: date) -> list[dict]:
    body = {"maturityType": 1, "category": category, "subCategory": sub_category, "mfid": 0,
            "reportDate": day.strftime("%d-%b-%Y")}
    for attempt in range(3):
        try:
            resp = client.post(URL, json=body)
            resp.raise_for_status()
            return resp.json().get("data") or []
        except (httpx.HTTPError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def latest_day(client: httpx.Client, today: date) -> date:
    """The latest day AMFI has figures for, checked on large cap funds."""
    for back in range(1, DAYS_BACK + 1):
        day = today - timedelta(days=back)
        if day.weekday() < 5 and fetch(client, 1, 1, day):
            return day
    raise RuntimeError(f"AMFI has no fund performance for the last {DAYS_BACK} days")


def to_rows(
    records: list[dict[str, Any]],
    index: dict[str, list[SchemePlan]],
    loose_index: dict[str, list[SchemePlan]],
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """(rows, names not in our funds, names with no usable level)."""
    rows: dict[int, dict[str, Any]] = {}
    unmatched, no_level = [], []
    for rec in records:
        name = str(rec.get("schemeName") or "").strip()
        level = " ".join(str(rec.get("riskometerScheme") or "").upper().split())
        if level not in RISKOMETER_LEVELS:
            no_level.append(f"{name} ({level or 'empty'})")
            continue
        plans = index.get(scheme_match_key(name)) or loose_index.get(loose_name(name))
        if not plans:
            unmatched.append(name)
            continue
        for plan in plans:
            rows[plan.scheme_code] = {"scheme_code": plan.scheme_code, "riskometer": level}
    return [rows[code] for code in sorted(rows)], unmatched, no_level


def main(argv: list[str]) -> int:
    target = Path(argv[0] if argv else DEFAULT_TARGET)
    records: list[dict] = []
    with httpx.Client(headers=HEADERS, timeout=60.0, follow_redirects=True) as client:
        day = latest_day(client, date.today())
        for category, sub_categories in SUB_CATEGORIES.items():
            for sub in sub_categories:
                records += fetch(client, category, sub, day)
                time.sleep(0.3)
    funds = funds_for_name_matching()
    loose = [{**f, "scheme_name": loose_name(str(f["scheme_name"]))} for f in funds]
    rows, unmatched, no_level = to_rows(
        records, build_scheme_index(funds), build_scheme_index(loose)
    )
    if not rows:
        first = records[0] if records else None
        print(f"Nothing matched, so no file was written. First record: {first}", file=sys.stderr)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=("scheme_code", "riskometer"))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{day}: {len(records)} schemes from AMFI, {len(rows)} plans written to {target}")
    if unmatched:
        print(f"{len(unmatched)} names not in our funds: {'; '.join(unmatched)}")
    if no_level:
        print(f"{len(no_level)} without a level: {'; '.join(no_level)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    finally:
        close_pool()
