# FundPrism Backend

**FundPrism** is a fully automated, "set-and-forget" Indian Mutual Fund analytics and quantitative portfolio engine. It ingests daily AMFI NAVs, 10+ year historical data, automated proxy benchmarks, and monthly SEBI portfolio holdings, then pre-computes risk-adjusted metrics and serves them through a Redis-cached FastAPI layer.

## Architecture Overview

```text
AMFI / MFapi.in / RapidAPI (SEBI Holdings)
                │
                ▼
      ┌───────────────────┐
      │   Worker (Python) │  Nightly NAVs, Quant Engine, Monthly Holdings
      └─────────┬─────────┘
                │ Writes & Invalidates Cache
        ┌───────┴───────┐
        ▼               ▼
┌───────────────┐ ┌───────────┐
│ TimescaleDB / │ │  Redis 7  │  (12h TTL, LRU 256MB)
│  PostgreSQL   │ │  (Cache)  │
└───────┬───────┘ └─────┬─────┘
        └───────┬───────┘
                ▼
      ┌───────────────────┐
      │   FastAPI (API)   │  Screener, Charts, Overlap, XIRR Backtester
      └─────────┬─────────┘
                │
                ▼
      ┌──────────────────────────────┐
      │   Nginx (Host-level Proxy)   │  Automatic HTTPS & Reverse Proxy
      └──────────────────────────────┘
```

## Core Capabilities

- **Zero-Maintenance Data Pipeline:** Daily AMFI NAV ingestion with an anomaly circuit breaker, resumable 10+ year `MFapi.in` historical backfill, and automated monthly SEBI holdings/AUM/TER sync via RapidAPI.
- **Automated Proxy Benchmarks:** Uses Direct Growth Index Funds (Nifty 50, Nifty Midcap 150, Nifty Smallcap 250) as TRI benchmark proxies—eliminating brittle external web scraping.
- **Quantitative Engine:** Pre-computes trailing returns, calendar-year returns, 3Y/5Y rolling returns, drawdown curves, monthly heatmaps, Alpha, Beta, Sharpe Ratio, R², Tracking Error, and Upside/Downside Capture Ratios.
- **High-Speed API:** Read-heavy endpoints are cached in Redis (fail-open design) and automatically flushed when nightly or monthly worker jobs finish.
- **Investor Tools:** Live SQL-based Portfolio Overlap (by stock ISIN) and a pure-Python Newton-Raphson SIP/Lumpsum XIRR Backtester.

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **API** | Python 3.13, FastAPI, Uvicorn, Pydantic v2, `psycopg` v3 |
| **Worker** | Python 3.13, `httpx`, NumPy/Pandas quant calculators |
| **Database** | PostgreSQL + TimescaleDB (hypertable compression on `nav_history` and `benchmark_history`) |
| **Cache** | Redis 7 (Alpine) |
| **Proxy & Infra** | Docker Compose, Nginx (host-level reverse proxy), GNU Make |
| **Quality** | Ruff (linter/formatter), Pytest |

## Quick Start (Local Development)

1. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Fill in POSTGRES_*, REDIS_URL, and HOLDINGS_API_* keys
   ```

2. **Start core services & apply migrations:**
   ```bash
   make up
   make migrate-up
   ```

3. **Verify health:**
   ```bash
   curl -s http://localhost:8000/health
   # Expected: {"status":"ok","database":"connected","redis":"connected"}
   ```

4. **Run linter & tests:**
   ```bash
   make lint && make test
   ```

## API Endpoints

API v2.0.0 has 38 read-only `GET` endpoints: fund detail, NAV and charts, risk analytics,
benchmark comparison, peers and category ranks, portfolio and attribution, facts and AUM,
categories, industry AUM, benchmarks, the yield curve, the screener and investor tools
(overlap, backtest, correlation). See [`CHARTS_API.md`](./CHARTS_API.md) for every endpoint
and field, and `docs/openapi.yaml` / `docs/swagger.html` for the full spec.

### Interactive API Documentation
Once the API container is running, browse and test all endpoints directly in the browser:
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI Schema:** `http://localhost:8000/openapi.json`

For full operational runbooks, production deployment (`make bootstrap-prod`, `make deploy`, backups), cron setup, and file-by-file documentation, see [`BACKEND_GUIDE.md`](./BACKEND_GUIDE.md).