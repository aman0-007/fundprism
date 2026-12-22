"""Category returns table (A1) and industry AUM (A3) calculators."""

from datetime import date

import pandas as pd
import pytest

from calculators.aum_flows import UNCLASSIFIED, industry_rows, plan_flows
from calculators.period_ranks import (
    build_period_rank_rows,
    dates_needed,
    last_completed_month_end,
    period_return_pct,
    period_start,
)

END = date(2026, 12, 21)


def _meta(n: int) -> pd.DataFrame:
    return pd.DataFrame({"sebi_category": ["Mid Cap Fund"] * n, "plan_type": ["DIRECT"] * n},
                        index=pd.Index(range(1, n + 1), name="scheme_code"))


def test_period_return_is_plain_up_to_1y_and_cagr_beyond() -> None:
    assert period_return_pct("1Y", (date(2025, 12, 21), 100.0), (END, 112.0)) == (
        pytest.approx(12.0))
    three_years = period_return_pct("3Y", (date(2023, 12, 21), 100.0), (END, 133.1))
    assert three_years == pytest.approx(10.0, abs=0.01)
    assert period_start(END, "10Y") == date(2016, 12, 21)
    assert last_completed_month_end(END) == date(2026, 11, 30)


def test_period_ranks_share_one_end_date_and_skip_young_funds() -> None:
    navs_on: dict[date, dict[int, tuple[date, float]]] = {d: {} for d in dates_needed(END)}
    for code in range(1, 7):  # six funds, fund 6 launched 2 years ago
        for d in navs_on:
            if code == 6 and d < date(2024, 12, 1):
                continue
            years_back = (END - d).days / 365.25
            navs_on[d][code] = (d, 100.0 * (1.0 + 0.02 * code) ** (-years_back))
    rows = build_period_rank_rows(_meta(6), END, navs_on, min_peers=5)
    assert {r.end_date for r in rows} == {END}
    by = {(r.scheme_code, r.period): r for r in rows}
    assert (6, "3Y") not in by and (6, "1Y") in by  # too young for 3Y
    assert by[(6, "1Y")].rank == 1 and by[(1, "1Y")].rank == 6
    assert by[(6, "1Y")].quartile == 1 and by[(1, "1Y")].quartile == 4
    assert by[(6, "1Y")].previous_rank == 1
    assert "3Y" not in {r.period for r in rows if r.peer_count < 5}  # 5 funds: still ranked
    assert all(r.start_date == period_start(END, r.period) for r in rows)


def _aaum(code: int, start: date, end: date, aum: float, fund: str = "P",
          cat: str | None = "Mid Cap Fund", amc: str = "A") -> dict:
    return {"scheme_code": code, "period_start": start, "period_end": end, "aaum_cr": aum,
            "parent_fund_id": fund, "option_type": "GROWTH", "sebi_category": cat,
            "amc_name": amc}


Q1 = (date(2026, 1, 1), date(2026, 3, 31))
Q2 = (date(2026, 4, 1), date(2026, 6, 30))


def test_industry_flows_use_the_aum_history_formula() -> None:
    rows = [_aaum(1, *Q1, 100.0), _aaum(1, *Q2, 130.0),
            _aaum(2, *Q1, 50.0), _aaum(2, *Q2, 60.0),  # sibling plan without NAVs
            _aaum(3, *Q2, 40.0, fund="Q", cat=None)]
    navs = {(1, Q1[0]): 10.0, (1, Q2[0]): 11.0}
    flows = plan_flows([r for r in rows if r["parent_fund_id"] == "P"], navs)
    assert flows[(1, Q2[1])] == pytest.approx((20.0, 10.0))  # 130 - 100 x 1.1
    assert flows[(2, Q2[1])] == pytest.approx((5.0, 5.0))    # borrows growth 1.1
    out = {(r.period_end, r.sebi_category): r for r in industry_rows(rows, navs)}
    q2 = out[(Q2[1], "Mid Cap Fund")]
    assert (q2.aaum_cr, q2.net_flow_est_cr, q2.flow_covered_aaum_cr) == (190.0, 25.0, 190.0)
    assert out[(Q1[1], "Mid Cap Fund")].net_flow_est_cr is None  # no previous quarter
    unclassified = out[(Q2[1], UNCLASSIFIED)]
    assert unclassified.aaum_cr == 40.0 and unclassified.flow_covered_aaum_cr == 0.0
