"""Small helpers for aligning and reshaping time series payloads."""

from bisect import bisect_right
from datetime import date
from typing import Any


def as_points(
    rows: list[dict[str, Any]], date_key: str, value_key: str
) -> list[tuple[date, float]]:
    return [(r[date_key], float(r[value_key])) for r in rows if r[value_key] is not None]


def value_on_or_before(
    points: list[tuple[date, float]], target: date, max_lag_days: int = 7
) -> float | None:
    dates = [d for d, _ in points]
    pos = bisect_right(dates, target) - 1
    if pos < 0 or (target - points[pos][0]).days > max_lag_days:
        return None
    return points[pos][1]


def weekly_sample(points: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """Last point of each ISO week (keeps the final point)."""
    out: dict[tuple[int, int], tuple[date, float]] = {}
    for d, v in points:
        iso = d.isocalendar()
        out[(iso[0], iso[1])] = (d, v)
    return list(out.values())


def dated_values(series: list[dict[str, Any]] | None, value_key: str) -> list[dict[str, Any]]:
    """Converts stored [{date, <value_key>}] chart series to [{date, value}]."""
    return [
        {"date": p["date"], "value": p[value_key]}
        for p in (series or [])
        if p.get(value_key) is not None
    ]
