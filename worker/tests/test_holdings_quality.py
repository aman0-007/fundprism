"""Holdings weight repair, safe replacement, file import, blended index lists, riskometer."""

import logging
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest

from ingest.holdings_client import normalize_weights

ISINS = [f"INE{i:06d}01{i % 10}" for i in range(100)]


def _rows(*weights: Any, cash: Any = None) -> list[dict[str, Any]]:
    rows = [{"stock_name": f"Co {i}", "isin": ISINS[i], "weight_pct": w}
            for i, w in enumerate(weights)]
    if cash is not None:
        rows.append({"stock_name": "TREPS", "weight_pct": cash})
    return rows


@contextmanager
def _captured_log(logger: logging.Logger):
    """Collects a module logger's messages (app loggers do not propagate to caplog)."""
    messages: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: messages.append(record.getMessage())
    logger.addHandler(handler)
    try:
        yield messages
    finally:
        logger.removeHandler(handler)


def _weights(raw: list[dict[str, Any]]) -> list[float]:
    rows, _ = normalize_weights(raw)
    return [round(r.weight, 4) for r in rows]


# --- 1. reading weights ------------------------------------------------------------------

def test_fractions_with_negative_cash_use_signed_sum() -> None:
    weights = _weights(_rows(0.9726, 0.0421, 0.2683, cash=-0.2829))
    assert weights == [97.26, 4.21, 26.83, -28.29]
    assert sum(weights) == pytest.approx(100.01)


def test_percent_list_with_small_signed_sum_is_not_read_as_fractions() -> None:
    weights = _weights(_rows(60, -59.5, 0.7))
    assert weights == [60.0, -59.5, 0.7]  # adds up to 1.2 but rows are beyond +-1.5
    assert sum(weights) == pytest.approx(1.2)


def test_cash_carrying_an_extra_one_is_repaired() -> None:
    rows, report = normalize_weights(_rows(0.5, 0.492, cash=1.008))
    assert [round(r.weight, 4) for r in rows] == [50.0, 49.2, 0.8]
    assert any("cash" in r for r in report.repairs)


def test_mixed_units_rows_below_0_1_are_scaled() -> None:
    weights = _weights(_rows(*([0.99] * 29 + [0.0433] * 16)))
    assert weights[:29] == [0.99] * 29
    assert weights[29:] == [4.33] * 16
    assert sum(weights) == pytest.approx(97.99)


def test_incomplete_percent_list_is_left_alone() -> None:
    weights = _weights(_rows(*([2.65] * 20)))
    assert weights == [2.65] * 20
    assert sum(weights) == pytest.approx(53.0)


def test_mixed_repair_is_dropped_when_it_does_not_complete_the_list() -> None:
    weights = _weights(_rows(*([0.9] * 20 + [0.05] * 2)))  # 18.1 -> 27.9: not 95-105
    assert weights == [0.9] * 20 + [0.05] * 2


def test_complete_percent_list_with_cash_2_is_unchanged() -> None:
    weights = _weights(_rows(60, 38, cash=2))
    assert weights == [60.0, 38.0, 2.0]


def test_same_isin_rows_are_added_up_and_exact_repeats_skipped() -> None:
    raw = [
        {"stock_name": "A Ltd", "isin": ISINS[0], "weight_pct": 3},
        {"stock_name": "A Ltd (partly paid)", "isin": ISINS[0], "weight_pct": 2},
        {"stock_name": "A Ltd (partly paid)", "isin": ISINS[0], "weight_pct": 2},
    ]
    rows, report = normalize_weights(raw)
    assert [(r.isin, r.weight) for r in rows] == [(ISINS[0], 5.0)]
    assert report.skipped["exact repeat"] == 1


def test_total_rows_are_dropped() -> None:
    raw = _rows(60, 40) + [{"stock_name": "Grand Total", "weight_pct": 100},
                           {"stock_name": "Sub-Total", "weight_pct": 60},
                           {"stock_name": "Total", "weight_pct": 100}]
    rows, report = normalize_weights(raw)
    assert [r.weight for r in rows] == [60.0, 40.0]
    assert report.skipped["total row"] == 3


