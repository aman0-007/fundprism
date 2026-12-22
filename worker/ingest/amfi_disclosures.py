"""
AMFI statutory disclosures published on amfiindia.com:

* **Scheme-wise average AUM (AAUM)**, quarterly since Apr-Jun 2010, one row per plan/option
  keyed by AMFI scheme code. Values are published in INR lakh; they are returned in crore.
* **Total expense ratio (TER)**, published daily per scheme (Regular and Direct side by side,
  keyed by scheme name). One Excel download per month; reduced here to the last published
  value of the month.

Parsing is kept in pure functions (``parse_*``) so it can be tested without the network.
"""

import io
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import httpx
import pandas as pd
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)

_LAKH_PER_CRORE = 100.0
_AAUM_FUNDWISE = "/api/average-aum-fundwise"
_AAUM_SCHEMEWISE = "/api/average-aum-schemewise"
_TER_DATA = "/api/populate-te-rdata-revised"
_AAUM_KEY_EXCL_FOF = "ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas"
_AAUM_KEY_FOF = "FundOfFundsDomestic"

_MONTHS = {
    m: i for i, m in enumerate(
        ("january", "february", "march", "april", "may", "june", "july", "august",
         "september", "october", "november", "december"),
        start=1,
    )
}
_QUARTER_LABEL = re.compile(r"^\s*([A-Za-z]+)\s*-\s*([A-Za-z]+)\s+(\d{4})\s*$")

# TER workbook columns. "Total TER" is stable across AMFI's format revisions; the base column
# was "Base TER" until SEBI's 2026 regulations and "Base Expense Ratio (BER)" after.
_TER_NAME = "Scheme Name"
_TER_DATE = "TER Date"
_TER_TOTAL = {"REGULAR": "Regular Plan - Total TER (%)", "DIRECT": "Direct Plan - Total TER (%)"}
_TER_BASE_PREFIX = {"REGULAR": "Regular Plan - Base", "DIRECT": "Direct Plan - Base"}


@dataclass(frozen=True)
class AaumPeriod:
    fy_id: int
    period_id: int
    label: str
    start: date
    end: date


@dataclass(frozen=True)
class TerRecord:
    """Last TER published in a month for one scheme (all values in %)."""

    scheme_name: str
    ter_date: date
    total_pct: dict[str, float]  # plan_type -> total TER
    base_pct: dict[str, float]   # plan_type -> base expense ratio


# --- Pure parsing -------------------------------------------------------------------------

def _month_end(year: int, month: int) -> date:
    first_next = date(year + (month == 12), month % 12 + 1, 1)
    return first_next - timedelta(days=1)


