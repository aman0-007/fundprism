from datetime import date, timedelta

import pytest

from app.core import cache
from app.repositories.common import effective_period, window_start
from app.services.analytics import compute_correlation_matrix, compute_fund_analytics
from app.services.performance import _calendar_comparison, _growth_of_10000, _monthly_excess
from app.services.series import value_on_or_before, weekly_sample
from app.services.tax_rules import suggested_horizon_years, tax_rules_for


def _nav_rows(start: date, days: int, daily_growth: float) -> list[dict]:
    rows, nav, d = [], 100.0, start
    for i in range(days):
        d = start + timedelta(days=i)
        if d.weekday() < 5:
            nav *= 1 + daily_growth * (1 if i % 3 else -1.5)
            rows.append({"nav_date": d, "nav": nav})
    return rows


def test_window_start_is_relative_to_latest_data() -> None:
    latest = date(2026, 12, 18)
    assert window_start(latest, "1Y") == date(2025, 12, 17)
    assert window_start(latest, "MAX") is None
    assert window_start(latest, "1Y", start_date=date(2020, 1, 1)) == date(2020, 1, 1)
    assert window_start(None, "1Y") is None
    assert effective_period("1Y", None, date(2024, 1, 1)) == "CUSTOM"


def test_stress_scenarios_include_2008_and_benchmark_side() -> None:
    rows = _nav_rows(date(2007, 6, 1), 900, 0.004)
    bench = [(r["nav_date"], r["nav"] * 0.9) for r in rows]  # same returns
    result = compute_fund_analytics(rows, bench)
    gfc = result["stress_scenarios"][0]
    assert gfc["name"].startswith("2008") and gfc["available"]
    assert gfc["benchmark_return_pct"] == pytest.approx(gfc["return_pct"], abs=0.01)
    assert gfc["excess_return_pct"] == pytest.approx(0.0, abs=0.01)
    assert not result["stress_scenarios"][1]["available"]  # 2018: no data


def test_return_distribution_moments_and_bins() -> None:
    rows = _nav_rows(date(2020, 1, 1), 1200, 0.003)
    dist = compute_fund_analytics(rows)["return_distribution"]
    assert dist["frequency"] == "MONTHLY"
    assert sum(b["count"] for b in dist["bins"]) == dist["observations"]
    assert dist["worst_pct"] <= dist["mean_pct"] <= dist["best_pct"]
    assert compute_fund_analytics(rows[:100])["return_distribution"] is None


def test_correlation_accepts_mixed_keys() -> None:
    pts = [(date(2024, 1, 1) + timedelta(days=i), 100.0 + (i % 7)) for i in range(200)]
    matrix, obs = compute_correlation_matrix([1, ("B", 2)], {1: pts, ("B", 2): pts})
    assert matrix[0][1] == 1.0 and obs[0][1] == 199


def test_growth_of_10000_aligns_benchmark() -> None:
    fund = [(date(2024, 1, 1), 10.0), (date(2024, 1, 2), 11.0)]
    bench = [(date(2023, 12, 29), 200.0), (date(2024, 1, 2), 220.0)]
    out = _growth_of_10000(fund, bench)
    assert out[0]["fund_value"] == 10000.0 and out[0]["benchmark_value"] == 10000.0
    assert out[1]["fund_value"] == 11000.0 and out[1]["benchmark_value"] == 11000.0
    assert _growth_of_10000(fund, [])[1]["benchmark_value"] is None


def test_calendar_and_monthly_comparisons() -> None:
    cal = _calendar_comparison(
        [{"year": 2024, "return_pct": 12.0, "is_ytd": False},
         {"year": 2025, "return_pct": 3.0, "is_ytd": True}],
        [{"year": 2024, "return_pct": 10.0}],
        [{"period_end": date(2024, 12, 31), "median_pct": 11.0},
         {"period_end": date(2025, 12, 31), "median_pct": 5.0}],
    )
    assert cal[0] == {"year": 2024, "fund_pct": 12.0, "benchmark_pct": 10.0,
                      "category_median_pct": 11.0, "is_ytd": False}
    assert cal[1]["category_median_pct"] is None  # YTD is not comparable to a full year
    excess = _monthly_excess([{"year": 2024, "month": 1, "return_pct": 2.0}],
                             [{"year": 2024, "month": 1, "return_pct": 1.5}])
    assert excess[0]["excess_pct"] == 0.5


