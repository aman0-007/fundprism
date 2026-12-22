"""
Generic, validated loader for externally sourced reference datasets.

Each dataset is declared once (columns, types, units, ranges) in ``DATASETS``. Files may be
CSV (header row) or JSON (an array of objects, or ``{"data": [...]}``), read from a local path
or an http(s) URL. Column names are matched case-insensitively; spaces and dashes are treated
as underscores. Units follow the database conventions: ``*_pct`` in percent (0-100),
``*_cr`` in INR crore, ``*_yrs`` in years.
"""

import csv
import hashlib
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d/%m/%Y", "%d %b %Y", "%Y/%m/%d")
MAX_ERROR_RATIO = 0.05


class ReferenceDataError(ValueError):
    """Raised when a file cannot be used for the requested dataset."""


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str = "str"  # str / int / float / date
    required: bool = False
    min_value: float | None = None
    max_value: float | None = None
    choices: tuple[str, ...] | None = None
    upper: bool = False
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    description: str
    fields: tuple[FieldSpec, ...]
    key: tuple[str, ...]
    any_of: tuple[str, ...] = field(default_factory=tuple)  # at least one must be present
    # Rows sharing a key are added up in this column (exact repeats are skipped) instead of
    # the last one winning.
    sum_on_duplicate: str | None = None

    def column(self, name: str) -> FieldSpec:
        return next(f for f in self.fields if f.name == name)


def _f(name: str, kind: str = "str", **kwargs: Any) -> FieldSpec:
    return FieldSpec(name=name, kind=kind, **kwargs)


_PCT = {"min_value": -100.0, "max_value": 100.0}
RISKOMETER_LEVELS = (
    "LOW", "LOW TO MODERATE", "MODERATE", "MODERATELY HIGH", "HIGH", "VERY HIGH",
)
_SCHEME = _f("scheme_code", "int", required=True, aliases=("amfi_code", "amfi_scheme_code"))

