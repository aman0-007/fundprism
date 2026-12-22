from domain.benchmarks import SchemeForMapping, resolve_benchmark
from domain.isin import asset_class_from_isin, is_sovereign, sovereign_issuer
from domain.taxonomy import classify_category, derive_lock_in_years, derive_tax_treatment


def test_category_variants_collapse_to_one_sebi_name() -> None:
    a = classify_category("Open Ended Schemes(Equity Scheme - ELSS)")
    b = classify_category("Open Ended Schemes(Equity Scheme - ELSS- Tax Saver Fund)")
    assert a == b
    assert a.sebi_category == "ELSS" and a.category_group == "EQUITY"
    assert derive_lock_in_years(a) == 3.0
    assert derive_tax_treatment(a) == "EQUITY"


def test_large_and_mid_cap_is_not_mid_cap() -> None:
    assert classify_category(
        "Open Ended Schemes(Equity Scheme - Large & Mid Cap Fund)"
    ).sebi_category == "Large & Mid Cap Fund"
    assert classify_category(
        "Open Ended Schemes(Equity Scheme - Mid Cap Fund)"
    ).sebi_category == "Mid Cap Fund"


def test_legacy_and_current_debt_labels_map_together() -> None:
    legacy = classify_category("Open Ended Schemes(Income/Debt Oriented Scheme - Liquid Fund)")
    current = classify_category("Open Ended Schemes(Debt Scheme - Liquid Fund)")
    assert legacy == current
    assert current.category_group == "DEBT"
    assert derive_tax_treatment(current) == "DEBT_SLAB"


def test_hybrid_spellings_and_passive_groups() -> None:
    a = classify_category(
        "Open Ended Schemes(Hybrid Scheme - Balanced Advantage Fund/ Dynamic Asset Allocation)"
    )
    b = classify_category(
        "Open Ended Schemes(Hybrid Scheme - Dynamic Asset Allocation or Balanced Advantage)"
    )
    assert a == b
    assert derive_tax_treatment(a) is None  # ambiguous: left for imported data
    assert classify_category(
        "Open Ended Schemes(Other Scheme - Index Funds)"
    ).category_group == "INDEX"
    assert classify_category(
        "Open Ended Schemes(Other Scheme - Gold ETF)"
    ).sebi_category == "Gold ETF"
    assert classify_category(
        "Open Ended Schemes(Solution Oriented Schemes ** - Retirement Fund)"
    ).sebi_category == "Retirement Fund"


def test_isin_classification() -> None:
    assert asset_class_from_isin("INE406A01037") == "EQUITY"
    assert asset_class_from_isin("INE001A07RH6") == "DEBT"  # debenture
    assert asset_class_from_isin("IN0020230085") == "DEBT"  # GoI security
    assert asset_class_from_isin("INF209K01YN0") == "OTHER"  # MF units
    assert asset_class_from_isin("US0378331005") is None
    assert is_sovereign("IN2220230123") and sovereign_issuer("IN2220230123") == "State Governments"


def test_benchmark_resolution_precedence() -> None:
    available = {"NIFTY50_TRI": 1, "NIFTY500_TRI": 2}
    names = {"nifty 500 tri": "NIFTY500_TRI", "nifty500_tri": "NIFTY500_TRI"}

    flexi = SchemeForMapping(1, "X Flexi Cap Fund", "Flexi Cap Fund", False)
    assert resolve_benchmark(flexi, available, names) == (2, "CATEGORY_RULE")

    flexi_no_500 = resolve_benchmark(flexi, {"NIFTY50_TRI": 1}, {})
    assert flexi_no_500 == (1, "CATEGORY_RULE")

    index_fund = SchemeForMapping(2, "UTI Nifty 50 Index Fund", "Index Fund - Equity", True)
    assert resolve_benchmark(index_fund, available, names) == (1, "PASSIVE_RULE")

    factor_fund = SchemeForMapping(3, "Nifty 50 Value 20 Index", "Index Fund - Equity", True)
    assert resolve_benchmark(factor_fund, available, names) is None

    official = SchemeForMapping(4, "Y Large Cap", "Large Cap Fund", False, "Nifty 500 TRI")
    assert resolve_benchmark(official, available, names) == (2, "OFFICIAL")


def test_payout_and_reinvestment_options_are_idcw() -> None:
    from ingest.amfi_client import _classify_scheme

    for name in (
        "Motilal Oswal Flexi Cap Fund - Direct Plan - Payout/Reinvestment",
        "Edelweiss NIFTY Large Midcap 250 Index Fund - Direct Plan - Payout",
        "Kotak Banking and PSU Debt Fund - Direct Plan - Monthly Payout of Income "
        "Distribution cum capital withdrawal option",
        "X Fund - Regular Plan - Reinvestment",
    ):
        assert _classify_scheme(name, "Equity")[1] == "IDCW", name
    assert _classify_scheme("Parag Parikh Flexi Cap Fund - Direct Plan - Growth", "")[1] == (
        "GROWTH"
    )
    assert _classify_scheme("X Fund - Bonus Option", "")[1] == "BONUS"
