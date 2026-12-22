from datetime import date

import numpy as np
import pandas as pd
import pytest

from calculators.attribution import Position, brinson_fachler
from calculators.factors import compute_factor_exposure
from calculators.peers import compute_peer_ranks
from calculators.portfolio import Holding, compute_portfolio_stats, rating_bucket
from calculators.risk import compute_risk_metrics
from calculators.risk_free import RiskFreeCurve
from calculators.rolling import compute_rolling_returns
from calculators.rolling_risk import compute_rolling_risk


def _random_nav(start: str, periods: int, seed: int, drift: float = 0.0004) -> pd.Series:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=periods)
    rets = rng.normal(drift, 0.01, size=len(dates))
    return pd.Series(100.0 * np.cumprod(1.0 + rets), index=dates)


def test_three_year_metrics_require_three_years_of_history() -> None:
    nav = _random_nav("2025-01-01", 300, seed=1)  # ~14 months: > 200 obs but < 3 years
    res = compute_risk_metrics(nav, nav)
    assert res["sharpe_3y"] is None
    assert res["beta_3y"] is None


def test_treynor_information_ratio_and_tracking_error() -> None:
    bench = _random_nav("2021-01-01", 900, seed=2)
    noise = pd.Series(np.random.default_rng(3).normal(0.0002, 0.002, len(bench)), bench.index)
    fund = bench * np.cumprod(1.0 + noise)
    res = compute_risk_metrics(fund, bench, risk_free_rate=0.06)
    assert res["tracking_error_3y"] > 0
    assert res["information_ratio_3y"] is not None
    assert res["treynor_3y"] is not None
    assert 0.9 < res["beta_3y"] < 1.1


def test_risk_free_curve_forward_fills_and_falls_back() -> None:
    curve = RiskFreeCurve([(date(2024, 1, 1), 7.0), (date(2024, 7, 1), 6.0)], 0.05)
    idx = pd.to_datetime(["2023-12-01", "2024-03-01", "2024-08-01"])
    values = curve.on_dates(idx).tolist()
    assert values == pytest.approx([0.05, 0.07, 0.06])


def test_rolling_risk_series_only_for_full_windows() -> None:
    bench = _random_nav("2019-01-01", 1300, seed=4)
    res = compute_rolling_risk(bench, bench, risk_free_rate=0.06)
    assert res["rolling_beta_3y"], "expected beta points after 3 years"
    first = pd.Timestamp(res["rolling_beta_3y"][0]["date"])
    assert first >= bench.index[0] + pd.DateOffset(years=3)
    assert all(abs(p["value"] - 1.0) < 1e-6 for p in res["rolling_beta_3y"])
    assert all(abs(p["value"]) < 1e-6 for p in res["rolling_tracking_error_1y"])


def test_rolling_returns_cagr_for_constant_growth() -> None:
    dates = pd.date_range("2015-01-01", "2021-01-01", freq="D")
    years = (dates - dates[0]).days / 365.25
    nav = pd.Series(100.0 * (1.10 ** years), index=dates)
    res = compute_rolling_returns(nav, window_years=3)
    assert res["avg_rolling"] == pytest.approx(10.0, abs=0.05)


def test_peer_ranks_quartiles_within_category_and_plan() -> None:
    idx = pd.date_range("2020-01-31", periods=30, freq="ME")
    growth = {1: 0.02, 2: 0.015, 3: 0.01, 4: 0.005, 5: 0.0}
    nav = pd.DataFrame({c: 100 * (1 + g) ** np.arange(len(idx)) for c, g in growth.items()},
                       index=idx)
    meta = pd.DataFrame(
        {"sebi_category": ["Flexi Cap Fund"] * 5, "plan_type": ["DIRECT"] * 5},
        index=pd.Index(list(growth), name="scheme_code"),
    )
    ranks, stats = compute_peer_ranks(nav, meta, min_peers=5)
    latest = [r for r in ranks if r.metric == "TRAILING_1Y" and r.period_end == idx[-1].date()]
    by_code = {r.scheme_code: r for r in latest}
    assert by_code[1].rank == 1 and by_code[1].quartile == 1 and by_code[1].percentile == 100.0
    assert by_code[5].rank == 5 and by_code[5].quartile == 4
    assert any(s.metric == "CAL_YEAR" for s in stats)


