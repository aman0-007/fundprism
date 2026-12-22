from datetime import date, datetime

import pandas as pd

from domain.scheme_names import SchemePlan, build_scheme_index, scheme_match_key
from ingest.amfi_disclosures import (
    TerRecord,
    parse_aaum_payload,
    parse_quarter_label,
    parse_ter_frame,
)
from services.amfi_disclosures import ter_months_to_sync, ter_rows_for_month


def test_parse_quarter_label() -> None:
    assert parse_quarter_label("April - June 2026") == (date(2026, 4, 1), date(2026, 6, 30))
    assert parse_quarter_label("January - March 2011") == (date(2011, 1, 1), date(2011, 3, 31))
    assert parse_quarter_label("October - December 2025") == (
        date(2025, 10, 1), date(2025, 12, 31)
    )
    assert parse_quarter_label("Annual 2026") is None


def test_parse_aaum_payload_converts_lakh_to_crore() -> None:
    payload = {"data": [{
        "Mfname": "PPFAS Mutual Fund",
        "schemes": [
            {"AMFI_Code": 122639, "AverageAumForTheMonth": {
                "ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas": 9377503.7,
                "FundOfFundsDomestic": 0}},
            {"AMFI_Code": 999, "AverageAumForTheMonth": {
                "ExcludingFundOfFundsDomesticButIncludingFundOfFundsOverseas": 1000,
                "FundOfFundsDomestic": 260}},
            {"AMFI_Code": None, "AverageAumForTheMonth": {}},
        ],
    }]}
    rows = {r["scheme_code"]: r for r in parse_aaum_payload(payload)}
    assert rows[122639]["aaum_cr"] == 93775.04  # INR lakh -> crore
    assert rows[999] == {"scheme_code": 999, "aaum_cr": 12.6, "fof_domestic_cr": 2.6}
    assert len(rows) == 2


def _ter_frame(base_label: str) -> pd.DataFrame:
    return pd.DataFrame({
        "Scheme Name": ["X Flexi Cap Fund", "X Flexi Cap Fund", "Y Liquid Fund", None],
        "TER Date": pd.to_datetime(["2026-11-01", "2026-11-30", "2026-11-30", None]),
        f"Regular Plan - {base_label} (%)": [1.5, 1.4, 0.2, None],
        "Regular Plan - Total TER (%)": [1.7, 1.6, 0.25, None],
        f"Direct Plan - {base_label} (%)": [0.6, 0.5, 0.1, None],
        "Direct Plan - Total TER (%)": [0.7, 0.65, None, None],
    })


def test_parse_ter_frame_keeps_last_day_in_both_layouts() -> None:
    for base in ("Base Expense Ratio (BER)", "Base TER"):
        records = {r.scheme_name: r for r in parse_ter_frame(_ter_frame(base))}
        flexi = records["X Flexi Cap Fund"]
        assert flexi.ter_date == date(2026, 11, 30)
        assert flexi.total_pct == {"REGULAR": 1.6, "DIRECT": 0.65}
        assert flexi.base_pct == {"REGULAR": 1.4, "DIRECT": 0.5}
        assert records["Y Liquid Fund"].total_pct == {"REGULAR": 0.25}  # no Direct value
        assert len(records) == 2  # disclaimer / blank rows dropped


def test_scheme_index_matches_plans_and_drops_cross_amc_names() -> None:
    assert scheme_match_key("ICICI Prudential Nifty 50 Index Fund - Cumulative") == (
        "icici prudential nifty 50 index fund"
    )
    funds = [
        {"scheme_code": 1, "scheme_name": "X Flexi Cap Fund - Direct Plan - Growth",
         "plan_type": "DIRECT", "amc_name": "X MF"},
        {"scheme_code": 2, "scheme_name": "X Flexi Cap Fund - Regular Plan - IDCW",
         "plan_type": "REGULAR", "amc_name": "X MF"},
        {"scheme_code": 3, "scheme_name": "Liquid Fund - Direct Growth",
         "plan_type": "DIRECT", "amc_name": "A MF"},
        {"scheme_code": 4, "scheme_name": "Liquid Fund - Direct Growth",
         "plan_type": "DIRECT", "amc_name": "B MF"},
    ]
    index = build_scheme_index(funds)
    assert index["x flexi cap fund"] == [SchemePlan(1, "DIRECT"), SchemePlan(2, "REGULAR")]
    assert "liquid fund" not in index  # ambiguous across AMCs


def test_ter_rows_for_month() -> None:
    index = {"x flexi cap fund": [SchemePlan(1, "DIRECT"), SchemePlan(2, "REGULAR")]}
    records = [
        TerRecord("X Flexi Cap Fund", date(2026, 11, 29), {"REGULAR": 1.6, "DIRECT": 0.65},
                  {"DIRECT": 0.5}),
        TerRecord("Unknown Fund", date(2026, 11, 30), {"DIRECT": 1.0}, {}),
    ]
    facts, costs, unmatched = ter_rows_for_month(records, index)
    assert unmatched == 1
    assert {(f["scheme_code"], f["as_of_date"], f["ter_pct"]) for f in facts} == {
        (1, date(2026, 11, 29), 0.65), (2, date(2026, 11, 29), 1.6)  # last published day
    }
    assert {c["scheme_code"]: c["ber_pct"] for c in costs} == {1: 0.5, 2: None}


def test_ter_months_to_sync() -> None:
    today = date(2026, 12, 22)
    assert ter_months_to_sync(today, 2, {}, 7) == [
        date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 31)
    ]
    loaded = {
        date(2026, 10, 31): datetime(2026, 11, 5),   # loaded after month end: final
        date(2026, 11, 30): datetime(2026, 11, 20),  # loaded mid-month, 32 days ago: refresh
        date(2026, 12, 31): datetime(2026, 12, 20),  # running month, 2 days ago: not yet
    }
    assert ter_months_to_sync(today, 2, loaded, 7) == [date(2026, 11, 30)]
