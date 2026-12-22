import hashlib
import math
import re
import time
from datetime import date, timedelta
from typing import Any

import httpx

from core.config import get_settings
from core.logging import get_logger
from domain.isin import asset_class_from_isin, sovereign_issuer
from ingest.reference_data import parse_date

logger = get_logger(__name__)


_CASH_KEYWORDS = ("treps", "cash", "net receivable", "net current", "tri-party", "reverse repo")
_DEBT_KEYWORDS = (
    "g-sec", "gsec", "goi ", "government of india", "state development loan", " sdl",
    "treasury bill", "t-bill", "bond", "debenture", "ncd", "commercial paper",
    "certificate of deposit", "cp ", "cd ", "debt",
)
MAX_HOLDING_WEIGHT_PCT = 100.0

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

    parsed_rows: list[tuple[dict[str, Any], str, str, bool, float]] = []
    skipped = 0
    for item in raw_holdings:
        name = (item.get("stock_name") or item.get("name") or "").strip()
        raw_weight = item.get("weight_pct")
        if raw_weight is None:
            raw_weight = item.get("weight")
        if raw_weight is None:
            raw_weight = item.get("percentage")
        if not name or raw_weight is None:
            skipped += 1
            continue
        try:
            weight_val = float(raw_weight)
        except (TypeError, ValueError):
            skipped += 1
            continue

        isin = (item.get("isin") or item.get("stock_isin") or "").strip()
        has_isin = bool(isin and isin != "-")
        if not has_isin:
            isin = _synthetic_isin(name)

        # A single holding cannot exceed 100 % of the portfolio (either way, for derivative
        # shorts); larger values are provider junk such as a quantity in the weight field,
        # and would also overflow fund_holdings.weight_pct NUMERIC(7,4).
        if not math.isfinite(weight_val) or abs(weight_val) > MAX_HOLDING_WEIGHT_PCT:
            logger.warning(
                "Scheme %d: skipped holding '%s' with invalid weight_pct=%s.",
                scheme_code, name, weight_val,
            )
            continue

        parsed_rows.append((item, isin, name, has_isin, weight_val))

    if skipped:
        logger.info("Scheme %d: skipped %d holdings without name or weight.", scheme_code, skipped)

    # Detect whether weights are fractions (sum <= 1.5) or already percentages
    total_raw = sum(abs(r[4]) for r in parsed_rows)
    scale = 100.0 if 0 < total_raw <= 1.5 else 1.0

    normalized_holdings = [
        {
            "scheme_code": scheme_code,
            "as_of_date": as_of,
            "stock_isin": isin,
            "stock_name": name,
            "asset_class": _infer_asset_class(item, name, has_isin),
            "sector": _extract_str(item, ("sector",)),
            "market_cap": (_extract_str(item, ("market_cap", "market_cap_class")) or "").upper()
            or None,
            "weight_pct": round(weight_val * scale, 4),
            "industry": _extract_str(item, ("industry",)),
            "issuer": _extract_str(item, ("issuer", "issuer_name")) or sovereign_issuer(isin),
            "credit_rating": _extract_str(item, ("rating", "credit_rating")),
            "maturity_date": _extract_date(item, ("maturity_date", "maturity")),
            "ytm_pct": _extract_float(item, ("ytm", "ytm_pct", "yield")),
            "market_value_cr": _extract_float(item, ("market_value_cr", "market_value")),
            "quantity": _extract_float(item, ("quantity", "qty")),
        }
        for item, isin, name, has_isin, weight_val in parsed_rows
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
    }