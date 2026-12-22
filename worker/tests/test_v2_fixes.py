"""Tests for the v2 corrections (backend_changes.md, section 3)."""

from contextlib import contextmanager
from datetime import date

import numpy as np
import pandas as pd
import pytest

from calculators.drawdown import compute_drawdown
from calculators.peers import compute_peer_ranks
from calculators.sampling import complete_months
from domain.taxonomy import CategoryInfo, derive_tax_treatment


def _month_end_matrix(last_nav_day: str, n_funds: int = 6) -> pd.DataFrame:
    """Month-end NAVs the way load_month_end_navs builds them before the month filter."""
    month_ends = list(pd.date_range("2023-12-31", "2026-11-30", freq="ME"))
    month_ends.append(pd.Timestamp("2026-12-31"))  # running month, NAV of `last_nav_day`
    rng = np.random.default_rng(7)
    data = {code: 100.0 * np.cumprod(1.0 + rng.normal(0.01, 0.03, len(month_ends)))
            for code in range(1, n_funds + 1)}
    frame = pd.DataFrame(data, index=pd.DatetimeIndex(month_ends))
    assert pd.Timestamp(last_nav_day) <= frame.index[-1]
    return frame


def _meta(n_funds: int = 6) -> pd.DataFrame:
    return pd.DataFrame(
        {"sebi_category": ["Flexi Cap Fund"] * n_funds, "plan_type": ["DIRECT"] * n_funds},
        index=pd.Index(range(1, n_funds + 1), name="scheme_code"),
    )


def test_f4_no_calendar_rank_for_an_unfinished_year() -> None:
    nav = complete_months(_month_end_matrix("2026-12-26"), date(2026, 12, 26))
    assert nav.index[-1] == pd.Timestamp("2026-11-30")
    ranks, stats = compute_peer_ranks(nav, _meta())
    cal_years = {r.period_end.year for r in ranks if r.metric == "CAL_YEAR"}
    assert 2026 not in cal_years and 2025 in cal_years
    assert all(r.period_end < date(2026, 12, 1) for r in ranks)
    assert all(s.period_end < date(2026, 12, 1) for s in stats)


def test_f4_trailing_ranks_at_every_month_end() -> None:
    nav = complete_months(_month_end_matrix("2026-12-26"), date(2026, 12, 26))
    ranks, _ = compute_peer_ranks(nav, _meta(), since=pd.Timestamp("2026-01-01"))
    months = sorted({r.period_end.month for r in ranks if r.metric == "TRAILING_1Y"})
    assert months == list(range(1, 12))


def test_f4_complete_months_keeps_finished_months() -> None:
    series = pd.Series([1.0, 2.0, 3.0],
                       index=pd.to_datetime(["2026-10-31", "2026-11-30", "2026-12-31"]))
    assert list(complete_months(series, date(2027, 1, 2))) == [1.0, 2.0, 3.0]
    assert list(complete_months(series, date(2026, 12, 31))) == [1.0, 2.0]


def test_f8_drawdown_series_contains_the_lowest_point() -> None:
    dates = pd.bdate_range("2024-01-01", "2024-06-28")
    nav = pd.Series(100.0, index=dates)
    trough = pd.Timestamp("2024-03-13")  # a Wednesday
    nav.loc[trough] = 70.0
    nav.loc[trough + pd.Timedelta(days=1):] = 95.0
    result = compute_drawdown(nav)
    values = [p["drawdown_pct"] for p in result["series"]]
    assert min(values) == round(result["max_drawdown"], 2) == -30.0
    assert "2024-03-13" in [p["date"] for p in result["series"]]
    assert [p["date"] for p in result["series"]] == sorted(p["date"] for p in result["series"])


@pytest.mark.parametrize(
    ("category", "group", "expected"),
    [
        ("FoF Overseas", "FOF", "OVERSEAS_FOF"),
        ("Gold ETF", "ETF", "LISTED_NON_EQUITY"),
        ("Silver ETF", "ETF", "LISTED_NON_EQUITY"),
        ("Overseas ETF", "ETF", "LISTED_NON_EQUITY"),
        ("FoF Domestic", "FOF", None),
        ("Multi Asset Allocation Fund", "HYBRID", None),
        ("Flexi Cap Fund", "EQUITY", "EQUITY"),
        ("Liquid Fund", "DEBT", "DEBT_SLAB"),
    ],
)
def test_f9_tax_treatment_by_category(category: str, group: str, expected: str | None) -> None:
    assert derive_tax_treatment(CategoryInfo(category, group)) == expected


