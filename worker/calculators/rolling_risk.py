from typing import Any

import numpy as np
import pandas as pd

from calculators.risk import MIN_VOLATILITY, _infer_periods_per_year
from calculators.risk_free import RiskFreeCurve, as_curve
from calculators.sampling import weekly_last

# Minimum share of the expected observations a rolling window must contain.
_MIN_FILL_RATIO = 0.8


def _weekly_points(series: pd.Series, key: str, digits: int = 4) -> list[dict[str, Any]]:
    weekly = weekly_last(series.replace([np.inf, -np.inf], np.nan))
    return [
        {"date": dt.strftime("%Y-%m-%d"), key: round(float(val), digits)}
        for dt, val in weekly.items()
    ]


def _full_windows(rets: pd.Series | pd.DataFrame, years: int, periods: int) -> pd.Series:
    """Boolean mask: True where a trailing ``years`` window is fully populated."""
    window = f"{int(round(365.25 * years))}D"
    counts = rets.iloc[:, 0] if isinstance(rets, pd.DataFrame) else rets
    obs = counts.rolling(window).count()
    started = rets.index >= rets.index[0] + pd.DateOffset(years=years)
    return (obs >= _MIN_FILL_RATIO * periods * years) & started


def compute_rolling_volatility(nav: pd.Series, window_years: int) -> list[dict[str, Any]]:
    """Rolling annualized volatility of daily returns (%), weekly points, full windows only."""
    nav = nav.sort_index().dropna()
    rets = nav.pct_change().dropna()
    if len(rets) < 30:
        return []
    periods = _infer_periods_per_year(nav.index)
    window = f"{int(round(365.25 * window_years))}D"
    vol = (rets.rolling(window).std(ddof=1) * np.sqrt(periods) * 100.0).where(
        _full_windows(rets, window_years, periods)
    )
    return _weekly_points(vol, "value")


def compute_rolling_risk(
    fund_nav: pd.Series,
    benchmark_nav: pd.Series | None,
    risk_free_rate: float | RiskFreeCurve = 0.065,
    window_years: int = 3,
    tracking_window_years: int = 1,
) -> dict[str, list[dict[str, Any]]]:
    """
    Rolling risk-adjusted series, sampled weekly (last trading day of each week):

    - ``rolling_sharpe_3y``           (ratio)
    - ``rolling_volatility_3y``       (% p.a.)
    - ``rolling_alpha_3y``            (% p.a., Jensen's alpha vs benchmark)
    - ``rolling_beta_3y``             (ratio)
    - ``rolling_tracking_error_1y``   (% p.a.)

    Uses calendar-time windows and emits a point only when the window is fully covered.
    """
    result: dict[str, list[dict[str, Any]]] = {
        "rolling_sharpe_3y": [],
        "rolling_volatility_3y": [],
        "rolling_alpha_3y": [],
        "rolling_beta_3y": [],
        "rolling_tracking_error_1y": [],
    }
    if fund_nav.empty or len(fund_nav) < 30:
        return result

    fund_nav = fund_nav.sort_index().dropna()
    periods = _infer_periods_per_year(fund_nav.index)
    curve = as_curve(risk_free_rate)
    window = f"{int(round(365.25 * window_years))}D"

    fund_ret = fund_nav.pct_change().dropna()
    if fund_ret.empty:
        return result
    rf_annual = curve.on_dates(fund_ret.index).rolling(window).mean()

    mean_ann = fund_ret.rolling(window).mean() * periods
    std_ann = fund_ret.rolling(window).std(ddof=1) * np.sqrt(periods)
    sharpe = ((mean_ann - rf_annual) / std_ann).where(
        _full_windows(fund_ret, window_years, periods) & (std_ann >= MIN_VOLATILITY)
    )
    result["rolling_sharpe_3y"] = _weekly_points(sharpe, "value")
    full = _full_windows(fund_ret, window_years, periods)
    result["rolling_volatility_3y"] = _weekly_points((std_ann * 100.0).where(full), "value")

    if benchmark_nav is None or benchmark_nav.empty:
        return result

    aligned = pd.concat(
        [fund_nav.rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1,
        join="inner",
    ).dropna()
    rets = aligned.pct_change().dropna()
    if len(rets) < 30:
        return result

    b_periods = _infer_periods_per_year(aligned.index)
    f, b = rets["fund"], rets["bench"]
    rf_b = curve.on_dates(rets.index).rolling(window).mean()

    full = _full_windows(rets, window_years, b_periods)
    beta = (f.rolling(window).cov(b) / b.rolling(window).var(ddof=1)).where(full)
    ann_f = f.rolling(window).mean() * b_periods
    ann_b = b.rolling(window).mean() * b_periods
    alpha = ((ann_f - (rf_b + beta * (ann_b - rf_b))) * 100.0).where(full)

    te_window = f"{int(round(365.25 * tracking_window_years))}D"
    te_full = _full_windows(rets, tracking_window_years, b_periods)
    tracking_error = ((f - b).rolling(te_window).std(ddof=1) * np.sqrt(b_periods) * 100.0).where(
        te_full
    )

    result["rolling_beta_3y"] = _weekly_points(beta, "value")
    result["rolling_alpha_3y"] = _weekly_points(alpha, "value")
    result["rolling_tracking_error_1y"] = _weekly_points(tracking_error, "value")
    return result
