from datetime import date
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_scheme_holdings(scheme_code: int) -> list[dict[str, Any]]:
    """
    Fetches latest monthly portfolio holdings for a scheme from the Bucket B API.
    Returns normalized dicts ready for holdings_repo.upsert_holdings().
    """
    settings = get_settings()
    if not settings.holdings_api_url:
        logger.warning("HOLDINGS_API_URL is not configured; skipping holdings fetch.")
        return []

    url = f"{settings.holdings_api_url.rstrip('/')}/holdings/{scheme_code}"
    headers = {}
    if settings.holdings_api_key:
        headers["Authorization"] = f"Bearer {settings.holdings_api_key}"

    with httpx.Client(timeout=30.0) as client:
        resp = client.get(url, headers=headers)
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        payload = resp.json()

    as_of_raw = payload.get("as_of_date")
    as_of = date.fromisoformat(as_of_raw) if as_of_raw else date.today()

    normalized: list[dict[str, Any]] = []
    for h in payload.get("holdings", []):
        isin = (h.get("isin") or "").strip()
        if not isin:
            continue
        normalized.append(
            {
                "scheme_code": scheme_code,
                "as_of_date": as_of,
                "stock_isin": isin,
                "stock_name": h.get("name", "Unknown").strip(),
                "asset_class": (h.get("asset_class") or "EQUITY").upper(),
                "sector": h.get("sector"),
                "market_cap": h.get("market_cap"),
                "weight_pct": float(h.get("weight_pct", 0.0)),
            }
        )

    return normalized