def test_f11_holdings_sync_does_not_write_expense_ratio(monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs import monthly_holdings as job

    calls: list[tuple] = []

    @contextmanager
    def fake_job(_name: str):
        class Run:
            def record(self, *_a) -> None:
                pass
        yield Run()

    monkeypatch.setattr(job, "fetch_scheme_holdings", lambda code: {
        "scheme_code": code, "as_of_date": date(2026, 11, 30), "aum_cr": 120.0,
        "ber_pct": 0.65, "holdings": []})
    monkeypatch.setattr(job, "update_fund_aum", lambda *a: calls.append(a))
    monkeypatch.setattr(job, "upsert_fund_facts", lambda *_a: None)
    monkeypatch.setattr(job, "upsert_fund_holdings", lambda _rows: 0)
    monkeypatch.setattr(job, "refresh_derived_security_data", lambda: {})
    monkeypatch.setattr(job, "refresh_portfolio_stats", lambda _s: 0)
    monkeypatch.setattr(job, "track_job", fake_job)
    monkeypatch.setattr(job, "clear_api_cache", lambda: 0)
    monkeypatch.setattr(job.time, "sleep", lambda _s: None)
    job.run_monthly_holdings([101])
    assert calls == [(101, 120.0)]


# --- F7: turnover net of price moves --------------------------------------------------------

def test_f7_price_move_without_trades_is_not_turnover() -> None:
    from calculators.portfolio import estimate_turnover

    previous = {"A": 50.0, "B": 50.0}
    current = {"A": 60.0 / 1.1, "B": 50.0 / 1.1}  # A up 20 %, nothing traded
    assert estimate_turnover(current, previous, {"A": 20.0, "B": 0.0}) == 0.0
    # With cash: 90 % invested, A up 20 % -> A 54, B 45, cash 10 out of 109.
    previous = {"A": 45.0, "B": 45.0}
    current = {"A": 100 * 54 / 109, "B": 100 * 45 / 109}
    assert estimate_turnover(current, previous, {"A": 20.0, "B": 0.0}) == 0.0
    # A real trade still shows: sell all of B for C.
    assert estimate_turnover({"A": 50.0, "C": 50.0}, {"A": 50.0, "B": 50.0},
                             {"A": 0.0, "B": 0.0}) == 50.0


def test_f7_turnover_needs_80_pct_priced() -> None:
    from calculators.portfolio import estimate_turnover

    previous = {"A": 75.0, "B": 25.0}
    assert estimate_turnover({"A": 75.0, "B": 25.0}, previous, {"A": 0.0}) is None  # 75 %
    assert estimate_turnover({"A": 80.0, "B": 20.0}, {"A": 80.0, "B": 20.0},
                             {"A": 0.0}) == 0.0  # 80 %
    assert estimate_turnover({"A": 1.0}, previous, None) is None


# --- contributors and yield curve ------------------------------------------------------------

def test_security_contributions() -> None:
    from calculators.attribution import SecurityReturn, security_contributions

    rows = security_contributions([SecurityReturn("INE1", "One", "IT", 8.0, -12.5)])
    assert rows == [{"isin": "INE1", "security_name": "One", "sector": "IT", "weight_pct": 8.0,
                     "return_pct": -12.5, "contribution_pct": -1.0}]


def test_yield_curve_dataset() -> None:
    from ingest.reference_data import parse_records
    from repositories.reference_repo import WRITERS

    batch = parse_records("yield_curve", [
        {"date": "2026-12-18", "tenor_yrs": "0.25", "yield": "5.60"},
        {"date": "18-12-2026", "tenor_yrs": "10", "yield": "6.71"},
    ])
    assert not batch.errors
    assert [(r["maturity_yrs"], r["yield_pct"]) for r in batch.rows] == [(0.25, 5.6), (10.0, 6.71)]
    assert "yield_curve" in WRITERS


# --- Turnover only between complete disclosures; --rebuild-industry ---------------------------

def _snapshot(weights: dict[str, float]) -> list:
    from calculators.portfolio import Holding

    return [Holding(isin, isin, "CASH" if isin == "CASH" else "EQUITY", w)
            for isin, w in weights.items()]


def test_turnover_null_when_a_disclosure_is_incomplete() -> None:
    from datetime import date

    from calculators.portfolio import compute_portfolio_stats

    prev = {"A": 50.0, "B": 45.0}
    returns = {"A": 0.0, "B": 0.0}
    full = _snapshot({"A": 50.0, "C": 45.0, "CASH": 5.0})
    stats = compute_portfolio_stats(full, date(2026, 11, 30), previous_weights=prev,
                                    previous_returns=returns, previous_is_complete=True)
    assert stats.is_complete and stats.turnover_est_pct == 45.0
    # Previous disclosure incomplete.
    stats = compute_portfolio_stats(full, date(2026, 11, 30), previous_weights=prev,
                                    previous_returns=returns, previous_is_complete=False)
    assert stats.turnover_est_pct is None
    # Current disclosure incomplete (weights sum to 60 %).
    partial = _snapshot({"A": 50.0, "C": 10.0})
    stats = compute_portfolio_stats(partial, date(2026, 11, 30), previous_weights=prev,
                                    previous_returns=returns, previous_is_complete=True)
    assert not stats.is_complete and stats.turnover_est_pct is None


def test_previous_snapshot_completeness(monkeypatch) -> None:
    from datetime import date

    from calculators.portfolio import is_complete_weight_sum
    from repositories import analytics_repo
    from services import portfolio_analytics

    assert is_complete_weight_sum(95.0) and is_complete_weight_sum(105.0)
    assert not is_complete_weight_sum(94.9) and not is_complete_weight_sum(63.2)
    captured = {}
    monkeypatch.setattr(portfolio_analytics, "load_enriched_holdings",
                        lambda c, d: _snapshot({"A": 60.0, "B": 40.0}))
    monkeypatch.setattr(portfolio_analytics, "load_previous_weights",
                        lambda c, d: analytics_repo.PreviousSnapshot(
                            date(2026, 10, 31), {"A": 40.0, "B": 23.0}, 63.0))
    monkeypatch.setattr(portfolio_analytics, "load_prices", lambda isins, on: {"A": 1, "B": 1})
    monkeypatch.setattr(portfolio_analytics, "load_benchmark_equity", lambda c, d: [])
    monkeypatch.setattr(portfolio_analytics, "upsert_portfolio_stats",
                        lambda c, d, s: captured.setdefault("stats", s))

    class Market:
        def get(self, as_of):
            return None, None

    assert portfolio_analytics.refresh_portfolio_stats([(1, date(2026, 11, 30))], Market()) == 1
    assert captured["stats"].is_complete and captured["stats"].turnover_est_pct is None


@pytest.mark.parametrize(
    ("flag", "quarters", "empty", "rebuilds"),
    [(False, 0, False, False), (True, 0, False, True), (False, 1, False, True),
     (False, 0, True, True)],
)
def test_rebuild_industry_option(monkeypatch, flag, quarters, empty, rebuilds) -> None:
    from services import amfi_disclosures as svc

    calls = []
    monkeypatch.setattr(svc, "sync_quarterly_aum",
                        lambda **kw: {"aaum_quarters": quarters, "aaum_rows": 0})
    monkeypatch.setattr(svc, "sync_monthly_ter", lambda *a, **kw: {"ter_months": 0})
    monkeypatch.setattr(svc, "industry_table_is_empty", lambda: empty)
    monkeypatch.setattr(svc, "refresh_industry_aum", lambda: calls.append(1) or 7)
    counts = svc.sync_amfi_disclosures(rebuild_industry=flag)
    assert bool(calls) is rebuilds
    assert counts["industry_aum_rows"] == (7 if rebuilds else 0)


def test_rebuild_industry_cli_flag(monkeypatch) -> None:
    from contextlib import contextmanager

    from jobs import amfi_disclosures as job

    seen = {}

    @contextmanager
    def fake_job(name):
        class Run:
            def record(self, k, v):
                pass
        yield Run()

    monkeypatch.setattr(job, "track_job", fake_job)
    monkeypatch.setattr(job, "clear_api_cache", lambda: None)
    monkeypatch.setattr(job, "sync_amfi_disclosures",
                        lambda **kw: seen.update(kw) or {"industry_aum_rows": 1})
    assert job.main(["--rebuild-industry"]) == 0
    assert seen == {"full": False, "reload": False, "rebuild_industry": True}
    monkeypatch.setattr(job, "sync_monthly_ter", lambda n, reload: {"ter_months": n})
    monkeypatch.setattr(job, "refresh_industry_aum", lambda: seen.setdefault("ter_rebuild", 3))
    assert job.main(["--ter-months", "2", "--rebuild-industry"]) == 0
    assert seen["ter_rebuild"] == 3