def test_portfolio_stats_allocation_ratings_and_style() -> None:
    holdings = [
        Holding("INE000A01011", "A", "EQUITY", 40.0, sector="Banks", market_cap="LARGE",
                pe=10.0, pb=1.5),
        Holding("INE000B01011", "B", "EQUITY", 30.0, sector="IT", market_cap="MID",
                pe=20.0, pb=3.0),
        Holding("IN0020230085", "7.18% GOI 2033", "DEBT", 20.0,
                maturity_date=date(2033, 7, 24), ytm_pct=7.0),
        Holding("NONISIN_X", "TREPS", "CASH", 10.0),
    ]
    stats = compute_portfolio_stats(holdings, date(2026, 11, 30),
                                    previous_weights={"INE000A01011": 50.0},
                                    market_pe=20.0, market_pb=3.0,
                                    previous_returns={"INE000A01011": 0.0})
    assert stats.is_complete
    assert (stats.equity_pct, stats.debt_pct, stats.cash_pct) == (70.0, 20.0, 10.0)
    assert stats.top10_pct == 90.0
    assert stats.breakdowns["credit_rating"] == {"SOV": 20.0}
    assert stats.breakdowns["maturity"] == {"5-10Y": 20.0}
    assert stats.breakdowns["issuer"] == {"Government of India": 20.0}
    assert stats.style_size == "LARGE"  # size score (40*1 + 30*2) / 70 = 1.43
    assert stats.style_value == "VALUE"
    assert stats.portfolio_pe == pytest.approx(70.0 / (40 / 10 + 30 / 20), abs=1e-4)
    assert stats.turnover_est_pct == pytest.approx(0.5 * (10 + 30 + 20))


def test_no_style_box_for_tiny_equity_sleeve() -> None:
    """A liquid fund holding ~1.5 % equity must not be labelled SMALL / VALUE."""
    holdings = [
        Holding("INE000C01011", "Small Co", "EQUITY", 1.5, market_cap="SMALL",
                pe=10.0, pb=1.0),
        Holding("INE000D14AB1", "Some CP", "DEBT", 88.5,
                maturity_date=date(2027, 1, 15), ytm_pct=7.0),
        Holding("NONISIN_Y", "TREPS", "CASH", 10.0),
    ]
    stats = compute_portfolio_stats(holdings, date(2026, 11, 30),
                                    market_pe=20.0, market_pb=3.0)
    assert stats.small_cap_pct == 1.5
    assert stats.style_size is None
    assert stats.style_value is None


def test_rating_buckets() -> None:
    assert rating_bucket("CRISIL AAA") == "AAA"
    assert rating_bucket("ICRA A1+") == "AAA"
    assert rating_bucket("CARE AA+") == "AA"
    assert rating_bucket("BBB-") == "BELOW_A"
    assert rating_bucket(None) == "UNRATED"


def test_factor_regression_recovers_betas() -> None:
    idx = pd.date_range("2018-01-31", periods=48, freq="ME")
    rng = np.random.default_rng(7)
    factors = pd.DataFrame(
        {"MKT_RF": rng.normal(1, 4, 48), "SMB": rng.normal(0, 2, 48)}, index=idx
    )
    fund = 0.5 + 0.2 + 1.1 * factors["MKT_RF"] + 0.4 * factors["SMB"]  # rf = 0.5 %/month
    res = compute_factor_exposure(fund, factors, 0.5, window_months=36)
    assert res is not None
    assert res.exposures["MKT_RF"]["beta"] == pytest.approx(1.1, abs=1e-6)
    assert res.exposures["SMB"]["beta"] == pytest.approx(0.4, abs=1e-6)
    assert res.alpha_annual_pct == pytest.approx(2.4, abs=1e-6)


def test_brinson_effects_sum_to_active_return() -> None:
    fund = [Position("IT", 60.0, 5.0), Position("Banks", 40.0, -2.0)]
    bench = [Position("IT", 30.0, 4.0), Position("Banks", 70.0, 1.0)]
    res = brinson_fachler(fund, bench, fund_weight_total_pct=100.0)
    assert res is not None
    active = res.fund_return_pct - res.benchmark_return_pct
    total = res.allocation_pct + res.selection_pct + res.interaction_pct
    assert total == pytest.approx(active, abs=1e-3)
    assert brinson_fachler(fund[:1], bench, fund_weight_total_pct=100.0) is None  # coverage 60%


def test_weekly_sampling_uses_actual_dates() -> None:
    from calculators.sampling import weekly_last

    idx = pd.to_datetime(["2026-12-14", "2026-12-17", "2026-12-21", "2026-12-22"])  # Mon..Tue
    out = weekly_last(pd.Series([1.0, 2.0, 3.0, 4.0], index=idx))
    # Thursday 17th closes a holiday-shortened week; Tuesday 22nd is the partial current week
    assert [d.strftime("%Y-%m-%d") for d in out.index] == ["2026-12-17", "2026-12-22"]
    assert out.tolist() == [2.0, 4.0]


def test_constant_nav_gives_no_ratios() -> None:
    idx = pd.bdate_range("2021-01-01", periods=900)
    flat = pd.Series(1000.0, index=idx)
    curve = RiskFreeCurve([(date(2021, 1, 1), 6.0), (date(2023, 1, 1), 7.0)], 0.065)
    res = compute_risk_metrics(flat, None, risk_free_rate=curve)
    assert res["sharpe_3y"] is None  # zero volatility: undefined, not +-1e5
    # Sortino stays defined: its downside deviation is measured against the risk-free rate
    assert res["sortino_3y"] is not None and abs(res["sortino_3y"]) < 100
    rolling = compute_rolling_risk(flat, None, risk_free_rate=curve)
    assert rolling["rolling_sharpe_3y"] == []