def test_company_named_total_with_a_real_isin_is_kept() -> None:
    raw = _rows(60, 30) + [
        {"stock_name": "Total Transport Systems Ltd", "isin": "INE336X01012", "weight_pct": 10},
        {"stock_name": "Grand Total", "weight_pct": 100},
        {"stock_name": "Grand Total", "isin": "-", "weight_pct": 100},
    ]
    rows, report = normalize_weights(raw)
    assert [(r.name, r.weight) for r in rows][-1] == ("Total Transport Systems Ltd", 10.0)
    assert sum(r.weight for r in rows) == 100.0
    assert report.skipped["total row"] == 2


@pytest.mark.parametrize(("raw", "expected"), [("9.1%", 9.1), (" 7.25 ", 7.25), (12, 12.0)])
def test_text_weights(raw: Any, expected: float) -> None:
    rows, _ = normalize_weights([{"stock_name": "A", "isin": ISINS[0], "weight_pct": raw}])
    assert [r.weight for r in rows] == [expected]


def test_text_weight_with_thousands_separator_is_read() -> None:
    from ingest.holdings_client import _to_weight

    assert _to_weight("1,234.5") == 1234.5
    assert _to_weight("9.1%") == 9.1
    assert _to_weight("abc") is None


def test_fetch_logs_report_and_warns_on_non_month_end(monkeypatch) -> None:
    from types import SimpleNamespace

    from ingest import holdings_client

    monkeypatch.setattr(holdings_client, "get_settings", lambda: SimpleNamespace(
        holdings_api_url="https://x/{scheme_code}", holdings_api_key="k", holdings_api_host="",
        holdings_max_retries=0, holdings_aum_unit="none"))
    monkeypatch.setattr(holdings_client, "_get_with_retry", lambda *_a: {
        "snapshot": {"snapshot_date": "2026-11-28"},
        "holdings": _rows("0.6", "0.4") + [{"stock_name": "Grand Total", "weight_pct": 1}],
    })
    with _captured_log(holdings_client.logger) as messages:
        result = holdings_client.fetch_scheme_holdings(7)
    assert [h["weight_pct"] for h in result["holdings"]] == [60.0, 40.0]
    assert result["weight_total"] == 100.0
    assert result["as_of_date"] == date(2026, 11, 28)  # date is not changed
    text = "\n".join(messages)
    assert "3 rows received, 1 skipped (1 total row)" in text
    assert "add up to 100.00%" in text and "fractions" in text
    assert "not a month end" in text


# --- 2. saving holdings ------------------------------------------------------------------

class FakeDb:
    """Just enough of fund_holdings for replace_fund_holdings (SELECT SUM / DELETE / INSERT)."""

    def __init__(self) -> None:
        self.table: dict[tuple[int, date], list[dict[str, Any]]] = {}
        self.transactions = 0

    @contextmanager
    def connection(self):
        self.transactions += 1
        db = self

        class Cursor:
            result: Any = None

            def __enter__(self):
                return self

            def __exit__(self, *_a) -> None:
                pass

            def execute(self, sql: str, params: tuple) -> None:
                key = (params[0], params[1])
                if sql.startswith("SELECT SUM"):
                    rows = db.table.get(key)
                    total = sum(r["weight_pct"] for r in rows) if rows else None
                    self.result = {"total": total}
                elif sql.startswith("DELETE"):
                    db.table.pop(key, None)

            def executemany(self, sql: str, rows: list[dict[str, Any]]) -> None:
                assert sql.startswith("INSERT")
                for r in rows:
                    db.table.setdefault((r["scheme_code"], r["as_of_date"]), []).append(r)

            def fetchone(self) -> Any:
                return self.result

        class Conn:
            def cursor(self):
                return Cursor()

        yield Conn()


@pytest.fixture
def fake_db(monkeypatch) -> FakeDb:
    from repositories import holdings_repo

    db = FakeDb()
    monkeypatch.setattr(holdings_repo, "get_connection", db.connection)
    return db


