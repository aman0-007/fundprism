"""Tests for the v2 corrections (backend_changes.md, section 3)."""

import math
import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import cache
from app.main import app
from app.repositories import performance_repo, portfolio_repo, tools_repo
from app.routes.tools import simulate_investment
from app.services import fund_facts, performance
from app.services.analytics import compute_fund_analytics
from app.services.tax_rules import tax_rules_for

# Present in both the full and the limited (5-AMC) bootstrap; see BACKEND_GUIDE.md.
FUND = 118989  # HDFC Mid Cap Fund - Direct Growth


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self.store[key] = value


def _peer_rows(n: int) -> list[dict]:
    rows = []
    for i in range(n):
        row = {c: None for c in performance_repo.PEER_MEDIAN_COLUMNS}
        row.update(scheme_code=i + 1, scheme_name=f"F{i}", amc_name="A", aum_cr=None,
                   as_of_date=date(2026, 12, 19), rn=i + 1, ret_3y=float(100 - i),
                   ret_1y=float(i))
        rows.append(row)
    return rows


def test_f1_peer_median_uses_whole_category(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _peer_rows(100)
    monkeypatch.setattr(performance_repo, "get_fund_context", lambda _c: {
        "sebi_category": "Flexi Cap Fund", "plan_type": "DIRECT"})
    monkeypatch.setattr(performance_repo, "get_category_peer_metrics", lambda *_a: rows)
    small = performance.build_peer_comparison(50, 10)
    large = performance.build_peer_comparison(50, 500)
    assert small["category_median"] == large["category_median"]
    assert small["peer_count"] == large["peer_count"] == 100
    assert small["category_median"]["ret_1y"] == 49.5
    assert len(small["peers"]) == 11 and small["peers"][-1]["is_self"]  # top 10 + self
    assert len(large["peers"]) == 100


def test_f2_sip_series_ends_on_valuation_date() -> None:
    start = date(2024, 1, 1)
    rows = [{"nav_date": start + timedelta(days=i), "nav": 10.0 + i * 0.01}
            for i in range(0, 200) if (start + timedelta(days=i)).weekday() < 5]
    for mode in ("SIP", "LUMPSUM"):
        result = simulate_investment(rows, mode, 1000.0)
        last = result["series"][-1]
        assert last.date == rows[-1]["nav_date"]
        assert last.value == result["current_value"]
        assert last.invested == result["total_invested"]


def test_f3_matrix_order_survives_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRedis()
    monkeypatch.setattr(cache, "get_redis", lambda: fake)
    monkeypatch.setattr(portfolio_repo, "resolve_portfolio_scheme", lambda c: c)
    weights = {1: {"as_of_date": date(2026, 11, 30), "weights": {"X": 10.0, "Y": 5.0}},
               2: {"as_of_date": date(2026, 10, 31), "weights": {"X": 4.0}}}
    monkeypatch.setattr(tools_repo, "get_latest_equity_weights",
                        lambda codes: {c: weights[c] for c in codes})
    client = TestClient(app)
    first = client.get("/api/v1/tools/overlap-matrix", params={"scheme_codes": "1,2"}).json()
    second = client.get("/api/v1/tools/overlap-matrix", params={"scheme_codes": "2,1"}).json()
    assert len(fake.store) == 2
    assert first["scheme_codes"] == [1, 2] and second["scheme_codes"] == [2, 1]
    assert first["as_of_dates"] == ["2026-11-30", "2026-10-31"]
    assert second["as_of_dates"] == ["2026-10-31", "2026-11-30"]
    assert first["matrix"][0][0] == 15.0 and second["matrix"][0][0] == 4.0


def _crash_rows() -> list[dict]:
    """Daily NAVs 2019-2026 with a 30% fall in Feb-Mar 2020."""
    rows, nav, d = [], 100.0, date(2019, 1, 1)
    while d <= date(2026, 12, 18):
        if d.weekday() < 5:
            if date(2020, 2, 20) <= d <= date(2020, 3, 23):
                nav *= 0.985
            else:
                nav *= 1.0004
            rows.append({"nav_date": d, "nav": nav})
        d += timedelta(days=1)
    return rows


def test_f5_short_period_keeps_old_crashes() -> None:
    full = _crash_rows()
    three_years = [r for r in full if r["nav_date"] >= date(2023, 12, 18)]
    short = compute_fund_analytics(three_years, full_rows=full)
    maximum = compute_fund_analytics(full)
    covid = next(s for s in short["stress_scenarios"] if s["name"].startswith("COVID"))
    assert covid["available"]
    assert covid == next(s for s in maximum["stress_scenarios"]
                         if s["name"].startswith("COVID"))
    assert short["drawdown_episodes"] == maximum["drawdown_episodes"]
    assert short["return_distribution"]["observations"] < (
        maximum["return_distribution"]["observations"])


def test_f9_tax_text_and_new_treatments() -> None:
    assert "more than 65% in debt and money market" in tax_rules_for("DEBT_SLAB")["notes"]
    fof = tax_rules_for("OVERSEAS_FOF")
    assert (fof["long_term_after_months"], fof["ltcg_rate_pct"], fof["stcg_rate_pct"]) == (
        24, 12.5, None)
    etf = tax_rules_for("LISTED_NON_EQUITY")
    assert (etf["long_term_after_months"], etf["ltcg_rate_pct"], etf["stcg_rate_pct"]) == (
        12, 12.5, None)
    assert tax_rules_for("EQUITY")["stcg_rate_pct"] == 20.0  # rates unchanged
    unknown = tax_rules_for(None)
    assert unknown.get("long_term_after_months") is None
    assert unknown["notes"] == "Depends on what the fund holds"


def test_f11_profile_never_shows_base_ratio_as_ter(monkeypatch: pytest.MonkeyPatch) -> None:
    profile = {
        "scheme_code": 1, "scheme_name": "X", "parent_fund_id": "P", "amc_name": "A",
        "sebi_category": None, "category_group": None, "plan_type": "DIRECT",
        "riskometer": None, "official_benchmark": None, "benchmark_id": None,
        "benchmark_source": None, "launch_date": None, "first_nav_date": None,
        "merged_into_scheme_code": None, "is_active": True, "tax_treatment": None,
        "lock_in_years": None, "min_sip_amount": None, "min_lumpsum_amount": None,
        "ber_pct": 0.55, "exit_load_text": None, "exit_load_pct": None, "exit_load_days": None,
        "sid_url": None, "kim_url": None, "profile_source": None,
    }
    monkeypatch.setattr(fund_facts.facts_repo, "get_profile", lambda _c: profile)
    monkeypatch.setattr(fund_facts.facts_repo, "get_plan_costs", lambda _p: [
        {"plan_type": "DIRECT", "ter_pct": None, "ter_as_of_date": None, "ter_source": None,
         "turnover_pct": None}])
    monkeypatch.setattr(fund_facts, "build_amc_summary", lambda _a: None)
    costs = fund_facts.build_profile(1)["costs"]
    assert costs["ter_pct"] is None


def test_f12_cors_without_credentials() -> None:
    resp = TestClient(app).get("/openapi.json", headers={"Origin": "https://example.org"})
    assert resp.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in resp.headers


def test_f10_regular_plan_uses_direct_holdings() -> None:
    with TestClient(app) as client:
        variants = client.get(f"/api/v1/funds/{FUND}").json()["variants"]
        regular = next(v["scheme_code"] for v in variants
                       if v["plan_type"] == "REGULAR" and v["option_type"] == "GROWTH")
        direct = client.get(f"/api/v1/funds/{FUND}/holdings").json()
        assert direct, "expected holdings for the Direct plan"
        assert client.get(f"/api/v1/funds/{regular}/holdings").json() == direct
        overlap = client.get("/api/v1/tools/overlap",
                             params={"scheme_a": regular, "scheme_b": FUND})
        assert overlap.status_code == 200
        assert overlap.json()["common_stocks_count"] > 0


# --- Section 2: one name for one thing -----------------------------------------------------

# `market_cap` stays a field of /portfolio; N4 renames it inside holdings only.
OLD_NAMES = {"nav_date", "price_date", "close_value", "stock_isin", "stock_name",
             "total_cost_pct", "base_expense_ratio_pct", "drawdown_pct", "rolling_cagr",
             "volatility_pct", "suggested_min_horizon_years"}


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | set().union(*(_keys(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_keys(v) for v in value)) if value else set()
    return set()


def test_n1_n6_new_names_in_responses() -> None:
    with TestClient(app) as client:
        nav = client.get(f"/api/v1/funds/{FUND}/nav", params={"period": "3M"}).json()
        assert set(nav["points"][0]) == {"date", "nav"}
        for period in ("2Y", "7Y", "10Y"):
            assert client.get(f"/api/v1/funds/{FUND}/nav",
                              params={"period": period}).status_code == 200
        bench = client.get("/api/v1/benchmarks").json()[0]["benchmark_id"]
        series = client.get(f"/api/v1/benchmarks/{bench}/series",
                            params={"period": "10Y"}).json()
        assert set(series["points"][0]) == {"date", "value"}
        charts = client.get(f"/api/v1/funds/{FUND}/charts").json()
        assert set(charts["drawdown"][0]) == {"date", "value"}
        assert set(charts["rolling_1y"][0]) == {"date", "value"}
        assert set(charts["monthly_heatmap"][0]) == {"year", "month", "return_pct"}
        analytics = client.get(f"/api/v1/funds/{FUND}/analytics").json()
        assert set(analytics["rolling_volatility_1y"][0]) == {"date", "value"}
        bcharts = client.get(f"/api/v1/benchmarks/{bench}/charts").json()
        assert set(bcharts["rolling_1y"][0]) == {"date", "value"}
        holdings = client.get(f"/api/v1/funds/{FUND}/holdings").json()
        assert {"isin", "security_name", "market_cap_class"} <= set(holdings[0])
        assert "market_cap" not in holdings[0]
        fund = client.get(f"/api/v1/funds/{FUND}").json()
        assert "ter_pct" in fund and "total_cost_pct" not in fund
        profile = client.get(f"/api/v1/funds/{FUND}/profile").json()
        assert "ber_pct" in profile["costs"]
        assert "suggested_min_horizon_years" not in profile["investor_fit"]
        portfolio = client.get(f"/api/v1/funds/{FUND}/portfolio").json()
        assert {"style_size", "style_value"} <= set(portfolio["style_box"])
        facts = client.get(f"/api/v1/funds/{FUND}/facts/history").json()
        assert all("net_flow_est_cr" not in p for p in facts["points"])
        backtest = client.get("/api/v1/tools/backtest", params={
            "scheme_code": FUND, "start_date": "2024-01-01"}).json()
        assert set(backtest["series"][0]) == {"date", "invested", "value"}
        for body in (nav, series, charts, analytics, bcharts, holdings, fund, profile,
                     portfolio, backtest):
            assert not (_keys(body) & OLD_NAMES)
        cmp_bad = client.get(f"/api/v1/funds/{FUND}/benchmark-comparison",
                             params={"period": "6M"})
        assert cmp_bad.status_code == 422
        assert client.get(f"/api/v1/funds/{FUND}/benchmark-comparison",
                          params={"period": "7Y"}).status_code == 200


# --- Section 5: new APIs -------------------------------------------------------------------

def test_a3_industry_shares_and_coverage(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import categories

    q = date(2026, 9, 30)
    monkeypatch.setattr(categories.industry_repo, "get_industry_rows", lambda *_a: [
        {"period_end": q, "sebi_category": "Mid Cap Fund", "amc_name": "A", "aaum_cr": 300.0,
         "net_flow_est_cr": 10.0, "market_change_cr": 5.0, "flow_covered_aaum_cr": 150.0},
        {"period_end": q, "sebi_category": "Mid Cap Fund", "amc_name": "B", "aaum_cr": 100.0,
         "net_flow_est_cr": None, "market_change_cr": None, "flow_covered_aaum_cr": 0.0},
        {"period_end": q, "sebi_category": "Unclassified", "amc_name": "A", "aaum_cr": 100.0,
         "net_flow_est_cr": -2.0, "market_change_cr": 1.0, "flow_covered_aaum_cr": 100.0},
    ])
    by_cat = categories.build_industry_aum("category", None, None, 40)
    mid = by_cat["groups"][0]
    assert mid["name"] == "Mid Cap Fund"
    assert mid["points"][0] == {"period_end": q, "aaum_cr": 400.0, "share_pct": 80.0,
                                "net_flow_est_cr": 10.0, "market_change_cr": 5.0,
                                "flow_coverage_pct": 37.5}
    by_amc = {g["name"]: g for g in categories.build_industry_aum("amc", None, None, 40)["groups"]}
    assert by_amc["A"]["points"][0]["share_pct"] == 80.0
    assert by_amc["B"]["points"][0]["net_flow_est_cr"] is None


def test_a1_a2_a3_endpoints() -> None:
    with TestClient(app) as client:
        returns = client.get("/api/v1/categories/Mid Cap Fund/returns").json()
        assert returns["periods"] and returns["funds"]
        assert {p["end_date"] for p in returns["periods"]} == {returns["as_of_date"]}
        cell = returns["funds"][0]["cells"][0]
        assert {"return_pct", "rank", "peer_count", "quartile", "start_nav", "end_nav",
                "previous_rank", "previous_quartile"} <= set(cell)
        stress = client.get("/api/v1/categories/Mid Cap Fund/stress").json()
        names = [s["name"] for s in stress["scenarios"]]
        analytics = client.get(f"/api/v1/funds/{FUND}/analytics").json()
        assert names == [s["name"] for s in analytics["stress_scenarios"]]
        assert any(s["funds"] for s in stress["scenarios"])
        industry = client.get("/api/v1/industry/aum-history",
                              params={"group_by": "amc", "quarters": 4})
        assert industry.status_code == 200
        if industry.json()["groups"]:  # filled after the first AMFI load
            latest = industry.json()["as_of_date"]
            shares = [p["share_pct"] for g in industry.json()["groups"] for p in g["points"]
                      if p["period_end"] == latest]
            assert sum(shares) == pytest.approx(100.0, abs=0.01)


# --- Section 1 'Add' items and section 4 ---------------------------------------------------

def test_modified_duration() -> None:
    from app.services.bonds import holding_modified_duration, modified_duration

    as_of = date(2026, 1, 1)
    zero = modified_duration(0.0, date(2031, 1, 1), 7.0, as_of)
    assert zero == pytest.approx(5.0 / 1.07, abs=0.01)
    # Par bond, yearly coupon: Macaulay = (1 + y) / y x (1 - (1 + y)^-n)
    par = modified_duration(8.0, date(2036, 1, 1), 8.0, as_of)
    assert par == pytest.approx((1.08 / 0.08) * (1 - 1.08 ** -10) / 1.08, abs=0.01)
    assert modified_duration(None, date(2036, 1, 1), 8.0, as_of) is None
    assert modified_duration(8.0, date(2036, 1, 1), None, as_of) is None
    gsec = holding_modified_duration("IN0020230085", 7.0, date(2033, 1, 1), 7.0, as_of)
    # Par bond, half-yearly coupons: (1 + y/2) / (y/2) x (1 - (1 + y/2)^-14) / 2 / (1 + y/2)
    assert gsec == pytest.approx((1.035 / 0.035) * (1 - 1.035 ** -14) / 2 / 1.035, abs=0.01)


def test_portfolio_helpers() -> None:
    from app.services.portfolio import _active_share, _benchmark_market_cap, style_mix

    bench = [{"isin": "A", "weight_pct": 60.0, "market_cap_class": "LARGE"},
             {"isin": "B", "weight_pct": 40.0, "market_cap_class": None}]
    # Fund scaled to 100 (A 50, C 50): (|50 - 60| + |0 - 40| + |50 - 0|) / 2 = 50
    assert _active_share({"A": 30.0, "C": 30.0}, bench) == 50.0
    assert _active_share({}, bench) is None
    assert _benchmark_market_cap(bench) == {"large_cap_pct": 60.0, "mid_cap_pct": 0.0,
                                            "small_cap_pct": 0.0, "unclassified_pct": 40.0}
    mix = style_mix({"style": {"LARGE|VALUE": 20.0, "MID|GROWTH": 60.0}}, 80.0)
    assert mix == {"value_pct": 25.0, "blend_pct": 0.0, "growth_pct": 75.0}
    assert style_mix({}, 80.0)["value_pct"] is None


def test_manager_return_since_start() -> None:
    from app.services.fund_facts import return_since

    pts = [(date(2020, 1, 1), 100.0), (date(2022, 1, 1), 121.0), (date(2022, 7, 1), 130.0)]
    assert return_since(pts, date(2020, 1, 1), date(2022, 1, 1)) == pytest.approx(10.0, abs=0.01)
    assert return_since(pts, date(2022, 1, 1), None) == pytest.approx(7.44, abs=0.01)  # plain
    assert return_since(pts, date(2019, 1, 1), None) is None  # no NAV at the start


def test_new_fields_in_responses() -> None:
    with TestClient(app) as client:
        metrics = client.get(f"/api/v1/funds/{FUND}").json()["metrics"]
        assert {"ret_2y", "ret_7y", "ret_10y", "max_drawdown_3y", "upside_capture_max",
                "downside_capture_max"} <= set(metrics)
        holding = client.get(f"/api/v1/funds/{FUND}/holdings").json()[0]
        assert {"benchmark_weight_pct", "active_weight_pct", "modified_duration_yrs"} <= set(
            holding)
        risk = client.get(f"/api/v1/funds/{FUND}/rolling-risk").json()
        assert {"rolling_volatility_3y", "benchmark_rolling_volatility_1y",
                "benchmark_rolling_volatility_3y", "benchmark_rolling_sharpe_3y"} <= set(risk)
        peers = client.get(f"/api/v1/funds/{FUND}/peers").json()
        assert {"ter_pct", "max_drawdown_3y"} <= set(peers["peers"][0])
        assert {"ter_pct", "max_drawdown_3y"} <= set(peers["category_median"])
        portfolio = client.get(f"/api/v1/funds/{FUND}/portfolio").json()
        assert {"active_share_pct", "benchmark_market_cap", "benchmark_credit_ratings",
                "benchmark_maturity_profile"} <= set(portfolio)
        assert "weights" in portfolio["style_box"]
        assert {"category_median_pe", "category_median_pb"} <= set(portfolio["valuation"])
        assert {"benchmark_modified_duration_yrs", "benchmark_ytm_pct"} <= set(
            portfolio["debt_metrics"])
        history = client.get(f"/api/v1/funds/{FUND}/portfolio/history").json()["points"][-1]
        assert {"value_pct", "blend_pct", "growth_pct"} <= set(history)
        facts = client.get(f"/api/v1/funds/{FUND}/facts/history").json()["points"]
        assert all("category_median_ter_pct" in p for p in facts)
        stress = client.get(f"/api/v1/funds/{FUND}/analytics").json()["stress_scenarios"]
        assert all("category_median_return_pct" in s for s in stress)
        overlap = client.get("/api/v1/tools/overlap",
                             params={"scheme_a": FUND, "scheme_b": 119775}).json()
        assert overlap["holdings_count_a"] >= overlap["common_stocks_count"]
        bench = client.get("/api/v1/benchmarks").json()[0]["benchmark_id"]
        assert "drawdown" in client.get(f"/api/v1/benchmarks/{bench}/charts").json()
        for key in ("ret_1m", "ret_3m", "ret_6m", "ret_2y", "ret_7y", "ret_10y", "ter_pct",
                    "max_drawdown_3y"):
            resp = client.get("/api/v1/screener", params={"sort_by": key})
            assert resp.status_code == 200, key
            assert key in resp.json()["items"][0]


# --- F6: linked attribution, contributors; A4: yield curve -----------------------------------

def _period(start: date, end: date, nav: float, bench: float, a: float, s: float, i: float,
            by_security: list | None = None) -> dict:
    return {"period_start": start, "period_end": end, "benchmark_id": 1,
            "fund_return_pct": None, "benchmark_return_pct": bench, "allocation_pct": a,
            "selection_pct": s, "interaction_pct": i, "coverage_pct": 90.0, "by_sector": [],
            "nav_return_pct": nav, "bench_series_return_pct": bench,
            "by_security": by_security or []}


def test_f6_linked_parts_add_up_to_gap() -> None:
    from app.services.portfolio import is_unbroken, link_attribution

    months = [date(2025, m, 28) for m in range(1, 13)]
    rng = random.Random(11)
    periods = []
    for a, b in zip(months, months[1:], strict=False):
        nav, bench = rng.gauss(1.5, 5.0), rng.gauss(1.2, 5.0)
        alloc, sel, inter = (rng.gauss(0, 0.8) for _ in range(3))
        periods.append(_period(a, b, nav, bench, alloc, sel, inter))
    res = link_attribution(periods)
    parts = (res["allocation_pct"] + res["selection_pct"] + res["interaction_pct"]
             + res["other_pct"])
    assert parts == pytest.approx(res["fund_nav_return_pct"] - res["benchmark_return_pct"],
                                  abs=0.01)
    nav_total = math.prod(1 + p["nav_return_pct"] / 100 for p in periods) - 1
    assert res["fund_nav_return_pct"] == pytest.approx(nav_total * 100, abs=1e-3)
    assert is_unbroken(periods)
    assert not is_unbroken(periods[:3] + periods[4:])  # one month missing


def test_f6_broken_run_gives_null_cumulative(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import portfolio

    rows = [_period(date(2026, 1, 31), date(2026, 2, 28), 0, 1.0, 0.1, 0.2, 0.0),
            _period(date(2026, 3, 31), date(2026, 4, 30), 0, 1.0, 0.1, 0.2, 0.0)]
    monkeypatch.setattr(portfolio.portfolio_repo, "resolve_portfolio_scheme", lambda c: c)
    monkeypatch.setattr(portfolio.portfolio_repo, "get_attribution", lambda c, n: rows)
    monkeypatch.setattr(portfolio.fund_repo, "get_nav_history", lambda c, p: [])
    res = portfolio.build_attribution(1, 12)
    assert res["cumulative"] is None
    assert all("by_security" not in p for p in res["periods"])


def test_contributors_top_and_bottom() -> None:
    from app.services.portfolio import top_contributors

    def sec(isin: str, c: float, w: float = 5.0) -> dict:
        return {"isin": isin, "security_name": isin, "sector": "S", "weight_pct": w,
                "contribution_pct": c}

    p1 = _period(date(2026, 1, 31), date(2026, 2, 28), 0, 0, 0, 0, 0,
                 [sec(f"I{k}", float(k - 6)) for k in range(12)])
    p2 = _period(date(2026, 2, 28), date(2026, 3, 31), 0, 0, 0, 0, 0,
                 [sec("I0", -1.0, 3.0), sec("I11", 2.0, 7.0)])
    res = top_contributors([p1, p2])
    assert [r["isin"] for r in res["top"]] == ["I11", "I10", "I9", "I8", "I7"]
    assert res["top"][0] == {"isin": "I11", "security_name": "I11", "sector": "S",
                             "contribution_pct": 7.0, "average_weight_pct": 6.0,
                             "months_held": 2}
    assert [r["isin"] for r in res["bottom"]] == ["I0", "I1", "I2", "I3", "I4"]
    assert res["bottom"][0]["contribution_pct"] == -7.0
    few = top_contributors([_period(date(2026, 1, 31), date(2026, 2, 28), 0, 0, 0, 0, 0,
                                    [sec("A", 1.0), sec("B", -1.0)])])
    assert [r["isin"] for r in few["top"]] == ["A", "B"] and few["bottom"] == []


def test_a4_yield_curve(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.repositories import market_repo

    with TestClient(app) as client:
        body = client.get("/api/v1/market/yield-curve").json()
        assert set(body) == {"as_of_date", "source", "points"}
        assert client.get("/api/v1/funds/118989/attribution",
                          params={"months": 120}).status_code == 200
        rows = [{"curve_date": date(2026, 12, 18), "maturity_yrs": 10, "yield_pct": 6.7,
                 "source": "TEST"}]
        monkeypatch.setattr(market_repo, "get_yield_curve", lambda as_of: rows)
        body = client.get("/api/v1/market/yield-curve",
                          params={"as_of": "2026-12-20"}).json()
        assert body == {"as_of_date": "2026-12-18", "source": "TEST",
                        "points": [{"maturity_yrs": 10.0, "yield_pct": 6.7}]}



# --- Attribution benchmark from its own series; zero-coupon duration -------------------------

def test_attribution_benchmark_from_index_series(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import portfolio

    d0, d1, d2 = date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31)
    # Constituent price returns (stored) differ from the index series on purpose.
    rows = [_period(d0, d1, 0, 5.0, 0.4, -0.2, 0.1), _period(d1, d2, 0, -3.0, -0.1, 0.3, 0.0)]
    nav = [{"nav_date": d0, "nav": 100.0}, {"nav_date": d1, "nav": 103.0},
           {"nav_date": d2, "nav": 101.97}]
    index = [{"price_date": d0, "close_value": 1000.0}, {"price_date": d1, "close_value": 1020.0},
             {"price_date": d2, "close_value": 999.6}]
    monkeypatch.setattr(portfolio.portfolio_repo, "resolve_portfolio_scheme", lambda c: c)
    monkeypatch.setattr(portfolio.portfolio_repo, "get_attribution", lambda c, n: list(rows))
    monkeypatch.setattr(portfolio.fund_repo, "get_nav_history", lambda c, p: nav)
    monkeypatch.setattr(portfolio.benchmark_repo, "get_benchmark_points", lambda b, p: index)
    cum = portfolio.build_attribution(1, 12)["cumulative"]
    assert cum["fund_nav_return_pct"] == pytest.approx(1.97, abs=1e-4)
    assert cum["benchmark_return_pct"] == pytest.approx(-0.04, abs=1e-4)  # 1.02 x 0.98 - 1
    parts = (cum["allocation_pct"] + cum["selection_pct"] + cum["interaction_pct"]
             + cum["other_pct"])
    assert parts == pytest.approx(cum["fund_nav_return_pct"] - cum["benchmark_return_pct"],
                                  abs=0.01)
    # A missing benchmark value in the run gives no cumulative.
    monkeypatch.setattr(portfolio.benchmark_repo, "get_benchmark_points",
                        lambda b, p: index[:2])
    assert portfolio.build_attribution(1, 12)["cumulative"] is None


def test_zero_coupon_modified_duration() -> None:
    from app.services.bonds import holding_modified_duration, is_zero_coupon

    as_of = date(2026, 11, 30)
    maturity = date(2027, 2, 28)
    years = (maturity - as_of).days / 365.25
    tbill = holding_modified_duration("IN002026X222", None, maturity, 6.0, as_of)
    assert tbill == pytest.approx(years / 1.03, abs=1e-4)  # half-yearly compounding
    cp = holding_modified_duration("INE002A14LS0", None, maturity, 7.0, as_of)
    assert cp == pytest.approx(years / 1.07, abs=1e-4)
    cd = holding_modified_duration("INE008A161D8", None, maturity, 7.0, as_of)
    assert cd == pytest.approx(years / 1.07, abs=1e-4)
    # Coupon bonds with no coupon stay null: corporate NCD, G-sec, SDL.
    for isin in ("INE033L07IE2", "IN0020230101", "IN1020160413"):
        assert holding_modified_duration(isin, None, maturity, 7.0, as_of) is None, isin
    # The security master's instrument type decides when it is known.
    assert is_zero_coupon("INE237AD6117", "CD")
    assert not is_zero_coupon("INE002A14LS0", "NCD")
    assert not is_zero_coupon("INE237AD6117")  # unknown code: not assumed
