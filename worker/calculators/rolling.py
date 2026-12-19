from typing import Any

import pandas as pd


def compute_rolling_returns(nav: pd.Series, window_years: int = 3) -> dict[str, Any]:
    """
    Computes rolling CAGR over overlapping windows (default 3Y).
    Uses ~252 trading days per year.
    """
    window_days = window_years * 252
    if nav.empty or len(nav) <= window_days:
        return {
            "avg_rolling": None,
            "min_rolling": None,
            "max_rolling": None,
            "series": [],
        }

    nav = nav.sort_index().dropna()
    shifted = nav.shift(window_days)
    rolling_cagr = (((nav / shifted) ** (1.0 / window_years)) - 1.0) * 100.0
    rolling_cagr = rolling_cagr.dropna()

    if rolling_cagr.empty:
        return {
            "avg_rolling": None,
            "min_rolling": None,
            "max_rolling": None,
            "series": [],
        }

    # Weekly downsample for chart rendering
    weekly_rolling = rolling_cagr.resample("W-FRI").last().dropna()
    series = [
        {"date": dt.strftime("%Y-%m-%d"), "rolling_cagr": round(float(val), 2)}
        for dt, val in weekly_rolling.items()
    ]

    return {
        "avg_rolling": round(float(rolling_cagr.mean()), 4),
        "min_rolling": round(float(rolling_cagr.min()), 4),
        "max_rolling": round(float(rolling_cagr.max()), 4),
        "series": series,
    }
