from datetime import date

import pytest

from ingest.holdings_client import _infer_asset_class
from ingest.reference_data import ReferenceDataError, decode_records, parse_records
from validators.nav_validator import NavRecord, PendingAnomaly, confirm_pending_anomalies


def test_reference_csv_parsing_with_aliases_and_units() -> None:
    content = (
        b"AMFI Code,As Of Date,AUM_CR,TER %\n"
        b"122639,30-11-2026,\"1,23,456.78\",0.63%\n"
        b"122639,30-11-2026,1000,0.60\n"
    )
    records = decode_records(content, "facts.csv")
    # "TER %" is not a known column -> ignored; duplicate keys keep the last row
    batch = parse_records("fund_facts", records)
    assert len(batch.rows) == 1
    assert batch.rows[0]["scheme_code"] == 122639
    assert batch.rows[0]["as_of_date"] == date(2026, 11, 30)
    assert batch.rows[0]["aum_cr"] == 1000.0


def test_reference_rejects_missing_columns_and_bad_files() -> None:
    with pytest.raises(ReferenceDataError):
        parse_records("risk_free_rates", [{"date": "2026-01-01"}])
    bad = [{"date": "2026-01-01", "rate_pct": "99"}] * 10  # above 25 % max
    with pytest.raises(ReferenceDataError):
        parse_records("risk_free_rates", bad)


def test_json_payload_with_data_key() -> None:
    content = b'{"data": [{"factor_code": "smb", "date": "2026-10-31", "return_pct": "1.5"}]}'
    batch = parse_records("factor_returns", decode_records(content, "f.json"))
    assert batch.rows[0]["factor_code"] == "SMB"


def test_asset_class_uses_isin_structure_for_unlabelled_debt() -> None:
    item = {"isin": "IN0020230085"}
    assert _infer_asset_class(item, "7.18% GOI 2033", has_isin=True) == "DEBT"
    assert _infer_asset_class({"isin": "INE406A01037"}, "Aurobindo", has_isin=True) == "EQUITY"
    assert _infer_asset_class({}, "TREPS", has_isin=False) == "CASH"


def test_isin_overrides_provider_equity_label_for_cp_and_cd() -> None:
    cp = {"isin": "INE280A14633", "asset_type": "EQUITY"}  # commercial paper (type 14)
    cd = {"isin": "INE084A16GL8", "asset_type": "EQUITY"}  # certificate of deposit (type 16)
    assert _infer_asset_class(cp, "TITAN COMPANY LTD. CP 03-12-26", has_isin=True) == "DEBT"
    assert _infer_asset_class(cd, "BANK OF INDIA CD 11-12-26", has_isin=True) == "DEBT"
    reit = {"isin": "INE2OVN25015", "asset_type": "EQUITY"}  # REIT units (type 25)
    assert _infer_asset_class(reit, "Bagmane Prime Office REIT", has_isin=True) == "OTHER"
    # Provider label still used when the ISIN is not conclusive
    assert _infer_asset_class({"asset_type": "CASH"}, "Net Receivables", has_isin=False) == "CASH"


def test_quarantined_jump_is_confirmed_by_next_nav() -> None:
    pending = {7: PendingAnomaly(1, 7, date(2026, 12, 17), 50.0)}
    incoming = [
        NavRecord(7, date(2026, 12, 18), 50.5),  # stays near the new level -> genuine
        NavRecord(8, date(2026, 12, 18), 10.0),
    ]
    remaining, confirmed, ids = confirm_pending_anomalies(incoming, pending, threshold_pct=15.0)
    assert ids == [1]
    assert [r.nav for r in confirmed] == [50.0, 50.5]
    assert [r.scheme_code for r in remaining] == [8]


def test_quarantined_spike_that_reverts_is_not_confirmed() -> None:
    pending = {7: PendingAnomaly(1, 7, date(2026, 12, 17), 50.0)}
    remaining, confirmed, ids = confirm_pending_anomalies(
        [NavRecord(7, date(2026, 12, 18), 100.0)], pending, threshold_pct=15.0
    )
    assert ids == [] and confirmed == [] and len(remaining) == 1


# --- holdings API retries -------------------------------------------------------------------

def _mock_holdings_client(monkeypatch, statuses: list[int]) -> list[float]:
    """Serves the given status codes in order; returns the list of sleeps taken."""
    import httpx

    from ingest import holdings_client

    responses = iter(statuses)

    def handler(_request: httpx.Request) -> httpx.Response:
        status = next(responses)
        return httpx.Response(status, json={"holdings": []} if status == 200 else {})

    real_client = httpx.Client
    monkeypatch.setattr(holdings_client.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    sleeps: list[float] = []
    monkeypatch.setattr(holdings_client.time, "sleep", sleeps.append)
    return sleeps


def test_holdings_fetch_retries_429_then_succeeds(monkeypatch) -> None:
    from ingest.holdings_client import _get_with_retry

    sleeps = _mock_holdings_client(monkeypatch, [429, 429, 200])
    assert _get_with_retry("https://x/1", {}, 1, max_retries=5) == {"holdings": []}
    assert sleeps == [2.0, 4.0]


def test_holdings_fetch_gives_up_after_max_retries(monkeypatch) -> None:
    from ingest.holdings_client import HoldingsFetchError, _get_with_retry

    sleeps = _mock_holdings_client(monkeypatch, [429] * 4)
    with pytest.raises(HoldingsFetchError, match="429 after 3 retries"):
        _get_with_retry("https://x/1", {}, 1, max_retries=3)
    assert len(sleeps) == 3


def test_holdings_fetch_404_is_not_covered_and_not_retried(monkeypatch) -> None:
    from ingest.holdings_client import _get_with_retry

    sleeps = _mock_holdings_client(monkeypatch, [404])
    assert _get_with_retry("https://x/1", {}, 1, max_retries=5) is None
    assert sleeps == []


def test_holdings_with_impossible_weight_are_skipped(monkeypatch) -> None:
    from types import SimpleNamespace

    from ingest import holdings_client

    monkeypatch.setattr(holdings_client, "get_settings", lambda: SimpleNamespace(
        holdings_api_url="https://x/{scheme_code}", holdings_api_key="k", holdings_api_host="",
        holdings_max_retries=0, holdings_aum_unit="none"))
    monkeypatch.setattr(holdings_client, "_get_with_retry", lambda *_a: {
        "snapshot": {"snapshot_date": "2026-11-30"},
        "holdings": [
            {"stock_name": "Good Co", "isin": "INE000A01011", "weight_pct": 9.5},
            {"stock_name": "Short future", "weight_pct": -3.2},
            {"stock_name": "308260100.0", "weight_pct": 5886.29},
            {"stock_name": "Some Fund", "weight_pct": -21894.2672},
            {"stock_name": "NaN Co", "weight_pct": "nan"},
        ],
    })
    result = holdings_client.fetch_scheme_holdings(1)
    assert [h["stock_name"] for h in result["holdings"]] == ["Good Co", "Short future"]
