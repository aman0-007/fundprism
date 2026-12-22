"""Integration tests for the extended endpoints (run against the local dev database)."""

from fastapi.testclient import TestClient

from app.main import app

# Present in both the full and the limited (5-AMC) bootstrap; see BACKEND_GUIDE.md.
FUND = 118989  # HDFC Mid Cap Fund - Direct Growth
OTHER = 119775  # Kotak Mid Cap Fund - Direct Growth


def _benchmark_id(client: TestClient, code: str) -> int:
    """Benchmark ids depend on insert order, so tests resolve them by code."""
    return next(b["benchmark_id"] for b in client.get("/api/v1/benchmarks").json()
                if b["code"] == code)


def test_openapi_documents_all_routes() -> None:
    with TestClient(app) as client:
        spec = client.get("/openapi.json").json()
    tags = {t["name"] for t in spec["tags"]}
    for path, ops in spec["paths"].items():
        op = ops["get"]
        assert op.get("summary"), path
        assert set(op["tags"]) <= tags, path
    assert "/api/v1/funds/{scheme_code}/benchmark-comparison" in spec["paths"]
    assert "/api/v1/data-status" in spec["paths"]
    assert "/api/v1/funds/{scheme_code}/aum-history" in spec["paths"]


def test_nav_custom_range_and_validation() -> None:
    with TestClient(app) as client:
        ok = client.get(f"/api/v1/funds/{FUND}/nav",
                        params={"start_date": "2024-01-01", "end_date": "2024-03-31"})
        assert ok.status_code == 200
        body = ok.json()
        assert body["period"] == "CUSTOM"
        assert body["points"][0]["nav_date"] >= "2024-01-01"
        assert body["as_of_date"] <= "2024-03-31"
        bad = client.get(f"/api/v1/funds/{FUND}/nav",
                         params={"start_date": "2024-03-31", "end_date": "2024-01-01"})
        assert bad.status_code == 400


def test_benchmark_comparison_and_rolling_risk() -> None:
    with TestClient(app) as client:
        cmp_ = client.get(f"/api/v1/funds/{FUND}/benchmark-comparison", params={"period": "3Y"})
        assert cmp_.status_code == 200
        body = cmp_.json()
        assert body["growth_of_10000"][0]["fund_value"] == 10000.0
        assert set(body["rolling"]) == {"1Y", "3Y", "5Y"}
        assert client.get(f"/api/v1/funds/{FUND}/rolling-risk").status_code == 200
        assert client.get("/api/v1/funds/999999999/rolling-risk").status_code == 404


def test_peer_category_and_status_endpoints() -> None:
    with TestClient(app) as client:
        for path in (f"/api/v1/funds/{FUND}/peers", f"/api/v1/funds/{FUND}/peer-ranks",
                     f"/api/v1/funds/{FUND}/profile", f"/api/v1/funds/{FUND}/managers",
                     f"/api/v1/funds/{FUND}/facts/history", "/api/v1/categories",
                     f"/api/v1/funds/{FUND}/holdings/dates",
                     f"/api/v1/funds/{FUND}/portfolio/history"):
            assert client.get(path).status_code == 200, path
        status = client.get("/api/v1/data-status").json()
        assert any(d["name"] == "nav_history" for d in status["datasets"])


def test_tools_extensions() -> None:
    with TestClient(app) as client:
        nifty50 = _benchmark_id(client, "NIFTY50_TRI")
        corr = client.get("/api/v1/tools/correlation",
                          params={"scheme_codes": f"{FUND},{OTHER}", "benchmark_ids": nifty50})
        assert corr.status_code == 200
        body = corr.json()
        assert len(body["matrix"]) == 3 and body["labels"][2] == "NIFTY50_TRI"
        assert body["as_of_date"] is not None
        missing = client.get("/api/v1/tools/correlation",
                             params={"scheme_codes": f"{FUND},{OTHER}", "benchmark_ids": "9999"})
        assert missing.status_code == 404
        matrix = client.get("/api/v1/tools/overlap-matrix",
                            params={"scheme_codes": f"{FUND},{OTHER}"})
        assert matrix.status_code == 200
        assert matrix.json()["matrix"][0][1] == matrix.json()["matrix"][1][0]


def test_amfi_aum_and_ter_endpoints() -> None:
    with TestClient(app) as client:
        aum = client.get(f"/api/v1/funds/{FUND}/aum-history")
        assert aum.status_code == 200
        body = aum.json()
        assert body["basis"] == "QUARTERLY_AVERAGE"
        if body["points"]:  # filled by `jobs.amfi_disclosures`
            latest = body["points"][-1]
            assert body["as_of_date"] == latest["period_end"]
            assert latest["fund_aaum_cr"] >= (latest["aaum_cr"] or 0)
        assert client.get("/api/v1/funds/999999999/aum-history").status_code == 404

        fund = client.get(f"/api/v1/funds/{FUND}").json()
        assert {"aum_as_of_date", "aum_source", "ter_as_of_date"} <= set(fund)
        profile = client.get(f"/api/v1/funds/{FUND}/profile").json()
        assert {"ter_as_of_date", "ter_source"} <= set(profile["costs"])
        assert {"aaum_rank", "top_half_3y_pct"} <= set(profile["amc"])
        names = {d["name"] for d in client.get("/api/v1/data-status").json()["datasets"]}
        assert {"fund_aum_quarterly", "fund_ter"} <= names