DATASETS: dict[str, DatasetSpec] = {
    spec.name: spec
    for spec in (
        DatasetSpec(
            "benchmark_tri",
            "Daily index values (TRI preferred). Replaces a proxy series with the same code.",
            (
                _f("code", required=True, upper=True, aliases=("index_code",)),
                _f("name", required=True, aliases=("index_name",)),
                _f("date", "date", required=True, aliases=("price_date",)),
                _f("value", "float", required=True, min_value=0.0001,
                   aliases=("close", "close_value", "tri")),
                _f("asset_class", upper=True, choices=("EQUITY", "DEBT", "HYBRID", "OTHER")),
                _f("kind", upper=True, choices=("TRI", "PRICE")),
            ),
            key=("code", "date"),
        ),
        DatasetSpec(
            "benchmark_constituents",
            "Index constituents with weights (percent) per as-of date.",
            (
                _f("code", required=True, upper=True, aliases=("index_code",)),
                _f("as_of_date", "date", required=True),
                _f("isin", required=True, upper=True),
                _f("weight_pct", "float", required=True, min_value=0.0, max_value=100.0),
                _f("security_name", aliases=("name",)),
                _f("sector"),
            ),
            key=("code", "as_of_date", "isin"),
        ),
        DatasetSpec(
            "security_master",
            "ISIN attributes: sector, market-cap class (AMFI list), debt attributes.",
            (
                _f("isin", required=True, upper=True),
                _f("security_name", aliases=("name",)),
                _f("sector"),
                _f("industry"),
                _f("market_cap_class", upper=True, choices=("LARGE", "MID", "SMALL"),
                   aliases=("market_cap", "cap_class")),
                _f("instrument_type", upper=True),
                _f("issuer"),
                _f("credit_rating", upper=True, aliases=("rating",)),
                _f("maturity_date", "date"),
                _f("coupon_pct", "float", min_value=0.0, max_value=50.0),
            ),
            key=("isin",),
        ),
        DatasetSpec(
            "security_valuations",
            "Per-security close price, market cap (INR crore), P/E and P/B on a date.",
            (
                _f("isin", required=True, upper=True),
                _f("date", "date", required=True, aliases=("as_of_date",)),
                _f("close_price", "float", min_value=0.0, aliases=("close", "price")),
                _f("market_cap_cr", "float", min_value=0.0),
                _f("pe", "float", min_value=-10000.0, max_value=10000.0),
                _f("pb", "float", min_value=-1000.0, max_value=1000.0),
            ),
            key=("isin", "date"),
            any_of=("close_price", "market_cap_cr", "pe", "pb"),
        ),
        DatasetSpec(
            "fund_facts",
            "Monthly factsheet / AMFI data per scheme: AUM, TER, flows, turnover, debt stats.",
            (
                _SCHEME,
                _f("as_of_date", "date", required=True),
                _f("aum_cr", "float", min_value=0.0),
                _f("ter_pct", "float", min_value=0.0, max_value=5.0),
                _f("net_flow_cr", "float"),
                _f("gross_inflow_cr", "float", min_value=0.0),
                _f("gross_outflow_cr", "float", min_value=0.0),
                _f("turnover_pct", "float", min_value=0.0, max_value=5000.0),
                _f("ytm_pct", "float", min_value=0.0, max_value=50.0),
                _f("modified_duration_yrs", "float", min_value=0.0, max_value=60.0),
                _f("macaulay_duration_yrs", "float", min_value=0.0, max_value=60.0),
                _f("avg_maturity_yrs", "float", min_value=0.0, max_value=60.0),
                _f("portfolio_pe", "float", min_value=0.0, max_value=1000.0),
                _f("portfolio_pb", "float", min_value=0.0, max_value=200.0),
            ),
            key=("scheme_code", "as_of_date"),
        ),
        DatasetSpec(
            "fund_holdings",
            "A scheme's full portfolio on a date (weights in percent; the list must add up to "
            "95-105 %). Replaces the stored list for that date; for schemes the holdings API "
            "does not cover fully.",
            (
                _SCHEME,
                _f("as_of_date", "date", required=True, aliases=("portfolio_date",)),
                _f("isin", required=True, upper=True, aliases=("stock_isin",)),
                _f("security_name", required=True, aliases=("name", "stock_name")),
                _f("asset_class", upper=True, choices=("EQUITY", "DEBT", "CASH", "OTHER")),
                _f("industry"),
                _f("weight_pct", "float", required=True, **_PCT,
                   aliases=("weight", "percentage")),
            ),
            key=("scheme_code", "as_of_date", "isin"),
            sum_on_duplicate="weight_pct",
        ),
        DatasetSpec(
            "fund_managers",
            "Fund manager assignments (scheme_code or parent_fund_id) with start/end dates.",
            (
                _f("scheme_code", "int", aliases=("amfi_code",)),
                _f("parent_fund_id"),
                _f("manager_name", required=True, aliases=("manager", "fund_manager")),
                _f("start_date", "date", required=True),
                _f("end_date", "date"),
                _f("role"),
            ),
            key=("scheme_code", "parent_fund_id", "manager_name", "start_date"),
            any_of=("scheme_code", "parent_fund_id"),
        ),
        DatasetSpec(
            "fund_profile",
            "Static scheme attributes: launch date, exit load, minimums, lock-in, SID/KIM, "
            "official benchmark, riskometer, tax treatment, merger.",
            (
                _SCHEME,
                _f("launch_date", "date", aliases=("inception_date",)),
                _f("exit_load_text"),
                _f("exit_load_pct", "float", min_value=0.0, max_value=10.0),
                _f("exit_load_days", "int", min_value=0, max_value=3650),
                _f("min_sip_amount", "float", min_value=0.0),
                _f("min_lumpsum_amount", "float", min_value=0.0),
                _f("lock_in_years", "float", min_value=0.0, max_value=30.0),
                _f("official_benchmark", aliases=("benchmark",)),
                _f("sid_url"),
                _f("kim_url"),
                _f("riskometer", upper=True, choices=RISKOMETER_LEVELS),
                _f("tax_treatment", upper=True,
                   choices=("EQUITY", "DEBT_SLAB", "HYBRID_NON_EQUITY", "OVERSEAS_FOF",
                            "LISTED_NON_EQUITY")),
                _f("merged_into_scheme_code", "int"),
            ),
            key=("scheme_code",),
        ),
        DatasetSpec(
            "risk_free_rates",
            "Annualized risk-free rate in percent (e.g. 91-day T-bill yield).",
            (
                _f("date", "date", required=True, aliases=("rate_date",)),
                _f("rate_pct", "float", required=True, min_value=0.0, max_value=25.0,
                   aliases=("rate", "yield_pct")),
            ),
            key=("date",),
        ),
        DatasetSpec(
            "yield_curve",
            "Government bond yields (%) by residual maturity in years, per date.",
            (
                _f("date", "date", required=True, aliases=("curve_date", "as_of_date")),
                _f("maturity_yrs", "float", required=True, min_value=0.0, max_value=50.0,
                   aliases=("tenor_yrs", "maturity")),
                _f("yield_pct", "float", required=True, min_value=-5.0, max_value=25.0,
                   aliases=("yield", "ytm_pct")),
            ),
            key=("date", "maturity_yrs"),
        ),
        DatasetSpec(
            "factor_returns",
            "Factor period returns in percent (MKT_RF, SMB, HML, WML, QMJ, LOWVOL, ...).",
            (
                _f("factor_code", required=True, upper=True, aliases=("factor",)),
                _f("date", "date", required=True, aliases=("return_date", "month_end")),
                _f("return_pct", "float", required=True, min_value=-100.0, max_value=1000.0),
                _f("frequency", upper=True, choices=("D", "M")),
            ),
            key=("factor_code", "date", "frequency"),
        ),
    )
}