def _holdings(*weights: float) -> list[dict[str, Any]]:
    return [{"stock_isin": ISINS[i], "stock_name": f"Co {i}", "asset_class": "EQUITY",
             "weight_pct": w} for i, w in enumerate(weights)]


D = date(2026, 11, 30)


def test_new_list_removes_old_rows(fake_db: FakeDb) -> None:
    from repositories.holdings_repo import replace_fund_holdings

    assert replace_fund_holdings(1, D, _holdings(50, 30, 20)) == 3
    assert replace_fund_holdings(1, D, [{**_holdings(60)[0], "stock_isin": "INE999Z01011"},
                                        {**_holdings(0, 40)[1]}]) == 2
    stored = fake_db.table[(1, D)]
    assert {r["stock_isin"] for r in stored} == {"INE999Z01011", ISINS[1]}
    assert fake_db.transactions == 2  # one transaction per replacement


def test_incomplete_list_does_not_replace_complete_one(fake_db: FakeDb) -> None:
    from repositories.holdings_repo import replace_fund_holdings

    replace_fund_holdings(1, D, _holdings(60, 40))
    assert replace_fund_holdings(1, D, _holdings(30, 20)) == 0
    assert [r["weight_pct"] for r in fake_db.table[(1, D)]] == [60, 40]
    # an incomplete list may replace another incomplete one, and a complete one always wins
    replace_fund_holdings(2, D, _holdings(30))
    assert replace_fund_holdings(2, D, _holdings(20, 10)) == 2
    assert replace_fund_holdings(2, D, _holdings(70, 29)) == 2


def test_job_logs_incomplete_and_empty_funds(monkeypatch) -> None:
    from jobs import monthly_holdings as job

    @contextmanager
    def fake_job(_name: str):
        class Run:
            def record(self, *_a) -> None:
                pass
        yield Run()

    results = {
        1: {"holdings": _holdings(60, 40), "weight_total": 100.0},
        2: {"holdings": _holdings(30, 23), "weight_total": 53.0},
        3: {"holdings": [], "weight_total": 0.0},
        4: None,
    }
    monkeypatch.setattr(job, "fetch_scheme_holdings", lambda code: results[code] and {
        **results[code], "scheme_code": code, "as_of_date": D, "aum_cr": None, "ber_pct": None})
    monkeypatch.setattr(job, "update_fund_aum", lambda *_a: None)
    monkeypatch.setattr(job, "replace_fund_holdings", lambda _c, _d, rows: len(rows))
    monkeypatch.setattr(job, "refresh_derived_security_data", lambda: {})
    monkeypatch.setattr(job, "refresh_portfolio_stats", lambda _s: 0)
    monkeypatch.setattr(job, "track_job", fake_job)
    monkeypatch.setattr(job, "clear_api_cache", lambda: 0)
    monkeypatch.setattr(job.time, "sleep", lambda _s: None)
    with _captured_log(job.logger) as messages:
        job.run_monthly_holdings([1, 2, 3, 4])
    out = "\n".join(messages)
    assert "1 schemes have incomplete holdings (weights outside 95-105%): 2 (53.00%)" in out
    assert "2 schemes have no holdings: 3 4" in out


