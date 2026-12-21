import numpy as np
import pandas as pd

TRADING_DAYS = 252
CALENDAR_DAYS = 365


def _infer_periods_per_year(index: pd.DatetimeIndex) -> int:
    """Detects 365-day NAV publishers (liquid/overnight) vs 252-day equity/debt funds."""
    if len(index) < 10:
        return TRADING_DAYS
    span_days = (index[-1] - index[0]).days
    if span_days <= 0:
        return TRADING_DAYS
    obs_per_year = len(index) / (span_days / 365.25)
    return CALENDAR_DAYS if obs_per_year > 300 else TRADING_DAYS


def _monthly_geometric_capture(
    fund_nav: pd.Series,
    bench_nav: pd.Series,
) -> tuple[float | None, float | None]:
    """Computes industry-standard monthly geometric Upside & Downside Capture (%)."""
    monthly = pd.concat(
        [
            fund_nav.resample("ME").last().rename("fund"), 
            bench_nav.resample("ME").last().rename("bench")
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


def compute_risk_metrics(
    fund_nav: pd.Series,
    benchmark_nav: pd.Series | None,
    risk_free_rate: float = 0.065,
    window_years: int = 3,
) -> dict[str, float | None]:
    """
    Computes 3Y annualized risk ratios.
    benchmark_nav must be a Total Return Index (TRI) series.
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
    }

    if fund_nav.empty:
        return empty_result

    fund_nav = fund_nav.sort_index().dropna()
    end_date = fund_nav.index[-1]
    cutoff = end_date - pd.DateOffset(years=window_years)

    window_fund = fund_nav.loc[cutoff:]
    if len(window_fund) < 200:
        return empty_result

    periods = _infer_periods_per_year(window_fund.index)
    fund_ret = window_fund.pct_change().dropna()
    daily_rf = risk_free_rate / periods

    ann_return = float(fund_ret.mean() * periods)
    ann_std = float(fund_ret.std(ddof=1) * np.sqrt(periods))

    # Standard Sortino: downside deviation averaged over ALL observations
    downside_diff = np.minimum(fund_ret - daily_rf, 0.0)
    downside_std = float(np.sqrt(np.mean(downside_diff**2)) * np.sqrt(periods))

    sharpe = (ann_return - risk_free_rate) / ann_std if ann_std > 0 else None
    sortino = (ann_return - risk_free_rate) / downside_std if downside_std > 0 else None

    result = {
        **empty_result,
        "std_dev_3y": round(ann_std * 100.0, 4),
        "sharpe_3y": round(sharpe, 4) if sharpe is not None else None,
        "sortino_3y": round(sortino, 4) if sortino is not None else None,
    }

    if benchmark_nav is None or benchmark_nav.empty:
        return result

    aligned = pd.concat(
        [window_fund.rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1,
        join="inner",
    ).dropna()

    if len(aligned) < 200:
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
    alpha = ann_fund - (risk_free_rate + beta * (ann_bench - risk_free_rate))

    corr = float(f_ret.corr(b_ret))
    r_squared = (corr**2) * 100.0 if not np.isnan(corr) else None

    upside_capture, downside_capture = _monthly_geometric_capture(
        aligned["fund"], aligned["bench"]
    )

    result.update(
        {
            "beta_3y": round(beta, 4),
            "alpha_3y": round(alpha * 100.0, 4),
            "r_squared_3y": round(r_squared, 4) if r_squared is not None else None,
            "upside_capture_3y": upside_capture,
            "downside_capture_3y": downside_capture,
        }
    )
    return result