@dataclass
class ParsedBatch:
    dataset: str
    rows: list[dict[str, Any]]
    errors: list[str]
    total: int


def _canon(name: str) -> str:
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def parse_date(raw: str) -> date:
    text = raw.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date '{raw}'")


def parse_number(raw: str) -> float:
    text = raw.strip().replace(",", "").replace("%", "").replace("₹", "")
    return float(text)


_CONVERTERS: dict[str, Callable[[str], Any]] = {
    "str": lambda v: v.strip(),
    "int": lambda v: int(parse_number(v)),
    "float": parse_number,
    "date": parse_date,
}


def _convert(spec: FieldSpec, raw: Any) -> Any:
    if raw is None:
        return None
    text = str(raw).strip()
    if text == "" or text.upper() in {"NA", "N/A", "NULL", "-", "--"}:
        return None
    value = _CONVERTERS[spec.kind](text)
    if spec.kind in {"int", "float"}:
        if spec.min_value is not None and value < spec.min_value:
            raise ValueError(f"{spec.name}={value} below {spec.min_value}")
        if spec.max_value is not None and value > spec.max_value:
            raise ValueError(f"{spec.name}={value} above {spec.max_value}")
    if spec.kind == "str":
        if spec.upper:
            value = value.upper()
        if spec.choices and value not in spec.choices:
            raise ValueError(f"{spec.name}='{value}' not in {spec.choices}")
    return value


def read_source(uri: str, timeout: float = 60.0) -> bytes:
    if uri.startswith(("http://", "https://")):
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(uri)
            resp.raise_for_status()
            return resp.content
    path = Path(uri)
    if not path.is_file():
        raise ReferenceDataError(f"File not found: {uri}")
    return path.read_bytes()


def content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def decode_records(content: bytes, uri: str) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig")
    stripped = text.lstrip()
    if uri.lower().endswith(".json") or stripped.startswith(("[", "{")):
        payload = json.loads(text)
        records = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(records, list):
            raise ReferenceDataError("JSON must be an array or an object with a 'data' array")
        return [r for r in records if isinstance(r, dict)]
    return list(csv.DictReader(io.StringIO(text)))


def parse_records(dataset: str, records: list[dict[str, Any]]) -> ParsedBatch:
    """Validates and converts raw records; raises if the file is unusable."""
    spec = DATASETS.get(dataset)
    if spec is None:
        raise ReferenceDataError(f"Unknown dataset '{dataset}'. Known: {', '.join(DATASETS)}")
    if not records:
        return ParsedBatch(dataset, [], [], 0)

    lookup: dict[str, FieldSpec] = {}
    for f in spec.fields:
        for alias in (f.name, *f.aliases):
            lookup[_canon(alias)] = f

    present = {lookup[_canon(c)].name for c in records[0] if _canon(c) in lookup}
    missing = [f.name for f in spec.fields if f.required and f.name not in present]
    if missing:
        raise ReferenceDataError(f"{dataset}: missing required column(s) {missing}")

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: dict[tuple, int] = {}
    seen_rows: dict[tuple, list[dict[str, Any]]] = {}
    for line_no, raw in enumerate(records, start=2):
        try:
            row: dict[str, Any] = dict.fromkeys(f.name for f in spec.fields)
            for col, value in raw.items():
                f = lookup.get(_canon(str(col)))
                if f is not None:
                    row[f.name] = _convert(f, value)
            for f in spec.fields:
                if f.required and row[f.name] is None:
                    raise ValueError(f"empty required column '{f.name}'")
            if spec.any_of and all(row[c] is None for c in spec.any_of):
                raise ValueError(f"needs at least one of {spec.any_of}")
        except (ValueError, TypeError) as exc:
            errors.append(f"row {line_no}: {exc}")
            continue
        key = tuple(row.get(k) for k in spec.key)
        if key in seen and spec.sum_on_duplicate:
            kept = rows[seen[key]]
            if row not in seen_rows[key]:  # exact repeats are skipped
                seen_rows[key].append(row)
                col = spec.sum_on_duplicate
                kept[col] = (kept[col] or 0) + (row[col] or 0)
        elif key in seen:
            rows[seen[key]] = row  # last occurrence wins
        else:
            seen[key] = len(rows)
            seen_rows[key] = [dict(row)]
            rows.append(row)

    if records and len(errors) / len(records) > MAX_ERROR_RATIO:
        sample = "; ".join(errors[:5])
        raise ReferenceDataError(
            f"{dataset}: {len(errors)}/{len(records)} rows invalid (> {MAX_ERROR_RATIO:.0%}). "
            f"First errors: {sample}"
        )
    return ParsedBatch(dataset, rows, errors, len(records))
