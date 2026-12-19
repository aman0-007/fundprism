import numpy as np
import pandas as pd

TRADING_DAYS = 252


def compute_risk_metrics(
    fund_nav: pd.Series,
    benchmark_nav: pd.Series | None,
    risk_free_rate: float = 0.065,
    window_years: int = 3,
) -> dict[str, float | None]:
    """
    Computes 3Y annualized risk ratios using daily returns.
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

    # Require at least ~1 year of data inside the window (min 200 trading days)
    window_fund = fund_nav.loc[cutoff:]
    if len(window_fund) < 200:
        return empty_result

    fund_ret = window_fund.pct_change().dropna()
    daily_rf = risk_free_rate / TRADING_DAYS

    # Standalone fund metrics (do not require benchmark)
    ann_return = float(fund_ret.mean() * TRADING_DAYS)
    ann_std = float(fund_ret.std(ddof=1) * np.sqrt(TRADING_DAYS))

    downside = fund_ret[fund_ret < daily_rf] - daily_rf
    downside_std = (
        float(np.sqrt((downside**2).mean()) * np.sqrt(TRADING_DAYS)) if not downside.empty else 0.0
    )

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

    # Align fund and benchmark on common trading dates
    aligned = pd.concat(
        [window_fund.rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1,
        join="inner",
    ).dropna()

    if len(aligned) < 200:
        return result

    rets = aligned.pct_change().dropna()
    f_ret = rets["fund"]
    b_ret = rets["bench"]

    bench_var = float(b_ret.var(ddof=1))
    if bench_var <= 0:
        return result

    cov = float(f_ret.cov(b_ret))
    beta = cov / bench_var

    ann_fund = float(f_ret.mean() * TRADING_DAYS)
    ann_bench = float(b_ret.mean() * TRADING_DAYS)
    alpha = ann_fund - (risk_free_rate + beta * (ann_bench - risk_free_rate))

    corr = float(f_ret.corr(b_ret))
    r_squared = (corr**2) * 100.0 if not np.isnan(corr) else None

    # Upside & Downside Capture Ratios
    up_days = b_ret > 0
    down_days = b_ret < 0

    upside_capture = (
        (float(f_ret[up_days].mean()) / float(b_ret[up_days].mean())) * 100.0
        if up_days.any() and float(b_ret[up_days].mean()) != 0
        else None
    )
    downside_capture = (
        (float(f_ret[down_days].mean()) / float(b_ret[down_days].mean())) * 100.0
        if down_days.any() and float(b_ret[down_days].mean()) != 0
        else None
    )

    result.update(
        {
            "beta_3y": round(beta, 4),
            "alpha_3y": round(alpha * 100.0, 4),
            "r_squared_3y": round(r_squared, 4) if r_squared is not None else None,
            "upside_capture_3y": round(upside_capture, 4) if upside_capture is not None else None,
            "downside_capture_3y": (
                round(downside_capture, 4) if downside_capture is not None else None
            ),
        }
    )
    return result
