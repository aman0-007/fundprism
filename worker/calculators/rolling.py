from typing import Any

import pandas as pd

from calculators.sampling import weekly_last


def compute_rolling_returns(nav: pd.Series, window_years: int = 3) -> dict[str, Any]:
    """
    Computes rolling CAGR (%) over exact calendar-date windows (1Y, 3Y, 5Y).
    Handles market holidays and 365-day NAV publishers accurately.
    """
    empty: dict[str, Any] = {
        "avg_rolling": None,
        "min_rolling": None,
        "max_rolling": None,
        "series": [],
    }

    if nav.empty:
        return empty

    nav = nav.sort_index().dropna()
    if len(nav) < 2 or (nav.index[-1] - nav.index[0]).days < int(window_years * 365):
        return empty

    df = nav.rename("nav").reset_index()
    df = df.rename(columns={df.columns[0]: "date"})
    df["target_date"] = df["date"] - pd.DateOffset(years=window_years)

    lookup = df[["date", "nav"]].rename(columns={"date": "base_date", "nav": "base_nav"})
    merged = pd.merge_asof(
        df,
        lookup,
        left_on="target_date",
        right_on="base_date",
        direction="backward",
        tolerance=pd.Timedelta(days=15),
    ).dropna(subset=["base_nav"])

    merged = merged[merged["base_nav"] > 0]
    if merged.empty:
        return empty

    actual_years = (merged["date"] - merged["base_date"]).dt.days / 365.25
    rolling_cagr = (((merged["nav"] / merged["base_nav"]) ** (1.0 / actual_years)) - 1.0) * 100.0
    rolling_series = pd.Series(rolling_cagr.values, index=merged["date"]).dropna()

    if rolling_series.empty:
        return empty

    # Weekly downsample for lightweight JSONB chart payloads
    weekly_rolling = weekly_last(rolling_series)
    series = [
        {"date": dt.strftime("%Y-%m-%d"), "rolling_cagr": round(float(val), 2)}
        for dt, val in weekly_rolling.items()
    ]

    return {
        "avg_rolling": round(float(rolling_series.mean()), 4),
        "min_rolling": round(float(rolling_series.min()), 4),
        "max_rolling": round(float(rolling_series.max()), 4),
        "series": series,
    }