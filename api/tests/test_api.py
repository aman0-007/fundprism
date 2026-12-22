from fastapi.testclient import TestClient

from app.main import app

# Present in both the full and the limited (5-AMC) bootstrap; see BACKEND_GUIDE.md.
FUND = 118989  # HDFC Mid Cap Fund - Direct Growth


def test_health() -> None:
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


def test_fund_detail_and_charts() -> None:
    with TestClient(app) as client:
        detail = client.get(f"/api/v1/funds/{FUND}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["scheme_code"] == FUND
        assert body["metrics"] is not None

        charts = client.get(f"/api/v1/funds/{FUND}/charts")
        assert charts.status_code == 200
        assert len(charts.json()["drawdown"]) > 0


def test_screener_and_search() -> None:
    with TestClient(app) as client:
        screener = client.get("/api/v1/screener?sort_by=ret_3y&sort_dir=desc")
        assert screener.status_code == 200
        assert screener.json()["total"] >= 2

        search = client.get("/api/v1/search?q=parag")
        assert search.status_code == 200
        assert len(search.json()) > 0


def test_sip_backtest() -> None:
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/tools/backtest",
            params={
                "scheme_code": FUND,
                "mode": "SIP",
                "amount": 10000,
                "start_date": "2021-01-01",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["current_value"] > data["total_invested"]
        assert data["xirr_pct"] is not None