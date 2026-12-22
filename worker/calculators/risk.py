import numpy as np
import pandas as pd

from calculators.risk_free import RiskFreeCurve, as_curve

TRADING_DAYS = 252
CALENDAR_DAYS = 365

# A "N-year" metric needs data starting no later than this many days after the window start.
WINDOW_START_TOLERANCE_DAYS = 10
MIN_WINDOW_OBSERVATIONS = 200


def _infer_periods_per_year(index: pd.DatetimeIndex) -> int:
    """Detects 365-day NAV publishers (liquid/overnight) vs 252-day equity/debt funds."""
    if len(index) < 10:
        return TRADING_DAYS
    span_days = (index[-1] - index[0]).days
    if span_days <= 0:
        return TRADING_DAYS
    obs_per_year = len(index) / (span_days / 365.25)
    return CALENDAR_DAYS if obs_per_year > 300 else TRADING_DAYS


def covers_window(index: pd.DatetimeIndex, window_start: pd.Timestamp) -> bool:
    """True when a series starts on/before ``window_start`` (within a small tolerance)."""
    if len(index) == 0:
        return False
    return index[0] <= window_start + pd.Timedelta(days=WINDOW_START_TOLERANCE_DAYS)


def _monthly_geometric_capture(
    fund_nav: pd.Series,
    bench_nav: pd.Series,
) -> tuple[float | None, float | None]:
    """Computes industry-standard monthly geometric Upside & Downside Capture (%)."""
    monthly = pd.concat(
        [
            fund_nav.resample("ME").last().rename("fund"),
            bench_nav.resample("ME").last().rename("bench"),
        ],
        axis=1,
        join="inner",
    ).dropna()

    m_ret = monthly.pct_change().dropna()
    if m_ret.empty:
        return None, None

    def _capture(mask: pd.Series) -> float | None:
        n = int(mask.sum())
        if n == 0:
            return None
        f_geo = float((1.0 + m_ret.loc[mask, "fund"]).prod()) ** (1.0 / n) - 1.0
        b_geo = float((1.0 + m_ret.loc[mask, "bench"]).prod()) ** (1.0 / n) - 1.0
        if b_geo == 0:
            return None
        return round((f_geo / b_geo) * 100.0, 4)

    return _capture(m_ret["bench"] > 0), _capture(m_ret["bench"] < 0)