def parse_quarter_label(label: str) -> tuple[date, date] | None:
    """'April - June 2026' -> (2026-04-01, 2026-06-30). None when the label is not a range."""
    match = _QUARTER_LABEL.match(label or "")
    if not match:
        return None
    start_m = _MONTHS.get(match.group(1).lower())
    end_m = _MONTHS.get(match.group(2).lower())
    if start_m is None or end_m is None:
        return None
    end_year = int(match.group(3))
    start_year = end_year - 1 if start_m > end_m else end_year
    return date(start_year, start_m, 1), _month_end(end_year, end_m)


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def parse_aaum_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Scheme-wise AAUM response -> [{scheme_code, aaum_cr, fof_domestic_cr}] in INR crore.
    The total AAUM is the sum of the two published parts (excluding / from domestic FoFs).
    """
    rows: dict[int, dict[str, Any]] = {}
    for group in payload.get("data") or []:
        for scheme in group.get("schemes") or []:
            code = scheme.get("AMFI_Code")
            values = scheme.get("AverageAumForTheMonth") or {}
            excl = _number(values.get(_AAUM_KEY_EXCL_FOF))
            fof = _number(values.get(_AAUM_KEY_FOF)) or 0.0
            if not code or excl is None:
                continue
            rows[int(code)] = {
                "scheme_code": int(code),
                "aaum_cr": round((excl + fof) / _LAKH_PER_CRORE, 2),
                "fof_domestic_cr": round(fof / _LAKH_PER_CRORE, 2),
            }
    return list(rows.values())


def _base_column(columns: list[str], plan: str) -> str | None:
    return next((c for c in columns if c.startswith(_TER_BASE_PREFIX[plan])), None)


def parse_ter_frame(frame: pd.DataFrame) -> list[TerRecord]:
    """One TER workbook (daily rows) -> the last published row per scheme."""
    frame = frame.rename(columns=lambda c: str(c).strip())
    if _TER_NAME not in frame.columns or _TER_DATE not in frame.columns:
        raise ValueError("Unexpected AMFI TER layout: scheme name / TER date columns missing")
    frame = frame.dropna(subset=[_TER_NAME])
    frame = frame.assign(**{_TER_DATE: pd.to_datetime(frame[_TER_DATE], errors="coerce")})
    frame = frame.dropna(subset=[_TER_DATE]).sort_values(_TER_DATE)
    latest = frame.groupby(_TER_NAME, sort=False).tail(1)

    columns = list(frame.columns)
    base_cols = {plan: _base_column(columns, plan) for plan in _TER_TOTAL}
    records: list[TerRecord] = []
    for _, row in latest.iterrows():
        total = {p: v for p, c in _TER_TOTAL.items()
                 if c in row and (v := _number(row[c])) is not None and v > 0}
        if not total:
            continue
        base = {p: v for p, c in base_cols.items()
                if c and p in total and (v := _number(row[c])) is not None}
        records.append(TerRecord(
            scheme_name=str(row[_TER_NAME]).strip(),
            ter_date=row[_TER_DATE].date(),
            total_pct=total,
            base_pct=base,
        ))
    return records


# --- HTTP ---------------------------------------------------------------------------------

def _client() -> httpx.Client:
    settings = get_settings()
    return httpx.Client(
        base_url=settings.amfi_api_base_url,
        timeout=settings.amfi_api_timeout_sec,
        follow_redirects=True,
        headers={"Accept": "application/json, text/plain, */*"},
    )


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=20),
       reraise=True)
def _get(path: str, params: dict[str, Any] | None = None) -> httpx.Response:
    with _client() as client:
        resp = client.get(path, params=params)
        resp.raise_for_status()
        return resp


def list_aaum_periods(max_years: int | None = None) -> list[AaumPeriod]:
    """Published AAUM quarters, newest first (optionally only the latest ``max_years`` FYs)."""
    years = _get(_AAUM_FUNDWISE).json().get("data") or []
    if max_years is not None:
        years = years[:max_years]
    periods: list[AaumPeriod] = []
    for fy in years:
        body = _get(_AAUM_FUNDWISE, {"fyId": fy["id"]}).json().get("data") or {}
        for p in body.get("periods") or []:
            bounds = parse_quarter_label(p.get("period", ""))
            if bounds is None:
                logger.warning("Skipping unrecognised AAUM period label %r.", p.get("period"))
                continue
            periods.append(AaumPeriod(int(fy["id"]), int(p["id"]), p["period"], *bounds))
    return sorted(periods, key=lambda p: p.end, reverse=True)


def fetch_aaum(period: AaumPeriod) -> list[dict[str, Any]]:
    payload = _get(
        _AAUM_SCHEMEWISE,
        {"strType": "Categorywise", "fyId": period.fy_id, "periodId": period.period_id,
         "MF_ID": 0},
    ).json()
    return parse_aaum_payload(payload)


def _ter_params(month: date) -> dict[str, Any]:
    return {"MF_ID": "All", "Month": month.strftime("%m-%Y"), "strCat": -1, "strType": -1}


def ter_month_published(month: date) -> bool:
    """Cheap check (one JSON row) before downloading a month's workbook."""
    body = _get(_TER_DATA, {**_ter_params(month), "page": 1, "pageSize": 1}).json()
    return bool((body.get("meta") or {}).get("total"))


def fetch_ter_month(month: date) -> list[TerRecord]:
    """All schemes' TER for the month containing ``month`` (Excel export, ~4 MB)."""
    resp = _get(_TER_DATA, {**_ter_params(month), "excel": "true"})
    frame = pd.read_excel(io.BytesIO(resp.content), engine="openpyxl")
    return parse_ter_frame(frame)
