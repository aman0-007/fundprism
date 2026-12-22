from typing import Any

import pandas as pd

from calculators.risk import covers_window
from calculators.sampling import weekly_last


def compute_drawdown(nav: pd.Series) -> dict[str, Any]:
    """
    Computes max_drawdown (%) and the underwater series (weekly points plus the trough day).
    """
    if nav.empty or len(nav) < 2:
        return {"max_drawdown": None, "series": []}

    nav = nav.sort_index().dropna()
    running_max = nav.cummax()
    dd = ((nav - running_max) / running_max) * 100.0

    max_dd = round(float(dd.min()), 4)

    # Downsample to weekly (last trading day of each week) for lightweight JSONB payloads,
    # always keeping the day of the lowest point: a mid-week trough would otherwise vanish.
    weekly_dd = weekly_last(dd)
    trough = dd.idxmin()
    if trough not in weekly_dd.index:
        weekly_dd = pd.concat([weekly_dd, dd.loc[[trough]]]).sort_index()
    series = [
        {"date": dt.strftime("%Y-%m-%d"), "drawdown_pct": round(float(val), 2)}
        for dt, val in weekly_dd.items()
    ]

    return {"max_drawdown": max_dd, "series": series}


def max_drawdown_over(nav: pd.Series, years: int = 3) -> float | None:
    """
    Max drawdown (%) within the trailing ``years`` (peaks before the window are ignored).
    None when the history does not cover the window.
    """
    nav = nav.sort_index().dropna()
    if len(nav) < 2:
        return None
    cutoff = nav.index[-1] - pd.DateOffset(years=years)
    if not covers_window(nav.index, cutoff):
        return None
    window = nav.loc[cutoff:]
    dd = (window / window.cummax() - 1.0) * 100.0
    return round(float(dd.min()), 4)
