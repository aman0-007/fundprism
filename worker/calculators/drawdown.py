from typing import Any

import pandas as pd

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