def test_series_helpers() -> None:
    pts = [(date(2024, 1, 1) + timedelta(days=i), float(i)) for i in range(30)]
    assert value_on_or_before(pts, date(2024, 1, 10)) == 9.0
    assert value_on_or_before(pts, date(2023, 12, 1)) is None
    assert value_on_or_before(pts, date(2024, 3, 1)) is None  # older than max lag
    weekly = weekly_sample(pts)
    assert weekly[-1] == pts[-1] and len(weekly) <= 6


def test_tax_rules() -> None:
    eq = tax_rules_for("EQUITY")
    assert eq["long_term_after_months"] == 12 and eq["ltcg_rate_pct"] == 12.5
    assert tax_rules_for("DEBT_SLAB")["stcg_rate_pct"] is None
    assert tax_rules_for(None)["rules_effective_from"] is None
    assert suggested_horizon_years("Liquid Fund", "DEBT") == 0.0
    assert suggested_horizon_years("Flexi Cap Fund", "EQUITY") == 5.0


def test_cache_is_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "get_redis", lambda: None)
    calls = []
    value = cache.cached("k", lambda: calls.append(1) or {"a": 1}, parse=dict, dump=dict)
    assert value == {"a": 1} and calls == [1]
    assert cache.cache_key("nav", 1, None, "5Y") == "fundprism:nav:1::5Y"


def test_sector_comparison_ignores_unclassified() -> None:
    from app.services.portfolio import _sectors

    rows = _sectors({"IT": 30.0, "UNCLASSIFIED": 50.0}, {"IT": 20.0, "Banks": 40.0,
                                                         "UNCLASSIFIED": 40.0})
    by = {r["sector"]: r for r in rows}
    assert by["IT"]["active_weight_pct"] == 10.0
    assert by["Banks"]["fund_weight_pct"] == 0.0 and by["Banks"]["active_weight_pct"] == -40.0
    assert by["UNCLASSIFIED"]["benchmark_weight_pct"] is None
    assert rows[-1]["sector"] == "UNCLASSIFIED"
    only_unknown = _sectors({"UNCLASSIFIED": 80.0}, {"UNCLASSIFIED": 100.0})
    assert only_unknown == [{"sector": "UNCLASSIFIED", "fund_weight_pct": 80.0,
                             "benchmark_weight_pct": None, "active_weight_pct": None}]


def test_quarterly_aum_points_estimates_flows() -> None:
    from app.services.fund_facts import quarterly_aum_points

    q1, q2, q4 = (date(2026, 1, 1), date(2026, 3, 31)), (date(2026, 4, 1), date(2026, 6, 30)), (
        date(2026, 10, 1), date(2026, 12, 31))

    def row(code: int, q: tuple[date, date], aum: float) -> dict:
        return {"scheme_code": code, "period_start": q[0], "period_end": q[1], "aaum_cr": aum}

    rows = [row(1, q1, 100.0), row(2, q1, 50.0), row(1, q2, 130.0), row(2, q2, 50.0),
            row(1, q4, 140.0)]
    navs = {(1, q1[0]): 10.0, (1, q2[0]): 11.0, (2, q1[0]): 20.0, (2, q2[0]): 20.0,
            (1, q4[0]): 12.0}
    first, second, after_gap = quarterly_aum_points(1, rows, navs)

    assert first["net_flow_est_cr"] is None and first["fund_aaum_cr"] == 150.0
    assert second["market_change_cr"] == 10.0           # 100 x (11/10 - 1)
    assert second["net_flow_est_cr"] == 20.0            # 130 - 100 x 1.1
    assert second["fund_net_flow_est_cr"] == 20.0       # plan 2: flat NAV, flat AUM
    assert second["fund_aaum_change_pct"] == 20.0       # 150 -> 180
    assert second["plans_reported"] == 2
    assert after_gap["net_flow_est_cr"] is None          # Q3 missing: no estimate
    assert after_gap["fund_aaum_change_pct"] is None
    assert second["nav_proxy_plans"] == 0

    # Plan 2 without NAVs borrows plan 1's growth (1.1): 60 - 50 x 1.1 = 5
    rows[3] = row(2, q2, 60.0)
    no_nav = {k: v for k, v in navs.items() if k[0] == 1}
    second = quarterly_aum_points(2, rows, no_nav)[1]
    assert second["net_flow_est_cr"] == 5.0 and second["nav_proxy_plans"] == 1
    assert second["fund_net_flow_est_cr"] == 25.0
