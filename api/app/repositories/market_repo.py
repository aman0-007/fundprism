from datetime import date
from typing import Any

from app.repositories.common import fetch_all


def get_yield_curve(as_of: date | None) -> list[dict[str, Any]]:
    """Points of the latest curve on/before ``as_of`` (latest overall when None)."""
    return fetch_all(
        """
        SELECT curve_date, maturity_yrs, yield_pct, source
        FROM yield_curve
        WHERE curve_date = (
            SELECT MAX(curve_date) FROM yield_curve
            WHERE %(as_of)s::date IS NULL OR curve_date <= %(as_of)s::date
        )
        ORDER BY maturity_yrs;
        """,
        {"as_of": as_of},
    )