def compute_capture_ratios_max(
    fund_nav: pd.Series, benchmark_nav: pd.Series | None
) -> dict[str, float | None]:
    """Monthly geometric upside / downside capture (%) over the full common history."""
    empty = {"upside_capture_max": None, "downside_capture_max": None}
    if benchmark_nav is None or benchmark_nav.empty or fund_nav.empty:
        return empty
    aligned = pd.concat(
        [fund_nav.sort_index().rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1, join="inner",
    ).dropna()
    if len(aligned) < 2:
        return empty
    up, down = _monthly_geometric_capture(aligned["fund"], aligned["bench"])
    return {"upside_capture_max": up, "downside_capture_max": down}


# Annualised volatility (fraction) / |beta| below which a ratio is undefined: a constant or
# near-constant NAV would otherwise produce ratios of +-1e5 from floating-point noise.
MIN_VOLATILITY = 1e-5
MIN_ABS_BETA = 1e-3


def _ratio(numerator: float, denominator: float, minimum: float) -> float | None:
    return numerator / denominator if abs(denominator) >= minimum else None


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def compute_risk_metrics(
    fund_nav: pd.Series,
    benchmark_nav: pd.Series | None,
    risk_free_rate: float | RiskFreeCurve = 0.065,
    window_years: int = 3,
) -> dict[str, float | None]:
    """
    Computes 3Y annualized risk ratios.

    Returns are annualized as mean daily return x periods per year (252 or 365, inferred);
    ``risk_free_rate`` is an annual decimal or a ``RiskFreeCurve`` (averaged over the window).
    Metrics are only produced when the fund (and, for benchmark-relative ratios, the aligned
    fund/benchmark series) actually covers the full window.
    benchmark_nav must be a Total Return Index (TRI) series (or a declared proxy).
    """
    empty_result: dict[str, float | None] = {
        "std_dev_3y": None,
        "beta_3y": None,
        "alpha_3y": None,
        "sharpe_3y": None,
        "sortino_3y": None,
        "r_squared_3y": None,
        "upside_capture_3y": None,
        "downside_capture_3y": None,
        "treynor_3y": None,
        "information_ratio_3y": None,
        "tracking_error_3y": None,
    }

    if fund_nav.empty:
        return empty_result

    fund_nav = fund_nav.sort_index().dropna()
    end_date = fund_nav.index[-1]
    cutoff = end_date - pd.DateOffset(years=window_years)

    if not covers_window(fund_nav.index, cutoff):
        return empty_result

    window_fund = fund_nav.loc[cutoff:]
    if len(window_fund) < MIN_WINDOW_OBSERVATIONS:
        return empty_result

    curve = as_curve(risk_free_rate)
    rf = curve.average(window_fund.index)

    periods = _infer_periods_per_year(window_fund.index)
    fund_ret = window_fund.pct_change().dropna()
    daily_rf = rf / periods

    ann_return = float(fund_ret.mean() * periods)
    ann_std = float(fund_ret.std(ddof=1) * np.sqrt(periods))

    # Standard Sortino: downside deviation averaged over ALL observations
    downside_diff = np.minimum(fund_ret - daily_rf, 0.0)
    downside_std = float(np.sqrt(np.mean(downside_diff**2)) * np.sqrt(periods))

    sharpe = _ratio(ann_return - rf, ann_std, MIN_VOLATILITY)
    sortino = _ratio(ann_return - rf, downside_std, MIN_VOLATILITY)

    result = {
        **empty_result,
        "std_dev_3y": _round(ann_std * 100.0),
        "sharpe_3y": _round(sharpe),
        "sortino_3y": _round(sortino),
    }

    if benchmark_nav is None or benchmark_nav.empty:
        return result

    aligned = pd.concat(
        [window_fund.rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1,
        join="inner",
    ).dropna()

    if len(aligned) < MIN_WINDOW_OBSERVATIONS or not covers_window(aligned.index, cutoff):
        return result

    bench_periods = _infer_periods_per_year(aligned.index)
    rets = aligned.pct_change().dropna()
    f_ret = rets["fund"]
    b_ret = rets["bench"]

    bench_var = float(b_ret.var(ddof=1))
    if bench_var <= 0:
        return result

    cov = float(f_ret.cov(b_ret))
    beta = cov / bench_var

    ann_fund = float(f_ret.mean() * bench_periods)
    ann_bench = float(b_ret.mean() * bench_periods)
    alpha = ann_fund - (rf + beta * (ann_bench - rf))

    corr = float(f_ret.corr(b_ret))
    r_squared = (corr**2) * 100.0 if not np.isnan(corr) else None

    active = f_ret - b_ret
    tracking_error = float(active.std(ddof=1) * np.sqrt(bench_periods))
    information_ratio = _ratio(ann_fund - ann_bench, tracking_error, MIN_VOLATILITY)
    treynor = _ratio(ann_fund - rf, beta, MIN_ABS_BETA)

    upside_capture, downside_capture = _monthly_geometric_capture(
        aligned["fund"], aligned["bench"]
    )

    result.update(
        {
            "beta_3y": _round(beta),
            "alpha_3y": _round(alpha * 100.0),
            "r_squared_3y": _round(r_squared),
            "upside_capture_3y": upside_capture,
            "downside_capture_3y": downside_capture,
            "treynor_3y": _round(treynor * 100.0) if treynor is not None else None,
            "information_ratio_3y": _round(information_ratio),
            "tracking_error_3y": _round(tracking_error * 100.0),
        }
    )
    return result
