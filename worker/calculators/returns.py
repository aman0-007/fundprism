from typing import Any

import pandas as pd


def _nav_on_or_before(
    nav: pd.Series, target_date: pd.Timestamp
) -> tuple[pd.Timestamp, float] | None:
    """Finds the latest available NAV on or before target_date (handles Indian holidays)."""
    subset = nav.loc[:target_date]
    if subset.empty:
        return None
    return subset.index[-1], float(subset.iloc[-1])


def compute_trailing_returns(nav: pd.Series) -> dict[str, float | None]:
    """
    Computes 1W, 1M, 3M, 6M, 1Y (plain %) and 2Y, 3Y, 5Y, 7Y, 10Y, Inception (CAGR %).
    Returns None for periods longer than the fund's history.
    """
    keys = [
        "ret_1w",
        "ret_1m",
        "ret_3m",
        "ret_6m",
        "ret_1y",
        "ret_2y",
        "ret_3y",
        "ret_5y",
        "ret_7y",
        "ret_10y",
        "ret_inception",
    ]
    if nav.empty or len(nav) < 2:
        return {k: None for k in keys}

    nav = nav.sort_index().dropna()
    end_date = nav.index[-1]
    end_val = float(nav.iloc[-1])
    start_date = nav.index[0]
    start_val = float(nav.iloc[0])

    # Plain returns (up to 1 year)
    abs_offsets = {
        "ret_1w": pd.DateOffset(weeks=1),
        "ret_1m": pd.DateOffset(months=1),
        "ret_3m": pd.DateOffset(months=3),
        "ret_6m": pd.DateOffset(months=6),
        "ret_1y": pd.DateOffset(years=1),
    }

    results: dict[str, float | None] = {}
    for key, offset in abs_offsets.items():
        target = end_date - offset
        if target < start_date:
            results[key] = None
            continue
        found = _nav_on_or_before(nav, target)
        if not found or found[1] <= 0:
            results[key] = None
        else:
            results[key] = round(((end_val / found[1]) - 1.0) * 100.0, 4)

    # Annualized CAGR (more than 1 year)
    cagr_years = {"ret_2y": 2, "ret_3y": 3, "ret_5y": 5, "ret_7y": 7, "ret_10y": 10}
    for key, years in cagr_years.items():
        target = end_date - pd.DateOffset(years=years)
        if target < start_date:
            results[key] = None
            continue
        found = _nav_on_or_before(nav, target)
        if not found or found[1] <= 0:
            results[key] = None
        else:
            actual_years = (end_date - found[0]).days / 365.25
            cagr = ((end_val / found[1]) ** (1.0 / actual_years) - 1.0) * 100.0
            results[key] = round(cagr, 4)

    # Since Inception
    total_days = (end_date - start_date).days
    if total_days <= 0 or start_val <= 0:
        results["ret_inception"] = None
    elif total_days < 365:
        results["ret_inception"] = round(((end_val / start_val) - 1.0) * 100.0, 4)
    else:
        years = total_days / 365.25
        results["ret_inception"] = round(((end_val / start_val) ** (1.0 / years) - 1.0) * 100.0, 4)

    return results


def compute_monthly_heatmap(nav: pd.Series) -> list[dict[str, Any]]:
    """
    Returns month-by-month percentage returns for the calendar heatmap.
    Format: [{"year": 2025, "month": 1, "return_pct": 2.34}, ...]
    """
    if nav.empty or len(nav) < 2:
        return []

    nav = nav.sort_index().dropna()
    monthly_nav = nav.resample("ME").last().dropna()
    monthly_ret = monthly_nav.pct_change().dropna() * 100.0

    return [
        {
            "year": int(dt.year),
            "month": int(dt.month),
            "return_pct": round(float(val), 2),
        }
        for dt, val in monthly_ret.items()
    ]

def compute_calendar_returns(nav: pd.Series) -> list[dict[str, float | int | bool]]:
    """
    Computes calendar-year returns (e.g. 2014..2026) as percentages.
    Flags the latest year with is_ytd=True if the latest NAV is before Dec 25.
    """
    if nav.empty or len(nav) < 2:
        return []

    nav = nav.sort_index().dropna()
    last_date = nav.index[-1]
    year_end = nav.resample("YE").last().dropna()
    if len(year_end) < 2:
        return []

    pct_changes = year_end.pct_change().dropna() * 100.0
    return [
        {
            "year": int(dt.year),
            "return_pct": round(float(val), 2),
            "is_ytd": (dt.year == last_date.year and (last_date.month < 12 or last_date.day < 25)),
        }
        for dt, val in pct_changes.items()
    ]