def test_one_fund_failing_to_save_does_not_stop_the_others(monkeypatch) -> None:
    from jobs import monthly_holdings as job

    @contextmanager
    def fake_job(_name: str):
        class Run:
            def record(self, *_a) -> None:
                pass
        yield Run()

    saved: list[int] = []

    def fake_replace(code: int, _d: date, rows: list[dict[str, Any]]) -> int:
        if code == 2:
            raise RuntimeError("numeric field overflow")
        saved.append(code)
        return len(rows)

    monkeypatch.setattr(job, "fetch_scheme_holdings", lambda code: {
        "scheme_code": code, "as_of_date": D, "aum_cr": None, "ber_pct": None,
        "holdings": _holdings(60, 40), "weight_total": 100.0})
    monkeypatch.setattr(job, "update_fund_aum", lambda *_a: None)
    monkeypatch.setattr(job, "replace_fund_holdings", fake_replace)
    monkeypatch.setattr(job, "refresh_derived_security_data", lambda: {})
    monkeypatch.setattr(job, "refresh_portfolio_stats", lambda _s: 0)
    monkeypatch.setattr(job, "track_job", fake_job)
    monkeypatch.setattr(job, "clear_api_cache", lambda: 0)
    monkeypatch.setattr(job.time, "sleep", lambda _s: None)
    with _captured_log(job.logger) as messages:
        job.run_monthly_holdings([1, 2, 3])
    out = "\n".join(messages)
    assert saved == [1, 3]
    assert "Saving holdings failed for scheme 2: numeric field overflow" in out
    assert "1 schemes failed to fetch or save" in out and "monthly_holdings 2" in out


# --- 3. holdings from a file -------------------------------------------------------------

_CSV = """scheme_code,as_of_date,isin,security_name,asset_class,industry,weight_pct
101,2026-11-30,INE002A01018,Reliance Industries,EQUITY,Refineries,60.5%
101,2026-11-30,INE040A01034,HDFC Bank,,Banks,30
101,2026-11-30,INE040A01034,HDFC Bank,,Banks,5
101,2026-11-30,INE040A01034,HDFC Bank,,Banks,5
101,2026-11-30,IN0020230085,7.18% GOI 2033,,,4.5
202,2026-11-30,INE002A01018,Reliance Industries,EQUITY,Refineries,40
"""


def test_fund_holdings_file_is_parsed_with_duplicates_added_up() -> None:
    from ingest.reference_data import decode_records, parse_records

    batch = parse_records("fund_holdings", decode_records(_CSV.encode(), "h.csv"))
    hdfc = [r for r in batch.rows if r["isin"] == "INE040A01034"]
    assert len(hdfc) == 1 and hdfc[0]["weight_pct"] == 35.0  # 30 + 5, repeat of 5 skipped
    assert batch.errors == []


def test_fund_holdings_import_rejects_incomplete_lists(monkeypatch) -> None:
    from ingest.reference_data import decode_records, parse_records
    from repositories import reference_repo

    saved: dict[tuple[int, date], list[dict[str, Any]]] = {}
    monkeypatch.setattr(reference_repo, "_existing_scheme_codes", lambda codes: set(codes))

    def fake_replace(code: int, as_of: date, rows: list[dict[str, Any]]) -> int:
        saved[(code, as_of)] = rows
        return len(rows)

    monkeypatch.setattr(reference_repo, "replace_fund_holdings", fake_replace)
    batch = parse_records("fund_holdings", decode_records(_CSV.encode(), "h.csv"))
    assert reference_repo.write_fund_holdings(batch.rows, "factsheet") == 3
    assert list(saved) == [(101, D)]  # scheme 202 adds up to 40 %: rejected
    by_isin = {r["stock_isin"]: r for r in saved[(101, D)]}
    assert by_isin["IN0020230085"]["asset_class"] == "DEBT"
    assert by_isin["IN0020230085"]["issuer"] == "Government of India"
    assert by_isin["INE040A01034"]["asset_class"] == "EQUITY"
    assert by_isin["INE002A01018"]["industry"] == "Refineries"


# --- 4. blended Nifty LargeMidcap 250 ----------------------------------------------------

def test_blend_of_two_indices_adds_up_to_100() -> None:
    from calculators.derived_reference import blend_constituents

    nifty100 = [{"isin": f"L{i}", "weight_pct": w} for i, w in enumerate([3.0] * 33)] + [
        {"isin": "BOTH", "weight_pct": 1.0}]
    midcap = [{"isin": f"M{i}", "weight_pct": 0.7} for i in range(149)] + [
        {"isin": "BOTH", "weight_pct": 0.7}]
    rows = blend_constituents([(50.0, nifty100), (50.0, midcap)])
    weights = {r["isin"]: r["weight_pct"] for r in rows}
    assert sum(weights.values()) == pytest.approx(100.0, abs=1e-9)
    assert len(rows) == 33 + 149 + 1  # the shared company appears once
    assert weights["BOTH"] == pytest.approx(50 * 1 / 100 + 50 * 0.7 / 105, abs=1e-3)
    assert sum(w for k, w in weights.items() if k.startswith("L")) == pytest.approx(
        49.5, abs=0.01)  # 4-decimal rounding residue goes to the largest line
    assert blend_constituents([(50.0, nifty100), (50.0, [])]) == []


