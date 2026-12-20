# FundPrism Backend — Operations & Architecture Guide

This document is the complete technical reference for building, deploying, operating, and maintaining the FundPrism backend.

---

## 1. Environment Variables (`.env`)

Never commit `.env` to Git. Keep `.env.example` updated as a template.

```env
# PostgreSQL / TimescaleDB
POSTGRES_USER=fundprism
POSTGRES_PASSWORD=strong_password_here
POSTGRES_DB=fundprism
DATABASE_URL=postgresql://fundprism:strong_password_here@db:5432/fundprism

# Redis Cache
REDIS_URL=redis://redis:6379/0

# Freemium Holdings API (MF Forecast via RapidAPI)
HOLDINGS_API_URL=[https://indian-mutual-fund-portfolio-holding.p.rapidapi.com/funds/](https://indian-mutual-fund-portfolio-holding.p.rapidapi.com/funds/){scheme_code}/holdings
HOLDINGS_API_HOST=indian-mutual-fund-portfolio-holding.p.rapidapi.com
HOLDINGS_API_KEY=your_rapidapi_key_here
```

---

## 2. Building & Managing Containers

### Build Specific Containers
```bash
# Build everything
make build

# Rebuild only the API container (after editing api/ or requirements.txt)
docker compose build api && docker compose up -d api

# Rebuild only the Worker image (after editing worker/ or requirements.txt)
docker compose --profile tools build worker
```

### Everyday Make Targets
| Command | What It Does |
| :--- | :--- |
| `make up` | Starts `db`, `redis`, and `api` in detached mode |
| `make down` | Stops and removes running containers (preserves DB volume) |
| `make logs` | Tails live logs for `api`, `db`, and `redis` |
| `make db-shell` | Opens an interactive `psql` session inside `mf_db` |
| `make flush-cache` | Runs `FLUSHDB` on `mf_redis` |
| `make run-worker` | Runs the nightly pipeline (`jobs.nightly_pipeline`) once |
| `make run-holdings` | Runs the monthly holdings sync (`jobs.monthly_holdings`) once |
| `make lint` | Runs `ruff check .` on both `worker` and `api` |
| `make test` | Runs `pytest` on both `worker` and `api` |
| `make reset-db` | **Destructive:** Wipes DB volume, restarts DB/Redis, and re-runs migrations |

---

## 3. Database Migrations

Migrations live in `db/migrations/` and run via the `migrate` tool container (`--profile tools`).

- **`0001_init_schema.{up,down}.sql`**: Creates core tables (`funds`, `nav_history`, `benchmarks`, `benchmark_history`, `fund_metrics_latest`, `fund_chart_series`, `fund_holdings`, `nav_anomalies`) and indexes.
- **`0002_nav_hypertable_compression.{up,down}.sql`**: Converts `nav_history` into a TimescaleDB hypertable and enables compression policies for long-term storage efficiency.

### Commands
```bash
# Apply all pending migrations
make migrate-up

# Roll back the last migration
make migrate-down
```

---

## 4. Production Deployment (One-Time VPS Setup)

Run these steps once on a fresh VPS with Docker and Docker Compose installed:

### Step 1: Clone & Configure
```bash
git clone <your-repo-url> fundprism
cd fundprism
cp .env.example .env
nano .env   # Set production DB password, REDIS_URL, and RapidAPI key
```

### Step 2: Start Core Services
```bash
docker compose up -d --build db redis api
```

