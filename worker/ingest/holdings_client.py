import hashlib
from datetime import date, timedelta
from typing import Any

import httpx

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)


def _prev_month_end(ref: date | None = None) -> date:
    today = ref or date.today()
    return today.replace(day=1) - timedelta(days=1)


def _infer_asset_class(item: dict[str, Any], name: str, has_isin: bool) -> str:
    raw = (
        item.get("asset_type")
        or item.get("asset_class")
        or item.get("instrument_type")
        or ""
    ).strip().upper()
    if raw in {"EQUITY", "DEBT", "CASH", "OTHER"}:
        return raw
    if raw in {"REIT", "INVIT", "GOLD", "COMMODITY"}:
        return "OTHER"
    lower = f"{raw} {name}".lower()
    if any(k in lower for k in ("treps", "cash", "net receivable", "net current", "tri-party")):
        return "CASH"
    debt_keywords = ("g-sec", "bond", "debenture", "ncd", "t-bill", "cp ", "cd ", "debt")
    if any(k in lower for k in debt_keywords):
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


def fetch_scheme_holdings(scheme_code: int) -> dict[str, Any] | None:
    """
    Fetches monthly portfolio holdings, AUM, and expense ratio for a scheme
    from the configured freemium Holdings API (MF Forecast via RapidAPI).
    Returns None if not configured or if the scheme is not covered (404).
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

    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.get(url, headers=headers)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPError as exc:
        logger.warning("Holdings fetch failed for scheme %d: %s", scheme_code, exc)
        return None

    snapshot = payload.get("snapshot") if isinstance(payload.get("snapshot"), dict) else {}
    raw_holdings = payload.get("holdings") or []
    as_of_raw = (
        snapshot.get("snapshot_date")
        or payload.get("as_of_date")
        or payload.get("disclosure_date")
        or payload.get("portfolio_date")
    )
    as_of = (
        date.fromisoformat(as_of_raw[:10])
        if isinstance(as_of_raw, str) and len(as_of_raw) >= 10
        else _prev_month_end()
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
            "sector": item.get("sector") or None,
            "market_cap": item.get("market_cap") or None,
            "weight_pct": round(weight_val * scale, 4),
        }
        for item, isin, name, has_isin, weight_val in parsed_rows
    ]

    ber_pct = _extract_float(snapshot, ("expense_ratio", "ter", "ber_pct"))
    if ber_pct is None:
        ber_pct = _extract_float(payload, ("expense_ratio", "ter", "ber_pct"))

    # Keep aum_cr unset until snapshot.aum_crores unit (lakhs vs crores) is confirmed
    return {
        "scheme_code": scheme_code,
        "aum_cr": None,
        "ber_pct": ber_pct,
        "holdings": normalized_holdings,
    }