import numpy as np
import pandas as pd

from calculators.passive import compute_passive_metrics
from calculators.risk import compute_risk_metrics


def test_identical_fund_and_benchmark_has_beta_one_and_zero_tracking_error() -> None:
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2022-01-01", periods=800)
    daily_rets = rng.normal(loc=0.0005, scale=0.01, size=len(dates))
    nav = pd.Series(100.0 * np.cumprod(1.0 + daily_rets), index=dates)

    risk = compute_risk_metrics(nav, nav, risk_free_rate=0.065)
    assert risk["beta_3y"] == 1.0
    assert risk["r_squared_3y"] == 100.0
    assert risk["alpha_3y"] == 0.0

    passive = compute_passive_metrics(nav, nav)
    assert passive["tracking_error_1y"] == 0.0
    assert passive["tracking_diff_1y"] == 0.0


def test_short_history_returns_none() -> None:
    dates = pd.bdate_range("2026-01-01", periods=50)
    nav = pd.Series(100.0, index=dates)

    risk = compute_risk_metrics(nav, nav)
    assert risk["sharpe_3y"] is None
    assert risk["beta_3y"] is None
