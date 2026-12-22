from datetime import date

import numpy as np
import pandas as pd
import pytest

from calculators.derived_reference import (
    CapIndexSets,
    constituents_from_holdings,
    factor_spreads,
    market_cap_classes,
    risk_free_from_liquid_nav,
)
from calculators.factors import compute_factor_exposure
from domain.benchmarks import PASSIVE_RULES, ProxyCandidate, choose_proxy_funds
from domain.factors import FactorSpec


def _rule_for(name: str) -> str | None:
    return next((r.code for r in PASSIVE_RULES if r.matches(name)), None)


def test_passive_rules_for_new_indices() -> None:
    assert _rule_for("Axis Nifty 500 Index Fund - Direct Plan - Growth") == "NIFTY500_TRI"
    assert _rule_for("Axis Nifty500 Value 50 Index Fund") == "NIFTY500_VALUE50_TRI"
    assert _rule_for("HDFC NIFTY500 Multicap 50:25:25 Index Fund") == (
        "NIFTY500_MULTICAP_502525_TRI"
    )
    assert _rule_for("BANDHAN NIFTY200 MOMENTUM 30 INDEX FUND") == "NIFTY200_MOMENTUM30_TRI"
    assert _rule_for("HDFC NIFTY LargeMidcap 250 Index Fund") == "NIFTY_LARGEMIDCAP250_TRI"
    assert _rule_for("Edelweiss Nifty LargeMidcap250 Plus 8-13yr G-Sec 70:30 Index Fund") is None
    assert _rule_for("HDFC NIFTY100 Low Volatility 30 Index Fund") == "NIFTY100_LOWVOL30_TRI"
    assert _rule_for("HDFC NIFTY 100 Index Fund") == "NIFTY100_TRI"
    assert _rule_for("HDFC NIFTY 100 Equal Weight Index Fund") is None


def test_choose_proxy_prefers_longest_history() -> None:
    cands = [
        ProxyCandidate(1, "A Nifty 100 Index Fund", date(2021, 1, 1), 1200),
        ProxyCandidate(2, "B Nifty 100 Index Fund", date(2019, 10, 1), 1700),
        ProxyCandidate(3, "C Nifty 100 Index Fund", date(2018, 1, 1), 100),  # too short
        ProxyCandidate(4, "D Nifty 100 Equal Weight Index", date(2015, 1, 1), 2500),
    ]
    chosen = choose_proxy_funds(cands, {"NIFTY100_TRI"})
    assert chosen["NIFTY100_TRI"].scheme_code == 2
    assert choose_proxy_funds(cands, {"NIFTY500_TRI"}) == {}


def test_risk_free_from_liquid_nav() -> None:
    idx = pd.bdate_range("2024-01-01", "2024-12-31")
    days = (idx - idx[0]).days.to_numpy()
    nav = pd.Series(1000.0 * (1.07 ** (days / 365.0)), index=idx)  # 7 % a year
    rates = risk_free_from_liquid_nav(nav)
    assert rates[0][0] >= date(2024, 4, 1)  # needs 91 days of history
    assert all(r == pytest.approx(7.0, abs=0.01) for _, r in rates)
    assert rates[-1][0] == date(2024, 12, 31)


def test_factor_spreads_with_fallback_legs() -> None:
    idx = pd.date_range("2024-01-31", periods=4, freq="ME")
    index_ret = pd.DataFrame(
        {"NIFTY50_TRI": [1.0, 2.0, -1.0, 0.5], "NIFTY_SMALLCAP250_TRI": [3.0, 1.0, -4.0, 2.0]},
        index=idx,
    )
    rf = pd.Series([0.5] * 4, index=idx)
    specs = [
        FactorSpec("MKT_RF", "", ("NIFTY500_TRI", "NIFTY50_TRI"), ("RF",)),
        FactorSpec("SMB", "", ("NIFTY_SMALLCAP250_TRI",), ("NIFTY100_TRI", "NIFTY50_TRI")),
        FactorSpec("HML", "", ("NIFTY500_VALUE50_TRI",), ("NIFTY500_TRI",)),
    ]
    out = factor_spreads(index_ret, rf, specs)
    assert list(out.columns) == ["MKT_RF", "SMB"]
    assert out["MKT_RF"].tolist() == [0.5, 1.5, -1.5, 0.0]
    assert out["SMB"].tolist() == [2.0, -1.0, -3.0, 1.5]


