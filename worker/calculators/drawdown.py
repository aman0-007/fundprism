from typing import Any

import pandas as pd


def compute_drawdown(nav: pd.Series) -> dict[str, Any]:
    """
    Computes max_drawdown (%) and underwater series for Apache ECharts.
    """
    if nav.empty or len(nav) < 2:
        return {"max_drawdown": None, "series": []}

    nav = nav.sort_index().dropna()
    running_max = nav.cummax()
    dd = ((nav - running_max) / running_max) * 100.0

    max_dd = round(float(dd.min()), 4)

    # Downsample to weekly (Friday) for lightweight JSONB chart payloads
    weekly_dd = dd.resample("W-FRI").last().dropna()
    series = [
        {"date": dt.strftime("%Y-%m-%d"), "drawdown_pct": round(float(val), 2)}
        for dt, val in weekly_dd.items()
    ]

    return {"max_drawdown": max_dd, "series": series}
