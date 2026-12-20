from datetime import date
from typing import Any

import httpx

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)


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

    raw_holdings = payload.get("holdings") or []
    as_of_raw = payload.get("as_of_date") or payload.get("disclosure_date")
    as_of = date.fromisoformat(as_of_raw[:10]) if isinstance(as_of_raw, str) else date.today()

    normalized_holdings = []
    for item in raw_holdings:
        isin = (item.get("isin") or item.get("stock_isin") or "").strip()
        name = (item.get("stock_name") or item.get("name") or "").strip()
        weight = item.get("weight_pct") or item.get("weight") or item.get("percentage")
        if not isin or not name or weight is None:
            continue

        normalized_holdings.append(
            {
                "scheme_code": scheme_code,
                "as_of_date": as_of,
                "stock_isin": isin,
                "stock_name": name,
                "asset_class": item.get("asset_class") or "EQUITY",
                "sector": item.get("sector"),
                "market_cap": item.get("market_cap"),
                "weight_pct": round(float(weight)* 100.0, 4),
            }
        )

    return {
        "scheme_code": scheme_code,
        "aum_cr": float(payload["aum_cr"]) if payload.get("aum_cr") is not None else None,
        "ber_pct": (
            float(payload["expense_ratio"])
            if payload.get("expense_ratio") is not None
            else None
        ),
        "holdings": normalized_holdings,
    }