def test_market_cap_classes_and_residual_small() -> None:
    large = {f"INE{i:03d}L" for i in range(100)}
    mid = {f"INE{i:03d}M" for i in range(150)}
    sets = CapIndexSets((("NIFTY100_TRI",),), (("NIFTY_MIDCAP150_TRI",),), ())
    classes = market_cap_classes(
        {"NIFTY100_TRI": large, "NIFTY_MIDCAP150_TRI": mid},
        sets,
        domestic_equity_isins={"INE999X", "US0378331005", "INE000L"},
    )
    assert classes["INE000L"] == "LARGE" and classes["INE000M"] == "MID"
    assert classes["INE999X"] == "SMALL"  # outside the top 250 -> small by SEBI definition
    assert "US0378331005" not in classes
    partial = market_cap_classes({"NIFTY100_TRI": set(list(large)[:50])}, sets, {"INE999X"})
    assert "INE999X" not in partial  # universes incomplete: no residual inference


def test_constituents_from_index_fund_holdings() -> None:
    rows = constituents_from_holdings([
        {"stock_isin": "INE1", "stock_name": "A", "asset_class": "EQUITY", "weight_pct": 60.0},
        {"stock_isin": "INE2", "stock_name": "B", "asset_class": "EQUITY", "weight_pct": 38.0},
        {"stock_isin": "NONISIN_x", "stock_name": "TREPS", "asset_class": "CASH",
         "weight_pct": 2.0},
    ])
    assert [r["isin"] for r in rows] == ["INE1", "INE2"]
    assert sum(r["weight_pct"] for r in rows) == pytest.approx(100.0, abs=1e-3)


def test_factor_regression_ignores_short_factor() -> None:
    idx = pd.date_range("2018-01-31", periods=48, freq="ME")
    rng = np.random.default_rng(1)
    mkt = pd.Series(rng.normal(1, 4, 48), index=idx)
    short = pd.Series(rng.normal(0, 2, 48), index=idx).iloc[-12:]  # only 12 months
    fund = 0.5 + 1.2 * mkt
    res = compute_factor_exposure(fund, pd.DataFrame({"MKT_RF": mkt, "WML": short}), 0.5, 36)
    assert res is not None and res.n_observations == 36
    assert set(res.exposures) == {"MKT_RF"}
    assert res.exposures["MKT_RF"]["beta"] == pytest.approx(1.2, abs=1e-6)


def test_partial_or_sampled_disclosure_gives_no_constituents() -> None:
    partial = [{"stock_isin": f"INE{i}", "stock_name": "x", "asset_class": "EQUITY",
                "weight_pct": 1.7} for i in range(20)]  # 34 % of NAV
    assert constituents_from_holdings(partial) == []
    sampled = [{"stock_isin": f"INE{i}", "stock_name": "x", "asset_class": "EQUITY",
                "weight_pct": 100 / 75} for i in range(75)]
    assert constituents_from_holdings(sampled, expected_count=500) == []
    assert len(constituents_from_holdings(sampled, expected_count=75)) == 75


def test_factor_leg_falls_back_month_by_month() -> None:
    idx = pd.date_range("2024-01-31", periods=3, freq="ME")
    index_ret = pd.DataFrame(
        {"NIFTY500_TRI": [np.nan, 2.0, 3.0], "NIFTY50_TRI": [1.0, 9.0, 9.0]}, index=idx
    )
    spec = FactorSpec("MKT_RF", "", ("NIFTY500_TRI", "NIFTY50_TRI"), ("RF",))
    out = factor_spreads(index_ret, pd.Series(0.0, index=idx), [spec])
    assert out["MKT_RF"].tolist() == [1.0, 2.0, 3.0]  # Nifty 50 only before Nifty 500 exists
