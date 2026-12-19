from datetime import datetime

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import get_settings
from core.logging import get_logger
from validators.nav_validator import NavRecord

logger = get_logger(__name__)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=15))
def fetch_scheme_history(scheme_code: int) -> list[NavRecord]:
    """
    Fetches full historical NAV series for a scheme from MFapi.in.
    """
    base_url = get_settings().mfapi_base_url.rstrip("/")
    url = f"{base_url}/mf/{scheme_code}"

    with httpx.Client(timeout=30.0) as client:
        resp = client.get(url)
        resp.raise_for_status()
        payload = resp.json()

    raw_data = payload.get("data", [])
    records: list[NavRecord] = []

    for row in raw_data:
        try:
            nav_date = datetime.strptime(row["date"], "%d-%m-%Y").date()
            nav_val = float(row["nav"])
            if nav_val > 0:
                records.append(NavRecord(scheme_code=scheme_code, nav_date=nav_date, nav=nav_val))
        except (KeyError, ValueError):
            continue

    logger.info("Fetched %d historical NAV rows for scheme %d.", len(records), scheme_code)
    return records