def test_blend_is_saved_only_without_a_real_list(monkeypatch) -> None:
    from services import derived_reference as svc

    benchmarks = {"NIFTY_LARGEMIDCAP250_TRI": {"benchmark_id": 1},
                  "NIFTY100_TRI": {"benchmark_id": 2}, "NIFTY_MIDCAP150_TRI": {"benchmark_id": 3}}
    legs = {2: (date(2026, 11, 30), [{"isin": "A", "weight_pct": 100.0}]),
            3: (date(2026, 10, 31), [{"isin": "B", "weight_pct": 100.0}])}
    saved: list[tuple] = []
    monkeypatch.setattr(svc, "get_benchmark_sources", lambda: benchmarks)
    monkeypatch.setattr(svc, "latest_constituents", lambda bench_id: legs[bench_id])
    monkeypatch.setattr(svc, "replace_blend_constituents",
                        lambda b, d, rows, src: saved.append((b, d, rows, src)) or len(rows))

    monkeypatch.setattr(svc, "has_constituents_other_than", lambda _b, _s: False)
    assert svc.derive_blended_constituents() == 2
    bench, as_of, rows, source = saved[-1]
    assert (bench, as_of, source) == (1, date(2026, 10, 31), "DERIVED_BLEND")
    assert {r["isin"]: r["weight_pct"] for r in rows} == {"A": 50.0, "B": 50.0}

    monkeypatch.setattr(svc, "has_constituents_other_than", lambda _b, _s: True)
    assert svc.derive_blended_constituents() == 0
    assert saved[-1] == (1, None, [], "DERIVED_BLEND")  # real list wins: blend removed


# --- 5. riskometer -----------------------------------------------------------------------

def test_riskometer_accepts_only_sebi_levels() -> None:
    from ingest.reference_data import parse_records

    good = [{"scheme_code": "1", "riskometer": "Low to Moderate"},
            {"scheme_code": "2", "riskometer": "very high"}]
    batch = parse_records("fund_profile", good)
    assert [r["riskometer"] for r in batch.rows] == ["LOW TO MODERATE", "VERY HIGH"]

    bad = good * 10 + [{"scheme_code": "3", "riskometer": "Medium"}]
    batch = parse_records("fund_profile", bad)
    assert batch.errors and "riskometer='MEDIUM'" in batch.errors[0]
    assert {r["scheme_code"] for r in batch.rows} == {1, 2}


# --- 6. NSE sector file ------------------------------------------------------------------

def test_nse_total_market_csv_becomes_security_master() -> None:
    from ingest.reference_data import parse_records
    from scripts.nse_security_master import convert_text

    nse = ("Company Name,Industry,Symbol,Series,ISIN Code\n"
           "Reliance Industries Ltd.,Oil Gas & Consumable Fuels,RELIANCE,EQ,INE002A01018\n"
           "HDFC Bank Ltd.,Financial Services,HDFCBANK,EQ,INE040A01034\n"
           "No Isin Ltd.,Services,NOISIN,EQ,\n")
    out = convert_text(nse)
    assert out.splitlines() == [
        "isin,security_name,sector",
        "INE002A01018,Reliance Industries Ltd.,Oil Gas & Consumable Fuels",
        "INE040A01034,HDFC Bank Ltd.,Financial Services",
    ]
    import csv
    import io

    batch = parse_records("security_master", list(csv.DictReader(io.StringIO(out))))
    assert batch.rows[1]["sector"] == "Financial Services"
