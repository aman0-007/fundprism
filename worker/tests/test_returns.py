import pandas as pd

from calculators.drawdown import compute_drawdown
from calculators.returns import compute_trailing_returns


def test_trailing_returns_exact_doubling_in_one_year() -> None:
    dates = pd.date_range("2024-01-01", "2025-01-01", freq="D")
    nav = pd.Series(100.0, index=dates)
    nav.iloc[-1] = 200.0

    res = compute_trailing_returns(nav)
    assert res["ret_1y"] is not None
    assert 99.0 <= res["ret_1y"] <= 101.0
    assert res["ret_3y"] is None  # History is only 1 year


def test_drawdown_detects_50_pct_crash() -> None:
    dates = pd.date_range("2025-01-01", periods=5, freq="D")
    nav = pd.Series([100.0, 120.0, 60.0, 90.0, 120.0], index=dates)

    res = compute_drawdown(nav)
    assert res["max_drawdown"] == -50.0
