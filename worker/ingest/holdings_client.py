import hashlib
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import httpx

from core.config import get_settings
from core.logging import get_logger
from domain.holdings import is_complete
from domain.isin import asset_class_from_isin, sovereign_issuer
from ingest.reference_data import parse_date, parse_number

logger = get_logger(__name__)


_CASH_KEYWORDS = ("treps", "cash", "net receivable", "net current", "tri-party", "reverse repo")
_DEBT_KEYWORDS = (
    "g-sec", "gsec", "goi ", "government of india", "state development loan", " sdl",
    "treasury bill", "t-bill", "bond", "debenture", "ncd", "commercial paper",
    "certificate of deposit", "cp ", "cd ", "debt",
)
MAX_HOLDING_WEIGHT_PCT = 100.0
_MARKET_CAP_KEYS = ("market_cap", "market_cap_class")

# Multipliers converting the holdings API's AUM figure to INR crore.
_AUM_UNIT_TO_CRORE = {"crore": 1.0, "lakh": 0.01, "rupee": 1e-7}


def _prev_month_end(ref: date | None = None) -> date:
    today = ref or date.today()
    return today.replace(day=1) - timedelta(days=1)


_REIT_INVIT = re.compile(
    r"\b(reit|invit)s?\b|infrastructure investment trust|real estate investment trust",
    re.IGNORECASE,
)


def _infer_asset_class(item: dict[str, Any], name: str, has_isin: bool) -> str:
    # A conclusive ISIN structure wins over the provider's label: the holdings API tags
    # commercial paper / certificates of deposit (security types 14 / 16) as EQUITY.
    if has_isin:
        from_isin = asset_class_from_isin(item.get("isin") or item.get("stock_isin"))
        if from_isin:
            return from_isin
    raw = (
        item.get("asset_type")
        or item.get("asset_class")
        or item.get("instrument_type")
        or ""
    ).strip().upper()
    if raw in {"REIT", "INVIT", "GOLD", "COMMODITY"} or _REIT_INVIT.search(name):
        return "OTHER"  # REIT / InvIT units are not equity shares, whatever the label says
    if raw in {"EQUITY", "DEBT", "CASH", "OTHER"}:
        return raw
    lower = f"{raw} {name}".lower()
    if any(k in lower for k in _CASH_KEYWORDS):
        return "CASH"
    if any(k in lower for k in _DEBT_KEYWORDS):
        return "DEBT"
    return "EQUITY" if has_isin else "OTHER"


def _synthetic_isin(name: str) -> str:
    digest = hashlib.sha256(name.lower().strip().encode("utf-8")).hexdigest()[:12].upper()
    return f"NONISIN_{digest}"


