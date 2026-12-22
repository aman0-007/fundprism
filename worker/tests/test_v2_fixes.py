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