### Step 3: Run the One-Time Bootstrap
```bash
make bootstrap-prod
```
**What `bootstrap-prod` executes in order:**
1. **`0/5` (`make migrate-up`)**: Creates all tables and TimescaleDB hypertables.
2. **`1/5` (`nightly_pipeline`)**: Seeds all ~14,500 AMFI schemes into the `funds` table.
3. **`2/5` (`jobs.seed_benchmarks`)**: Seeds Nifty 50, Nifty Midcap 150, and Nifty Smallcap 250 Direct Growth index funds as proxy benchmarks and maps `benchmark_id` to matching schemes.
4. **`3/5` (`jobs.backfill_history`)**: Pulls 10+ years of NAV history from `MFapi.in` for all active Direct Growth funds. *(100% resumable—skips schemes that already have 30+ rows in `nav_history`. Takes ~15–20 minutes.)*
5. **`4/5` (`nightly_pipeline`)**: Runs the full quant engine over the newly backfilled history, populating `fund_metrics_latest` and `fund_chart_series`, then flushes Redis.
6. **`5/5` (`jobs.monthly_holdings`)**: Pulls monthly SEBI stock holdings, AUM, and expense ratios for all active Direct Growth funds, then flushes Redis.

### Step 4: Reverse Proxy & Firewall
- Configure `proxy/Caddyfile` with your domain name to terminate HTTPS and reverse-proxy traffic to `api:8000`.
- Keep PostgreSQL (`5432`) and Redis (`6379`) blocked from the public internet using your VPS firewall (`ufw` / security groups). Only expose ports `80` and `443`.

---

## 5. Production Cron Jobs

Open crontab on the VPS (`crontab -e`) and add these two schedules (adjust `/path/to/fundprism` to your actual directory):

```cron
# 1. Nightly NAV sync, proxy benchmarks, quant calculations & Redis cache flush (11:30 PM IST)
30 23 * * * cd /path/to/fundprism && docker compose --profile tools run --rm worker >> /var/log/fundprism-nightly.log 2>&1

# 2. Monthly SEBI holdings, AUM & expense ratio sync (12th of every month, 2:00 AM IST)
0 2 12 * * cd /path/to/fundprism && docker compose --profile tools run --rm worker python -m jobs.monthly_holdings >> /var/log/fundprism-holdings.log 2>&1
```

*Note: SEBI mandates AMCs publish monthly portfolios within 10 working days of month-end, so running the holdings job on the 12th captures fresh disclosures reliably.*

---

## 6. Codebase Reference (File-by-File)

### `api/` — FastAPI Application
| File | Responsibility |
| :--- | :--- |
| `api/app/main.py` | FastAPI app entrypoint, CORS middleware, router registration, lifespan pool startup/shutdown |
| `api/app/core/config.py` | Pydantic `BaseSettings` loader for `DATABASE_URL`, `REDIS_URL`, and app settings |
| `api/app/core/db.py` | `psycopg_pool` connection pool and `get_connection()` context manager (`dict_row` factory) |
| `api/app/core/cache.py` | Fail-open Redis client (`get_redis`, `cache_get`, `cache_set` with 12h default TTL) |
| `api/app/routes/health.py` | `GET /health` checking PostgreSQL (`SELECT 1`) and Redis (`PING`) |
| `api/app/routes/funds.py` | Cached routes for fund detail, NAV history, pre-computed charts, and latest holdings |
| `api/app/routes/screener.py` | Cached `/screener` and `/screener/filters` routes, plus uncached `/search` autocomplete |
| `api/app/routes/tools.py` | Cached `/tools/overlap` and live `/tools/backtest` (Newton-Raphson XIRR solver) |
| `api/app/repositories/fund_repo.py` | SQL queries for fund details, NAV periods, `fund_chart_series`, and latest `fund_holdings` |
| `api/app/repositories/screener_repo.py` | Dynamic SQL builder for screener filtering/sorting, distinct filter dropdowns, and search |
| `api/app/repositories/tools_repo.py` | SQL `INNER JOIN` on `stock_isin` for overlap calculation and date-range NAV queries |
| `api/app/schemas/*.py` | Pydantic v2 response models for `fund`, `screener`, and `tools` endpoints |
| `api/tests/test_api.py` | Automated API integration/unit tests |

