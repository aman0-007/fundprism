import hashlib
import re
from datetime import datetime
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import get_settings
from core.logging import get_logger
from validators.nav_validator import NavRecord

logger = get_logger(__name__)

_VARIANT_STRIP_RE = re.compile(
    r"\b(direct|regular|plan|growth|idcw|dividend|payout|reinvestment|option|bonus)\b",
    re.IGNORECASE,
)

def _normalize_category(raw: str) -> str:
    """Collapses AMFI plural/spacing inconsistencies into canonical category strings."""
    cleaned = re.sub(r"\s+", " ", raw.strip())
    return cleaned.replace("Schemes -", "Scheme -")

def _derive_parent_fund_id(amc_name: str, scheme_name: str) -> str:
    """Creates a stable deterministic ID grouping Direct/Regular/Growth/IDCW variants."""
    cleaned = _VARIANT_STRIP_RE.sub("", scheme_name)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    raw_key = f"{amc_name.lower().strip()}::{cleaned}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]


def _classify_scheme(
    scheme_name: str,
    category: str,
    plan_col: str = "",
    option_col: str = "",
) -> tuple[str, str, bool]:
    """Returns (plan_type, option_type, is_passive)."""
    plan_src = f"{plan_col} {scheme_name}".lower()
    opt_src = f"{option_col} {scheme_name}".lower()

    plan_type = "DIRECT" if "direct" in plan_src else "REGULAR"
    option_type = "IDCW" if ("idcw" in opt_src or "dividend" in opt_src) else "GROWTH"
    is_passive = any(
        kw in scheme_name.lower() or kw in category.lower()
        for kw in ("index fund", "etf", "nifty", "sensex", "bharat bond")
    )
    return plan_type, option_type, is_passive


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_amfi_daily_navs() -> tuple[list[dict[str, Any]], list[NavRecord]]:
    """
    Downloads AMFI NAVAll.txt and returns (fund_metadata_list, nav_records_list).
    Supports both the 8-column format (with Plan & Option columns) and legacy 6-column format.
    """
    url = get_settings().amfi_nav_url
    logger.info("Fetching daily AMFI NAVs from %s", url)

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        lines = resp.text.splitlines()

    funds: list[dict[str, Any]] = []
    nav_records: list[NavRecord] = []

    current_category = "Uncategorized"
    current_amc = "Unknown AMC"

    for line in lines:
        line = line.strip()
        if not line or line.startswith("Scheme Code;"):
            continue

        if ";" not in line:
            if line.startswith("Open Ended Schemes") or line.startswith("Close Ended Schemes"):
                current_category = _normalize_category(line)
            else:
                current_amc = line
            continue

        parts = [p.strip() for p in line.split(";")]
        if len(parts) >= 8:
            (
                scheme_code_str,
                isin_growth,
                isin_reinv,
                scheme_name,
                plan_col,
                option_col,
                nav_str,
                date_str,
            ) = parts[:8]
        elif len(parts) >= 6:
            scheme_code_str, isin_growth, isin_reinv, scheme_name, nav_str, date_str = parts[:6]
            plan_col, option_col = "", ""
        else:
            continue

        try:
            scheme_code = int(scheme_code_str)
            nav_val = float(nav_str)
            nav_date = datetime.strptime(date_str, "%d-%b-%Y").date()
        except ValueError:
            continue

        plan_type, option_type, is_passive = _classify_scheme(
            scheme_name, current_category, plan_col, option_col
        )
        parent_fund_id = _derive_parent_fund_id(current_amc, scheme_name)

        # Keep full display name clean if AMFI moved Plan/Option out of Scheme Name
        full_name = (
            f"{scheme_name} - {plan_col} - {option_col}"
            if plan_col and option_col
            else scheme_name
        )

        funds.append(
            {
                "scheme_code": scheme_code,
                "parent_fund_id": parent_fund_id,
                "isin_growth": isin_growth if isin_growth and isin_growth != "-" else None,
                "isin_reinvestment": isin_reinv if isin_reinv and isin_reinv != "-" else None,
                "scheme_name": full_name,
                "amc_name": current_amc,
                "category": current_category,
                "plan_type": plan_type,
                "option_type": option_type,
                "is_passive": is_passive,
                "is_active": not current_category.startswith("Close Ended"),
            }
        )
        nav_records.append(NavRecord(scheme_code=scheme_code, nav_date=nav_date, nav=nav_val))

    logger.info("Parsed %d funds and %d NAV records from AMFI.", len(funds), len(nav_records))
    return funds, nav_records