def _extract_float(source: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        val = source.get(key)
        if val is not None and val != "":
            try:
                return float(val)
            except (TypeError, ValueError):
                continue
    return None


def _extract_str(item: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        val = item.get(key)
        if isinstance(val, str) and val.strip() and val.strip() != "-":
            return val.strip()
    return None


def _extract_date(item: dict[str, Any], keys: tuple[str, ...]) -> date | None:
    raw = _extract_str(item, keys)
    if raw is None:
        return None
    text = raw[:10] if raw[:4].isdigit() else raw  # ISO timestamps -> date part
    try:
        return parse_date(text)
    except ValueError:
        return None


def _aum_in_crore(snapshot: dict[str, Any], payload: dict[str, Any]) -> float | None:
    unit = get_settings().holdings_aum_unit.strip().lower()
    factor = _AUM_UNIT_TO_CRORE.get(unit)
    if factor is None:
        return None  # unit not confirmed: never store a possibly mis-scaled AUM
    keys = ("aum_crores", "aum_cr", "aum")
    raw = _extract_float(snapshot, keys)
    if raw is None:
        raw = _extract_float(payload, keys)
    return round(raw * factor, 2) if raw is not None else None


class HoldingsFetchError(Exception):
    """The holdings API could not be read for a scheme, even after retries."""


def _retry_wait(resp: httpx.Response | None, attempt: int) -> float:
    """Seconds to wait before retry `attempt` (1-based): Retry-After if given, else backoff."""
    if resp is not None:
        try:
            return min(max(float(resp.headers.get("retry-after", "")), 1.0), 120.0)
        except ValueError:
            pass
    return float(min(2 ** attempt, 60))


def _get_with_retry(
    url: str, headers: dict[str, str], scheme_code: int, max_retries: int
) -> dict[str, Any] | None:
    """GET the holdings payload; None on 404. Retries 429s, 5xx and timeouts with backoff,
    then raises HoldingsFetchError so the job can report the scheme as failed."""
    attempt = 0
    with httpx.Client(timeout=20.0) as client:
        while True:
            resp: httpx.Response | None = None
            try:
                resp = client.get(url, headers=headers)
                if resp.status_code == 404:
                    return None
                if resp.status_code != 429 and resp.status_code < 500:
                    resp.raise_for_status()
                    return resp.json()
                error = f"HTTP {resp.status_code}"
            except httpx.TransportError as exc:  # timeouts, connection resets
                error = str(exc) or type(exc).__name__
            except (httpx.HTTPError, ValueError) as exc:  # other 4xx, bad JSON: not retryable
                raise HoldingsFetchError(f"scheme {scheme_code}: {exc}") from exc
            attempt += 1
            if attempt > max_retries:
                raise HoldingsFetchError(
                    f"scheme {scheme_code}: {error} after {max_retries} retries"
                )
            wait = _retry_wait(resp, attempt)
            logger.info(
                "Scheme %d: %s, retry %d/%d in %.0fs.", scheme_code, error, attempt, max_retries,
                wait,
            )
            time.sleep(wait)


# --------------------------------------------------------------------------- weights
_TOTAL_ROW = re.compile(r"^\s*(grand\s*|sub[\s-]*)?totals?\b|\b(grand|sub[\s-]*)totals?\b",
                        re.IGNORECASE)
_FRACTION_MAX_SUM = 1.5          # a list adding up to (0, 1.5] is in fractions of 1
_DOUBLE_COUNT_SUM = 2.0          # ... unless cash carries an extra 1.0 (fractions + 100 %)
_DOUBLE_COUNT_TOL = 0.02
_MIXED_MIN_SUM, _MIXED_MAX_SUM = 5.0, 95.0
_MIXED_FRACTION_MAX = 0.1        # rows below this are read as fractions in a mixed list


@dataclass
class ParsedHolding:
    item: dict[str, Any]
    isin: str
    name: str
    has_isin: bool
    asset_class: str
    weight: float
    market_value_cr: float | None = None
    quantity: float | None = None


@dataclass
class WeightReport:
    received: int = 0
    skipped: Counter = field(default_factory=Counter)
    repairs: list[str] = field(default_factory=list)


def _is_real_isin(isin: str) -> bool:
    """12 characters starting with two letters (a country code)."""
    return len(isin) == 12 and isin[:2].isalpha()


def _raw_weight(item: dict[str, Any]) -> Any:
    for key in ("weight_pct", "weight", "percentage"):
        if item.get(key) is not None:
            return item[key]
    return None


def _to_weight(raw: Any) -> float | None:
    """Numbers and text such as ``"9.1%"`` or ``"1,234.5"``; None if unreadable."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        return float(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            return parse_number(raw)
        except ValueError:
            return None
    return None


def _add(a: float | None, b: float | None) -> float | None:
    return b if a is None else a if b is None else a + b


def normalize_weights(raw_holdings: list[dict[str, Any]]) -> tuple[list[ParsedHolding],
                                                                    WeightReport]:
    """
    Parses provider rows into holdings with percent weights. In order: reads text weights,
    drops total/subtotal rows, merges rows of the same ISIN (exact repeats skipped), removes
    a double-counted 1.0 from cash, converts fraction lists to percent (signed sum in
    (0, 1.5]) and repairs lists that mix fractions with percents. Never changes a list it
    cannot repair.
    """
    report = WeightReport(received=len(raw_holdings))
    by_isin: dict[str, ParsedHolding] = {}
    seen_items: dict[str, list[dict[str, Any]]] = {}
    for item in raw_holdings:
        name = (item.get("stock_name") or item.get("name") or "").strip()
        raw = _raw_weight(item)
        if not name or raw is None:
            report.skipped["no name or weight"] += 1
            continue
        weight = _to_weight(raw)
        if weight is None:
            report.skipped["unreadable weight"] += 1
            continue
        isin = (item.get("isin") or item.get("stock_isin") or "").strip()
        # A real company may be named "Total ...": only rows without a real ISIN are totals.
        if _TOTAL_ROW.search(name) and not _is_real_isin(isin):
            report.skipped["total row"] += 1
            continue
        # A single holding cannot exceed 100 % of the portfolio (either way, for derivative
        # shorts); larger values are provider junk such as a quantity in the weight field,
        # and would also overflow fund_holdings.weight_pct NUMERIC(7,4).
        if not math.isfinite(weight) or abs(weight) > MAX_HOLDING_WEIGHT_PCT:
            report.skipped["invalid weight"] += 1
            continue

        has_isin = bool(isin and isin != "-")
        if not has_isin:
            isin = _synthetic_isin(name)
        market_value = _extract_float(item, ("market_value_cr", "market_value"))
        quantity = _extract_float(item, ("quantity", "qty"))

        if isin in by_isin:
            if item in seen_items[isin]:
                report.skipped["exact repeat"] += 1
                continue
            seen_items[isin].append(item)
            row = by_isin[isin]
            row.weight += weight
            row.market_value_cr = _add(row.market_value_cr, market_value)
            row.quantity = _add(row.quantity, quantity)
            report.repairs.append(f"merged duplicate ISIN {isin}")
            continue
        seen_items[isin] = [item]
        by_isin[isin] = ParsedHolding(
            item=item, isin=isin, name=name, has_isin=has_isin,
            asset_class=_infer_asset_class(item, name, has_isin), weight=weight,
            market_value_cr=market_value, quantity=quantity,
        )

    rows = list(by_isin.values())
    _fix_double_counted_cash(rows, report)
    _fix_scale(rows, report)
    return rows, report


def _fix_double_counted_cash(rows: list[ParsedHolding], report: WeightReport) -> None:
    total = sum(r.weight for r in rows)
    if abs(total - _DOUBLE_COUNT_SUM) > _DOUBLE_COUNT_TOL:
        return
    cash = next((r for r in rows if r.asset_class == "CASH" and r.weight >= 1.0), None)
    if cash is not None:
        cash.weight -= 1.0
        report.repairs.append(f"took 1.0 off cash row '{cash.name}' (list added up to 2.0)")


def _fix_scale(rows: list[ParsedHolding], report: WeightReport) -> None:
    total = sum(r.weight for r in rows)
    # Fractions only if the signed sum is in (0, 1.5] and every row is within +-1.5: a
    # percent list such as 60, -59.5, 0.7 also adds up to 1.2.
    if 0 < total <= _FRACTION_MAX_SUM and all(
        abs(r.weight) <= _FRACTION_MAX_SUM for r in rows
    ):
        for r in rows:
            r.weight *= 100.0
        report.repairs.append("fractions: multiplied every row by 100")
        return
    if any(r.weight > 1.0 for r in rows) or not _MIXED_MIN_SUM <= total <= _MIXED_MAX_SUM:
        return
    small = [r for r in rows if abs(r.weight) < _MIXED_FRACTION_MAX]
    repaired = total + sum(r.weight * 99.0 for r in small)
    if small and is_complete(repaired):
        for r in small:
            r.weight *= 100.0
        report.repairs.append(f"mixed units: multiplied {len(small)} rows below "
                              f"{_MIXED_FRACTION_MAX} by 100")


def _log_weight_report(scheme_code: int, report: WeightReport, total: float) -> None:
    skipped = ", ".join(f"{n} {reason}" for reason, n in sorted(report.skipped.items()))
    logger.info(
        "Scheme %d: %d rows received, %d skipped%s, weights add up to %.2f%%%s.",
        scheme_code, report.received, sum(report.skipped.values()),
        f" ({skipped})" if skipped else "", total,
        f"; repairs: {'; '.join(report.repairs)}" if report.repairs else "",
    )


def _is_month_end(d: date) -> bool:
    return (d + timedelta(days=1)).day == 1


def fetch_scheme_holdings(scheme_code: int) -> dict[str, Any] | None:
    """
    Fetches monthly portfolio holdings, AUM, and expense ratio for a scheme
    from the configured freemium Holdings API (MF Forecast via RapidAPI).
    Returns None if not configured or if the scheme is not covered (404); raises
    HoldingsFetchError when the API stays unreachable or rate-limited after retries.
    """
    settings = get_settings()
    if not settings.holdings_api_url or not settings.holdings_api_key:
        logger.warning("HOLDINGS_API_URL or HOLDINGS_API_KEY not configured. Skipping.")
        return None

    url = settings.holdings_api_url.format(scheme_code=scheme_code)
    headers = {
        "x-rapidapi-key": settings.holdings_api_key,
        "Accept": "application/json",
    }
    if settings.holdings_api_host:
        headers["x-rapidapi-host"] = settings.holdings_api_host

    payload = _get_with_retry(url, headers, scheme_code, settings.holdings_max_retries)
    if payload is None:
        return None

    snapshot = payload.get("snapshot") if isinstance(payload.get("snapshot"), dict) else {}
    raw_holdings = payload.get("holdings") or []
    as_of_raw = (
        snapshot.get("snapshot_date")
        or payload.get("as_of_date")
        or payload.get("disclosure_date")
        or payload.get("portfolio_date")
    )
    as_of_inferred = not (isinstance(as_of_raw, str) and len(as_of_raw) >= 10)
    as_of = _prev_month_end() if as_of_inferred else date.fromisoformat(as_of_raw[:10])
    if as_of_inferred:
        logger.warning(
            "Scheme %d: source gave no portfolio date; assuming previous month end %s.",
            scheme_code, as_of,
        )

    parsed_rows, report = normalize_weights(raw_holdings)
    total = round(sum(r.weight for r in parsed_rows), 4)
    _log_weight_report(scheme_code, report, total)
    if not _is_month_end(as_of):
        logger.warning("Scheme %d: portfolio date %s is not a month end.", scheme_code, as_of)

    normalized_holdings = [
        {
            "scheme_code": scheme_code,
            "as_of_date": as_of,
            "stock_isin": row.isin,
            "stock_name": row.name,
            "asset_class": row.asset_class,
            "sector": _extract_str(row.item, ("sector",)),
            "market_cap": (_extract_str(row.item, _MARKET_CAP_KEYS) or "").upper() or None,
            "weight_pct": round(row.weight, 4),
            "industry": _extract_str(row.item, ("industry",)),
            "issuer": _extract_str(row.item, ("issuer", "issuer_name"))
            or sovereign_issuer(row.isin),
            "credit_rating": _extract_str(row.item, ("rating", "credit_rating")),
            "maturity_date": _extract_date(row.item, ("maturity_date", "maturity")),
            "ytm_pct": _extract_float(row.item, ("ytm", "ytm_pct", "yield")),
            "market_value_cr": row.market_value_cr,
            "quantity": row.quantity,
        }
        for row in parsed_rows
    ]

    ber_pct = _extract_float(snapshot, ("expense_ratio", "ter", "ber_pct"))
    if ber_pct is None:
        ber_pct = _extract_float(payload, ("expense_ratio", "ter", "ber_pct"))

    return {
        "scheme_code": scheme_code,
        "as_of_date": as_of,
        "as_of_inferred": as_of_inferred,
        # AUM is only kept when HOLDINGS_AUM_UNIT confirms the unit of snapshot.aum_crores
        "aum_cr": _aum_in_crore(snapshot, payload),
        "ber_pct": ber_pct,
        "holdings": normalized_holdings,
        "weight_total": total,
    }