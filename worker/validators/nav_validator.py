from dataclasses import dataclass
from datetime import date

from core.config import get_settings


@dataclass(frozen=True)
class NavRecord:
    scheme_code: int
    nav_date: date
    nav: float


@dataclass(frozen=True)
class NavAnomaly:
    scheme_code: int
    nav_date: date
    prev_nav: float | None
    incoming_nav: float
    pct_change: float | None


def validate_nav_batch(
    incoming: list[NavRecord],
    latest_known_navs: dict[int, float],
    threshold_pct: float | None = None,
) -> tuple[list[NavRecord], list[NavAnomaly]]:
    """
    Splits incoming NAV records into (valid_records, anomalies).
    latest_known_navs maps scheme_code -> last stored valid NAV in DB.
    """
    limit = threshold_pct if threshold_pct is not None else get_settings().nav_anomaly_threshold_pct
    valid: list[NavRecord] = []
    anomalies: list[NavAnomaly] = []

    for rec in incoming:
        if rec.nav <= 0:
            anomalies.append(
                NavAnomaly(
                    scheme_code=rec.scheme_code,
                    nav_date=rec.nav_date,
                    prev_nav=latest_known_navs.get(rec.scheme_code),
                    incoming_nav=rec.nav,
                    pct_change=None,
                )
            )
            continue

        prev_nav = latest_known_navs.get(rec.scheme_code)
        if prev_nav is not None and prev_nav > 0:
            pct_change = ((rec.nav - prev_nav) / prev_nav) * 100.0
            if abs(pct_change) > limit:
                anomalies.append(
                    NavAnomaly(
                        scheme_code=rec.scheme_code,
                        nav_date=rec.nav_date,
                        prev_nav=prev_nav,
                        incoming_nav=rec.nav,
                        pct_change=round(pct_change, 4),
                    )
                )
                continue

        valid.append(rec)

    return valid, anomalies


@dataclass(frozen=True)
class PendingAnomaly:
    anomaly_id: int
    scheme_code: int
    nav_date: date
    incoming_nav: float


def confirm_pending_anomalies(
    incoming: list[NavRecord],
    pending: dict[int, PendingAnomaly],
    threshold_pct: float | None = None,
) -> tuple[list[NavRecord], list[NavRecord], list[int]]:
    """
    Resolves quarantined NAV jumps that turned out to be genuine.

    A pending anomaly (a > threshold move vs. the last stored NAV) is *confirmed* when a later
    NAV for the same scheme stays within the threshold of the quarantined value, i.e. the new
    price level persisted (face-value change, segregation, genuine crash or rally). Without
    this, every subsequent day would also be quarantined and the series would freeze.

    Returns (remaining_records, confirmed_records, confirmed_anomaly_ids) where
    ``confirmed_records`` contains both the quarantined NAV and the confirming NAV.
    """
    limit = threshold_pct if threshold_pct is not None else get_settings().nav_anomaly_threshold_pct
    remaining: list[NavRecord] = []
    confirmed: list[NavRecord] = []
    confirmed_ids: list[int] = []

    for rec in incoming:
        anomaly = pending.get(rec.scheme_code)
        if (
            anomaly is None
            or rec.nav <= 0
            or anomaly.incoming_nav <= 0
            or rec.nav_date <= anomaly.nav_date
        ):
            remaining.append(rec)
            continue

        drift_pct = abs(rec.nav / anomaly.incoming_nav - 1.0) * 100.0
        if drift_pct <= limit:
            confirmed.append(
                NavRecord(anomaly.scheme_code, anomaly.nav_date, anomaly.incoming_nav)
            )
            confirmed.append(rec)
            confirmed_ids.append(anomaly.anomaly_id)
        else:
            remaining.append(rec)

    return remaining, confirmed, confirmed_ids