### `worker/` — Data Ingestion & Quant Engine
| File | Responsibility |
| :--- | :--- |
| **Core** | |
| `worker/core/config.py` | Loads DB, Redis, AMFI, MFapi, and RapidAPI settings from `.env` |
| `worker/core/db.py` | PostgreSQL connection pool for batch worker writes |
| `worker/core/cache.py` | `clear_api_cache()` helper that runs `FLUSHDB` on Redis after job completion |
| `worker/core/logging.py` | Structured IST timestamped logger |
| **Ingest Clients** | |
| `worker/ingest/amfi_client.py` | Downloads and parses AMFI daily `NAVAll.txt` into normalized fund metadata and daily NAVs |
| `worker/ingest/mfapi_client.py` | Fetches full 10+ year historical NAV series for a given `scheme_code` from `MFapi.in` |
| `worker/ingest/benchmark_client.py` | Benchmark ingestion helper utilities |
| `worker/ingest/holdings_client.py` | Fetches monthly SEBI holdings, `aum_cr`, and `expense_ratio` via RapidAPI and normalizes weights to percentages |
| **Validators** | |
| `worker/validators/nav_validator.py` | Circuit breaker that quarantines anomalous NAV jumps/drops into `nav_anomalies` before DB writes |
| **Quant Calculators** | |
| `worker/calculators/returns.py` | Trailing returns (1Y/3Y/5Y/etc.), calendar-year returns, and monthly return heatmaps |
| `worker/calculators/drawdown.py` | Peak-to-trough drawdown time series and max drawdown percentage |
| `worker/calculators/rolling.py` | 3Y and 5Y rolling CAGR return series |
| `worker/calculators/risk.py` | Benchmark-relative metrics: Alpha, Beta, Sharpe Ratio, R², Upside/Downside Capture |
| `worker/calculators/passive.py` | Tracking Error and passive index replication metrics |
| **Repositories** | |
| `worker/repositories/fund_repo.py` | Upserts AMFI scheme master records and fetches active Direct Growth scheme codes |
| `worker/repositories/nav_repo.py` | Bulk upserts for `nav_history`, `benchmark_history`, `nav_anomalies`, and series fetchers |
| `worker/repositories/benchmark_repo.py` | Syncs proxy index fund NAVs into `benchmark_history` and maps categories to `benchmark_id` |
| `worker/repositories/metrics_repo.py` | Upserts pre-computed `fund_metrics_latest` and JSONB `fund_chart_series` |
| `worker/repositories/holdings_repo.py` | Upserts `fund_holdings` and updates `aum_cr` / `ber_pct` on `funds` |
| **Executable Jobs** | |
| `worker/jobs/nightly_pipeline.py` | **Default worker entrypoint:** AMFI daily sync → validate → sync proxy benchmarks → compute all quant metrics/charts → flush Redis |
| `worker/jobs/seed_benchmarks.py` | One-time setup to seed proxy benchmark index funds and map fund categories |
| `worker/jobs/backfill_history.py` | Resumable 10+ year `MFapi.in` historical backfill (supports optional CLI scheme codes) |
| `worker/jobs/monthly_holdings.py` | Monthly RapidAPI holdings/AUM/TER sync + Redis flush (supports optional CLI scheme codes) |
| **Tests** | |
| `worker/tests/test_returns.py` | Verifies trailing returns and drawdown math |
| `worker/tests/test_risk.py` | Verifies Beta, Tracking Error, and short-history edge cases |
| `worker/tests/test_validators.py` | Verifies the NAV circuit breaker quarantines bad rows |

### Root & Proxy
| File | Responsibility |
| :--- | :--- |
| `docker-compose.yml` | Defines `db` (TimescaleDB), `redis`, `api`, and `--profile tools` services (`worker`, `migrate`) |
| `Makefile` | Unified CLI shortcuts for dev, testing, linting, migrations, and `bootstrap-prod` |
| `proxy/Caddyfile` | Caddy reverse proxy configuration for production HTTPS |

---

## 7. Running Targeted Jobs Manually (Debugging)

You can run backfill or holdings jobs on specific scheme codes without waiting for a full run:

```bash
# Backfill history for just 2 schemes
docker compose --profile tools run --rm worker python -m jobs.backfill_history 122639 118989

# Sync holdings for just 2 schemes
docker compose --profile tools run --rm worker python -m jobs.monthly_holdings 122639 118989
```