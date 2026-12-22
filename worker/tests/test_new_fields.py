"""New metrics and series (backend_changes.md, section 1 'Add' items and section 4)."""

import numpy as np
import pandas as pd
import pytest

from calculators.drawdown import max_drawdown_over
from calculators.portfolio import Holding, compute_portfolio_stats, style_weights
from calculators.returns import compute_trailing_returns
from calculators.risk import compute_capture_ratios_max
from calculators.rolling_risk import compute_rolling_risk, compute_rolling_volatility


def _growth_nav(years: int, annual: float) -> pd.Series:
    dates = pd.date_range(end="2026-12-18", periods=int(365 * years) + 1, freq="D")
    days = (dates - dates[0]).days
    return pd.Series(100.0 * (1.0 + annual) ** (days / 365.25), index=dates)


def test_one_year_is_plain_and_longer_periods_are_cagr() -> None:
    res = compute_trailing_returns(_growth_nav(11, 0.10))
    for key in ("ret_2y", "ret_3y", "ret_5y", "ret_7y", "ret_10y"):
        assert res[key] == pytest.approx(10.0, abs=0.05), key
    # Plain 1Y return over 365 days, not annualized from 366.
    assert res["ret_1y"] == pytest.approx((1.10 ** (365 / 365.25) - 1.0) * 100.0, abs=1e-3)
    young = compute_trailing_returns(_growth_nav(3, 0.10))
    assert young["ret_5y"] is None and young["ret_7y"] is None and young["ret_10y"] is None


def test_max_drawdown_3y_ignores_older_crashes() -> None:
    nav = _growth_nav(6, 0.08)
    nav.loc["2021-03-01":"2021-03-20"] *= 0.6  # crash 5+ years ago
    nav.loc["2025-06-02":"2025-06-10"] *= 0.9  # -10% within the last 3 years
    assert max_drawdown_over(nav, 3) == pytest.approx(-10.0, abs=0.05)  # 8% drift inside
    assert max_drawdown_over(_growth_nav(2, 0.08), 3) is None


def test_capture_over_full_history() -> None:
    bench = _growth_nav(5, 0.0) * (1.0 + 0.05 * np.sin(np.arange(int(365 * 5) + 1) / 30.0))
    res = compute_capture_ratios_max(bench, bench)
    assert res == {"upside_capture_max": 100.0, "downside_capture_max": 100.0}
    assert compute_capture_ratios_max(bench, None)["upside_capture_max"] is None


def test_rolling_volatility_series() -> None:
    rng = np.random.default_rng(3)
    dates = pd.bdate_range("2020-01-01", "2024-12-31")
    nav = pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0, 0.01, len(dates))), index=dates)
    one = compute_rolling_volatility(nav, 1)
    assert one and set(one[0]) == {"date", "value"}
    assert 12.0 < one[-1]["value"] < 20.0  # ~1% daily -> ~16% a year
    three = compute_rolling_risk(nav, None)["rolling_volatility_3y"]
    assert pd.Timestamp(three[0]["date"]) >= dates[0] + pd.DateOffset(years=3)


def test_style_weights_per_stock() -> None:
    holdings = [
        Holding("A", "a", "EQUITY", 40.0, market_cap="LARGE", pe=10.0, pb=1.0),  # value
        Holding("B", "b", "EQUITY", 30.0, market_cap="MID", pe=40.0, pb=8.0),    # growth
        Holding("C", "c", "EQUITY", 20.0, market_cap="SMALL", pe=20.0, pb=3.0),  # blend
        Holding("D", "d", "EQUITY", 5.0),                                         # unknown
        Holding("X", "cash", "CASH", 5.0),
    ]
    weights = style_weights([h for h in holdings if h.asset_class == "EQUITY"], 20.0, 3.0)
    assert weights == {"LARGE|VALUE": 40.0, "MID|GROWTH": 30.0, "SMALL|BLEND": 20.0}
    stats = compute_portfolio_stats(holdings, pd.Timestamp("2026-11-30").date(),
                                    market_pe=20.0, market_pb=3.0)
    assert stats.breakdowns["style"] == weights
