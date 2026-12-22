# FundPrism Backend — Operations & Architecture Guide

This document is the complete technical reference for building, deploying, operating, and maintaining the FundPrism backend.

For the chart-by-chart map of API endpoints and response fields, see [`CHARTS_API.md`](CHARTS_API.md).

---

## 1. Environment Variables (`.env`)

Never commit `.env` to Git. Copy `.env.example` to `.env` and fill it in.

`.env.example` holds the required variables: `POSTGRES_*`, `DATABASE_URL` (with `?sslmode=disable`), `REDIS_URL`, API settings, `TZ`, `MFAPI_BASE_URL`, `AMFI_NAV_URL`, `RISK_FREE_RATE_PCT`, `NAV_ANOMALY_THRESHOLD_PCT` and the RapidAPI `HOLDINGS_API_*` keys.

The worker also reads these **optional** variables (defaults in `worker/core/config.py`; they are not in `.env.example`):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `HOLDINGS_AUM_UNIT` | `none` | Unit of the holdings API's AUM (`crore`, `lakh`, `rupee`). `none` ignores it; AMFI AUM is used instead |
| `BACKFILL_INCLUDE_REGULAR` | `true` | `backfill_history` also loads Regular plans (needed for pre-2013 history such as the 2008 stress test) |
| `GAP_REPAIR_MAX_SCHEMES` | `150` | Schemes re-fetched from MFapi per nightly run when recent NAVs are missing |
| `STALE_SCHEME_DAYS` | `45` | Days absent from AMFI's daily file before a scheme is marked inactive |
| `REFERENCE_DATA_DIR` | `data/reference` | Drop folder for reference-data CSV/JSON imports |
| `REFERENCE_FEEDS` | empty | JSON `{dataset: [urls]}` fetched by the reference sync |
| `AMFI_API_BASE_URL` / `AMFI_API_TIMEOUT_SEC` | `https://www.amfiindia.com` / `180` | AMFI disclosure endpoints (AAUM, TER) |
| `AMFI_SYNC_IN_NIGHTLY` | `true` | Run the incremental AMFI AUM/TER sync inside the nightly pipeline |
| `AMFI_AAUM_RECENT_YEARS` | `2` | Financial years of AAUM quarters re-checked nightly |
| `AMFI_TER_RECENT_MONTHS` / `AMFI_TER_REFRESH_DAYS` | `2` / `7` | Closed TER months re-checked nightly; refresh interval for the running month |
| `AMFI_TER_HISTORY_MONTHS` | `36` | TER history loaded by `amfi_disclosures --full` |
| `MIN_PEER_GROUP_SIZE` | `5` | Smallest category/plan group that gets peer ranks |
| `FACTOR_WINDOW_MONTHS` | `36` | Trailing window for factor regressions |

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
| `make build` | Builds all Docker images |
| `make up` | Starts `db`, `redis`, and `api` in detached mode |
| `make down` | Stops and removes running containers (preserves DB volume) |
| `make logs` | Tails live logs for `api`, `db`, and `redis` |
| `make migrate-up` / `make migrate-down` | Applies all pending migrations / rolls back the last one |
| `make db-shell` | Opens an interactive `psql` session inside `mf_db` |
| `make flush-cache` | Runs `FLUSHDB` on `mf_redis` |
| `make run-worker` | Runs the nightly pipeline (`jobs.nightly_pipeline`) once |
| `make run-holdings` | Runs the monthly holdings sync (`jobs.monthly_holdings`) once |
| `make bootstrap-prod` | One-time production data load (see §4) |
| `make deploy` | After `git pull`: backs up the database, rebuilds the `api` and `worker` images, applies migrations, restarts the API and flushes the cache (see §4, Applying Code Changes) |
| `make backup-db` | Compressed `pg_dump` into `backups/` (restore steps in §4) |
| `make openapi` | Regenerates the Swagger/OpenAPI docs in `docs/` from the running `api` container |
| `make lint` | Runs `ruff check .` on both `worker` and `api` |
| `make test` | Runs `pytest` on both `worker` and `api` |
| `make reset-db` | **Destructive:** Wipes DB volume, restarts DB/Redis, and re-runs migrations. It stops the API too (`docker compose down -v`): run `make up` afterwards. Refuses to run when `APP_ENV=production` |

Jobs without a Make target run as `docker compose --profile tools run --rm worker python -m jobs.<name> [args]` (see §7).

---

## 3. Database Migrations

Migrations live in `db/migrations/` and run via the `migrate` tool container (`--profile tools`). Each has an `up` and a `down` script; every table is created once, in its final form.

| Migration | Contents |
| :--- | :--- |
| `0001_core_schema` | TimescaleDB extension; `benchmarks`, `funds`; `nav_history` and `benchmark_history` as hypertables (1-year chunks, compressed after 30 days); `fund_metrics_latest`, `fund_metrics_history` (month-end snapshots); `fund_chart_series`, `benchmark_chart_series`; `fund_holdings`; `nav_anomalies`; `job_runs` |
| `0002_reference_data` | `security_master`, `security_valuations`, `benchmark_constituents`, `fund_facts_monthly`, `fund_aum_quarterly`, `amfi_disclosure_loads`, `fund_managers`, `fund_profile`, `risk_free_rates`, `factor_returns`, `yield_curve`, `reference_imports` |
| `0003_analytics` | `fund_portfolio_stats`, `fund_peer_ranks`, `category_return_stats`, `fund_period_ranks`, `industry_aum_quarterly`, `fund_factor_exposures`, `fund_attribution` |

Check the applied version with `SELECT version, dirty FROM schema_migrations;` (expected: `3`, `f`).

---

## 4. Production Deployment (One-Time VPS Setup)

Run these steps once on a fresh VPS with Docker (Compose v2) installed.

### Step 1: Clone & Configure
```bash
git clone <your-repo-url> fundprism
cd fundprism
cp .env.example .env
chmod 600 .env
nano .env
```
Set in `.env`:

| Variable | Production value |
| :--- | :--- |
| `POSTGRES_PASSWORD` | A strong password. Use the **same** password inside `DATABASE_URL` |
| `APP_ENV` | `production` (also makes `make reset-db` refuse to run) |
| `UVICORN_ARGS` | Leave unset: the API then runs 2 workers without `--reload`. (Development: `UVICORN_ARGS=--reload`) |
| `HOLDINGS_API_KEY` | Your RapidAPI key |

Keep the hosts as they are (`db`, `redis`): containers talk over the Compose network.

### Step 2: Start Core Services
```bash
docker compose up -d --build db redis api
docker compose --profile tools build worker
curl -s http://127.0.0.1:8000/health      # {"status":"ok","database":"connected","redis":"connected"}
```

### Step 3: Run the One-Time Bootstrap
Run it inside `tmux` or `screen`: it takes hours and must not stop when your SSH session ends.
```bash
make bootstrap-prod
```
**What `bootstrap-prod` executes in order:**
1. **`0/7` (`make migrate-up`)**: Creates all tables and TimescaleDB hypertables.
2. **`1/7` (`nightly_pipeline`)**: Seeds all ~14,500 AMFI schemes into `funds` (normalized SEBI category) with today's NAV, loads the reference drop folder, syncs recent AMFI data (6 AAUM quarters, 3 TER months) and derives category-based profiles. *No metrics yet (`Processed: 0`) and no index proxies: both need NAV history.*
3. **`2/7` (`jobs.seed_benchmarks`)**: Loads full history for the 3 pinned proxy benchmarks (Nifty 50 ← 120716, Midcap 150 ← 147622, Smallcap 250 ← 147623) and maps schemes to them.
4. **`3/7` (`jobs.backfill_history`)**: Pulls full NAV history from `MFapi.in` for active Growth schemes (Direct and, by default, Regular). *Resumable: progress is tracked in `funds.history_backfilled_at`; if it stops, run `make bootstrap-prod` again.*
5. **`4/7` (`nightly_pipeline`)**: Creates the other 10 index proxy benchmarks (Nifty 100/500, Next 50, LargeMidcap 250, Multicap 50:25:25, factor indices, Sensex) from the longest-running backfilled index fund for each, remaps schemes, derives the risk-free rate from the oldest Direct liquid fund, then runs the quant engine (`fund_metrics_latest`, `fund_metrics_history`, `fund_chart_series`, `benchmark_chart_series`) and the category returns table (`fund_period_ranks`).
6. **`5/7` (`jobs.monthly_holdings`)**: Pulls monthly portfolio holdings (and TER) for active Direct Growth funds via RapidAPI (one call per fund, ~2,000+), then derives benchmark constituents and market-cap classes from the index proxy funds' holdings.
7. **`6/7` (`jobs.amfi_disclosures --full --rebuild-industry`)**: Full AMFI history (quarterly AUM since 2010, 36 months of TER), then rebuilds `industry_aum_quarterly` with the NAVs loaded in step 3 (≈ 30 min).
8. **`7/7` (`jobs.monthly_analytics --full`)**: Peer ranks, category stats, portfolio stats, factor exposures and attribution over the full history.

Then check `GET /api/v1/data-status`: every dataset that has a source should show an `as_of_date`.

### Limited (Dev / Test) Bootstrap

A full backfill takes hours and the holdings step makes one RapidAPI call per Direct Growth fund (~2,000+). To load a working subset instead, run the `bootstrap-prod` steps one by one with scheme lists. The subset **must** include these dependencies, or derived data is missing:

| Include | Why |
| :--- | :--- |
| All active Direct Growth **index funds** in the backfill | The 10 extra proxy benchmarks are chosen from index funds that have NAV history (otherwise missing or picked from short histories) |
| A long-running Direct **liquid fund** (e.g. 103734) in the backfill | Source of the derived risk-free rate (else Sharpe/alpha use the flat `RISK_FREE_RATE_PCT`) |
| Proxy funds **147666** (Nifty 100), **147622** (Midcap 150), **147623** (Smallcap 250) in the holdings sync | Market-cap classes (large/mid/small split, style size) and benchmark constituents are derived from their holdings |

Verified sequence (5 AMCs, Direct Growth only, 20 holdings funds + 3 proxy funds; ≈ 55 min end to end):
```bash
W="docker compose --profile tools run --rm worker"
make reset-db && make up                       # 0/7 clean DB + migrations, API back up
$W                                             # 1/7 fund master (~4 min)
$W python -m jobs.seed_benchmarks              # 2/7 pinned proxies (<1 min)

# 3/7 backfill: chosen AMCs + all index funds + liquid fund (736 schemes, ~6 min)
# (export POSTGRES_USER / POSTGRES_DB from .env first)
CODES=$(docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "
  SELECT scheme_code FROM funds
  WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH'
    AND (amc_name IN ('ICICI Prudential Mutual Fund', 'HDFC Mutual Fund', 'SBI Mutual Fund',
                      'Nippon India Mutual Fund', 'Kotak Mahindra Mutual Fund')
         OR sebi_category LIKE 'Index Fund%' OR scheme_code = 103734);")
$W python -m jobs.backfill_history $CODES

$W                                             # 4/7 quant engine + 10 index proxies (~5 min)
$W python -m jobs.monthly_holdings <20 scheme codes> 147666 147622 147623   # 5/7
$W python -m jobs.amfi_disclosures --full --rebuild-industry   # 6/7 (~32 min)
$W python -m jobs.monthly_analytics --full     # 7/7 (<1 min)
```
Limits of a subset: peer groups contain only the loaded AMCs, and portfolio/overlap endpoints answer only for funds with synced holdings (and their sibling plans).

### Step 4: Reverse Proxy & Firewall

- `docker-compose.yml` publishes the API (`8000`), PostgreSQL (`5432`) and Redis (`6379`) on **127.0.0.1 only**. Docker writes its own iptables rules, so `ufw` does **not** protect a port Docker publishes on all interfaces: keep the `127.0.0.1:` prefixes. Redis has no password and must never be reachable from outside.
- Allow only SSH, HTTP and HTTPS through the firewall: `ufw allow OpenSSH && ufw allow 80,443/tcp && ufw enable`.
- Host Nginx terminates HTTPS (e.g. with `certbot --nginx`) and forwards to the API:

```nginx
server {
    server_name api.example.com;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 60s;
    }
}
```

### Applying Code Changes (Every Future Update)

**1. On your machine:** change the code, then check it and push.
```bash
make lint && make test
make openapi              # only if API routes or response fields changed (updates docs/)
git add -A && git commit -m "..." && git push origin main
```

**2. On the server:**
```bash
cd /path/to/fundprism
git pull
make deploy
```
`make deploy` runs, in order: a database backup (`make backup-db`), a rebuild of the `api` and `worker` images, pending migrations (`make migrate-up`), an API restart (a few seconds of downtime) and a cache flush. The database volume is kept. Worker jobs use the new code from their next run.

**3. If the change affects stored data, recompute it.** Code changes do not rewrite data already in the database:

| What changed | Run after `make deploy` |
| :--- | :--- |
| API code only (routes, services, schemas) | Nothing |
| Nightly calculations (returns, risk, drawdown, rolling series, benchmark series, category returns table) | `make run-worker` (or wait for the nightly cron) |
| Peer ranks, category stats, portfolio stats, factors or attribution | `docker compose --profile tools run --rm worker python -m jobs.monthly_analytics --full` |
| Industry AUM / flow calculation | `docker compose --profile tools run --rm worker python -m jobs.amfi_disclosures --rebuild-industry` |
| New columns or tables (new migration) | Whichever of the jobs above fills them |
| `.env` values | `docker compose up -d api` (recreates the API with the new values; worker jobs read `.env` on their next run) |
| `requirements.txt` | Nothing extra: `make deploy` rebuilds both images |

**Database changes after go-live.** Never edit a migration that has already run in production: `migrate` will not run it again. Add a new pair instead, e.g. `db/migrations/0004_<short_name>.up.sql` and `.down.sql`, and test it locally with `make migrate-up`, `make migrate-down` and `make migrate-up` before pushing. `make deploy` applies it on the server.

**Rolling back.** Check out the previous commit and deploy it. If the bad release added a migration, undo it first, while the new code (which has the `.down.sql`) is still checked out:
```bash
make migrate-down                 # only if the release added a migration; undoes one
git checkout <previous-commit>
make deploy
git checkout main                 # back on main once the fix is pushed; then git pull && make deploy
```
If data was damaged, restore the backup `make deploy` took just before the update (see below).

### Backups & Restore

`make backup-db` writes a compressed dump to `backups/fundprism_<timestamp>.dump` (git-ignored). Copy backups off the server. To restore into an empty database on the same TimescaleDB version:

```bash
set -a; source .env; set +a
docker compose exec -T db psql -U "$POSTGRES_USER" -d postgres -c "CREATE DATABASE restore_target"
docker compose exec -T db psql -U "$POSTGRES_USER" -d restore_target \
    -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d restore_target --no-owner \
    < backups/fundprism_<timestamp>.dump
docker compose exec -T db psql -U "$POSTGRES_USER" -d restore_target -c "SELECT timescaledb_post_restore()"
```
Then point `POSTGRES_DB` / `DATABASE_URL` at `restore_target` (or rename the databases) and run `docker compose up -d api`. `pg_dump` prints hints about circular foreign keys in TimescaleDB's catalog; they are expected.

---

## 5. Production Cron Jobs

The schedules below are in **IST**. Cron uses the server's timezone, so set it first (VPS images usually run UTC):
```bash
sudo timedatectl set-timezone Asia/Kolkata && sudo systemctl restart cron
```

Then add to the crontab of a user that can run Docker (`crontab -e`; adjust `/path/to/fundprism`; the log directory must be writable by that user). `flock` makes the jobs wait for each other instead of overlapping, and `-T` is needed because cron has no terminal:

```cron
FP=/path/to/fundprism
LOCK=/tmp/fundprism-jobs.lock

# 1. Nightly: AMFI NAV sync, reference imports, incremental AMFI AUM/TER (+ industry table), benchmarks, quant metrics, category returns table, cache invalidation (11:30 PM IST)
30 23 * * * cd $FP && flock $LOCK docker compose --profile tools run --rm -T worker >> $FP/logs/nightly.log 2>&1

# 2. Monthly portfolio holdings & TER sync (12th of every month, 2:00 AM IST)
0 2 12 * * cd $FP && flock $LOCK docker compose --profile tools run --rm -T worker python -m jobs.monthly_holdings >> $FP/logs/holdings.log 2>&1

# 3. Monthly analytics: peer ranks, portfolio stats, factors, attribution (12th, 4:00 AM IST, after holdings)
0 4 12 * * cd $FP && flock $LOCK docker compose --profile tools run --rm -T worker python -m jobs.monthly_analytics >> $FP/logs/analytics.log 2>&1

# 4. Daily database backup (3:30 AM IST); keeps 14 days
30 3 * * * cd $FP && make backup-db >> $FP/logs/backup.log 2>&1 && find $FP/backups -name '*.dump' -mtime +14 -delete
```
Create the log directory once with `mkdir -p /path/to/fundprism/logs` (git-ignored).

*Notes:*
- SEBI requires AMCs to publish monthly portfolios within 10 working days of month-end, so the 12th captures fresh disclosures.
- AMFI quarterly AUM and monthly TER are refreshed incrementally inside the nightly job (`AMFI_SYNC_IN_NIGHTLY`); the step is fail-open, so an AMFI outage does not block NAVs.
- Every job records a row in `job_runs`; check `GET /api/v1/data-status` for the last success of each job and the freshness of each dataset.

---

## 6. Codebase Reference (File-by-File)

### `api/` — FastAPI Application (v2.0.0, read-only, all `GET`)
| File | Responsibility |
| :--- | :--- |
| `api/app/main.py` | App entrypoint, OpenAPI description/tags, CORS, router registration, lifespan pool startup/shutdown |
| `api/app/core/config.py` | Pydantic `BaseSettings` loader for `DATABASE_URL`, `REDIS_URL`, and app settings |
| `api/app/core/db.py` | `psycopg_pool` connection pool and `get_connection()` context manager (`dict_row` factory) |
| `api/app/core/cache.py` | Fail-open Redis client; `cache_key()` (`fundprism:v2:` prefix, so replies cached by v1 are never served), `cache_get/set`, read-through `cached()` with 12h TTL |
| **Routes** | |
| `api/app/routes/common.py` | Shared query-param types (`Period`, `StartDate`, `PlanType`…), 404 helpers, `cached_model` / `cached_list` |
| `api/app/routes/health.py` | `GET /health` checking PostgreSQL and Redis |
| `api/app/routes/funds.py` | `/funds/{c}` detail, `/nav`, `/charts`, `/analytics` (VaR, rolling vol, drawdown episodes and stress tests from full history, distribution), `/holdings` |
| `api/app/routes/fund_performance.py` | `/benchmark-comparison`, `/rolling-risk`, `/peers`, `/peer-ranks` |
| `api/app/routes/fund_portfolio.py` | `/portfolio`, `/portfolio/history`, `/holdings/dates`, `/attribution`, `/factor-exposure` |
| `api/app/routes/fund_facts.py` | `/facts/history`, `/aum-history`, `/managers`, `/profile` |
| `api/app/routes/categories.py` | `/categories`, `/categories/{cat}/stats`, `/quartile-heatmap`, `/returns`, `/stress` |
| `api/app/routes/industry.py` | `/industry/aum-history` (by category or AMC) |
| `api/app/routes/market.py` | `/market/yield-curve` |
| `api/app/routes/benchmarks.py` | `/benchmarks`, `/benchmarks/{b}/series`, `/charts`, `/constituents` |
| `api/app/routes/screener.py` | Cached `/screener` and `/screener/filters`; uncached `/search` |
| `api/app/routes/tools.py` | `/tools/overlap`, `/overlap-matrix`, `/backtest` (SIP/lump sum, Newton-Raphson XIRR), `/correlation` |
| `api/app/routes/meta.py` | Uncached `/data-status` (dataset freshness + latest job runs) |
| **Services** | |
| `api/app/services/analytics.py` | VaR/CVaR, rolling volatility, drawdown episodes, stress scenarios, return distribution, correlation matrix |
| `api/app/services/performance.py` | Fund vs benchmark vs category comparisons, peer views, rank history |
| `api/app/services/portfolio.py` | Portfolio views from holdings stats, factsheet facts and benchmark constituents (sibling-plan fallback); holdings with benchmark weights; active share; Carino-linked attribution and contributors |
| `api/app/services/categories.py` | Category returns table, category stress tests, industry AUM groups |
| `api/app/services/bonds.py` | Modified duration from coupon/maturity/yield; rating and maturity buckets |
| `api/app/services/fund_facts.py` | Facts/AUM/flow history, managers, profile (costs, tax, investor fit, AMC scorecard) |
| `api/app/services/tax_rules.py` | Capital-gains rules (Finance (No. 2) Act 2024) |
| `api/app/services/series.py` | Time-series alignment helpers |
| **Repositories** | |
| `api/app/repositories/common.py` | Period patterns, window start / effective period helpers |
| `api/app/repositories/fund_repo.py` | Fund detail, NAV periods, `fund_chart_series`, holdings |
| `api/app/repositories/performance_repo.py` | Fund context (category, plan, benchmark), peers, peer ranks |
| `api/app/repositories/portfolio_repo.py` | Portfolio stats, holdings snapshots, attribution, factor exposures |
| `api/app/repositories/facts_repo.py` | Monthly facts, quarterly AAUM, managers, profile, AMC aggregates |
| `api/app/repositories/category_repo.py` | Category list, category return stats, calendar-year rank matrix |
| `api/app/repositories/benchmark_repo.py` | Benchmark list/meta, levels, chart series, constituents |
| `api/app/repositories/screener_repo.py` | Dynamic screener SQL builder, filter options, search |
| `api/app/repositories/tools_repo.py` | Overlap joins, NAV ranges, batch NAV/benchmark series |
| `api/app/repositories/meta_repo.py` | Dataset freshness/row counts and job runs |
| `api/scripts/export_openapi.py` | Prints the OpenAPI spec as JSON, YAML or a standalone Swagger page (`make openapi`) |
| `api/app/repositories/industry_repo.py` | `industry_aum_quarterly` reads |
| `api/app/repositories/market_repo.py` | `yield_curve` reads |
| `api/app/schemas/*.py` | Pydantic v2 response models (`fund`, `performance`, `portfolio`, `facts`, `category`, `industry`, `market`, `benchmark`, `screener`, `tools`, `meta`, `common`) |
| `api/tests/` | `test_api.py`, `test_api_extended.py` (routes), `test_services.py` (analytics math), `test_v2_fixes.py` (v2 fixes, names and new fields) |

### `worker/` — Data Ingestion & Quant Engine
| File | Responsibility |
| :--- | :--- |
| **Core** | |
| `worker/core/config.py` | Loads all worker settings from `.env` (see §1) |
| `worker/core/db.py` | PostgreSQL connection pool for batch writes |
| `worker/core/cache.py` | `clear_api_cache()`: deletes the API's `fundprism:*` keys (prefix scan) after a job |
| `worker/core/job_tracking.py` | `track_job()` context manager writing `job_runs` rows (status, details) |
| `worker/core/logging.py` | Structured IST-timestamped logger |
| **Domain (pure rules)** | |
| `worker/domain/taxonomy.py` | Normalizes AMFI section headers into canonical SEBI categories and groups |
| `worker/domain/benchmarks.py` | Benchmark catalog and scheme → benchmark mapping rules |
| `worker/domain/factors.py` | Factor definitions built from index series |
| `worker/domain/isin.py` | Indian ISIN helpers |
| `worker/domain/scheme_names.py` | Matches AMFI disclosure scheme names to plan-level scheme codes |
| **Ingest Clients** | |
| `worker/ingest/amfi_client.py` | Downloads and parses AMFI daily `NAVAll.txt` |
| `worker/ingest/mfapi_client.py` | Fetches full historical NAV series from `MFapi.in` |
| `worker/ingest/benchmark_client.py` | Benchmark ingestion helpers |
| `worker/ingest/holdings_client.py` | Monthly holdings (and TER/AUM) from the RapidAPI holdings API, weights normalized to % |
| `worker/ingest/amfi_disclosures.py` | AMFI quarterly average AUM and monthly TER disclosures |
| `worker/ingest/reference_data.py` | Validated loader for reference datasets (CSV/JSON) |
| **Validators** | |
| `worker/validators/nav_validator.py` | Circuit breaker that quarantines anomalous NAV moves into `nav_anomalies` |
| **Calculators** | |
| `worker/calculators/returns.py` | Trailing (plain up to 1Y, CAGR beyond), calendar-year and monthly returns |
| `worker/calculators/drawdown.py` | Drawdown series (weekly plus the lowest day), max drawdown, max drawdown over the last N years |
| `worker/calculators/rolling.py` | 1Y/3Y/5Y rolling CAGR series |
| `worker/calculators/risk.py` | Alpha, beta, Sharpe, Sortino, Treynor, R², information ratio, capture ratios (3Y and full history) |
| `worker/calculators/rolling_risk.py` | Rolling 3Y Sharpe/alpha/beta/volatility and 1Y tracking error (weekly) |
| `worker/calculators/passive.py` | Tracking error and tracking difference for index funds |
| `worker/calculators/risk_free.py` | Risk-free curve (time-varying rate with fallback) |
| `worker/calculators/peers.py` | Peer ranks within SEBI category × plan type at every month end, category stats |
| `worker/calculators/period_ranks.py` | Category returns table: 1M–10Y returns, ranks, quartiles, previous month-end rank |
| `worker/calculators/aum_flows.py` | Industry AUM by category/AMC with estimated flows |
| `worker/calculators/portfolio.py` | Portfolio statistics from one holdings snapshot (incl. per-stock style weights, price-aware turnover) |
| `worker/calculators/factors.py` | Factor regressions (OLS) |
| `worker/calculators/attribution.py` | Brinson-Fachler sector attribution and per-holding contributions |
| `worker/calculators/derived_reference.py` | Derived risk-free rate, factor spreads, cap classes |
| `worker/calculators/sampling.py` | Series sampling helpers; `complete_months` drops the running month |
| **Services** | |
| `worker/services/benchmark_mapping.py` | Applies scheme → benchmark mapping |
| `worker/services/amfi_disclosures.py` | Loads AMFI AAUM/TER into the warehouse (full or incremental) |
| `worker/services/derived_reference.py` | Index proxies, liquid-fund risk-free rate, factor returns, constituents and cap classes derived from stored data (`DERIVED_*`; imports take precedence) |
| `worker/services/portfolio_analytics.py` | Refreshes `fund_portfolio_stats` (fund and benchmark style weights, turnover net of price moves) |
| `worker/services/category_tables.py` | Refreshes `fund_period_ranks` (nightly) and `industry_aum_quarterly` (after AMFI loads) |
| `worker/services/reference_import.py` | Single-file, drop-folder and feed imports |
| **Repositories** | |
| `worker/repositories/fund_repo.py` | Scheme master upserts, active scheme lists |
| `worker/repositories/nav_repo.py` | `nav_history`, `benchmark_history`, `nav_anomalies` writes and series reads |
| `worker/repositories/benchmark_repo.py` | Proxy NAV sync, benchmark chart series |
| `worker/repositories/metrics_repo.py` | `fund_metrics_latest` (+ monthly `fund_metrics_history` snapshot), `fund_chart_series`, risk-free series |
| `worker/repositories/holdings_repo.py` | `fund_holdings` upserts |
| `worker/repositories/analytics_repo.py` | Peer ranks, portfolio inputs, factors, attribution storage; removes rows dated in the unfinished month |
| `worker/repositories/period_ranks_repo.py` | `fund_period_ranks` inputs and replace |
| `worker/repositories/industry_repo.py` | `industry_aum_quarterly` inputs and replace |
| `worker/repositories/disclosure_repo.py` | `fund_aum_quarterly`, TER facts, `amfi_disclosure_loads` |
| `worker/repositories/derived_repo.py` | Derived reference data storage |
| `worker/repositories/reference_repo.py` | Reference dataset persistence |
| **Executable Jobs** | |
| `worker/jobs/nightly_pipeline.py` | **Default entrypoint:** AMFI master sync → reference imports + AMFI AUM/TER (incremental) + index proxies → benchmark mapping → NAV validation & upsert → gap repair → benchmark refresh & charts → risk-free rate → benchmark rolling risk → per-fund metrics/charts/rolling risk → category returns table → cache invalidation |
| `worker/jobs/seed_benchmarks.py` | Loads proxy benchmark history and maps schemes (`--map-only` to remap) |
| `worker/jobs/backfill_history.py` | Resumable MFapi history backfill (`--direct-only`, optional scheme codes) |
| `worker/jobs/monthly_holdings.py` | Monthly holdings/TER sync for active Direct Growth schemes (optional scheme codes) |
| `worker/jobs/monthly_analytics.py` | Peer ranks, portfolio stats, factor exposures, attribution (`--full`, `--steps`) |
| `worker/jobs/amfi_disclosures.py` | AMFI quarterly AUM and monthly TER (`--full`, `--reload`, `--ter-months N`, `--rebuild-industry`) |
| `worker/jobs/import_reference_data.py` | Reference imports (`--list`, `<dataset> <path-or-url>`, `--sync`, `--force`) |
| `worker/data/reference/README.md` | Dataset formats for the reference drop folder |
| `worker/tests/` | Returns, risk, validators, domain, ingest, analytics calculators, derived reference, AMFI disclosures, category tables, v2 fixes and new fields |

### Root & Proxy

| File | Responsibility |
| :--- | :--- |
| `docker-compose.yml` | Defines `db` (TimescaleDB 2.32 / PG17), `redis` (256 MB LRU), `api` (health-checked; uvicorn options from `UVICORN_ARGS`, default 2 workers), and `--profile tools` services (`worker`, `migrate`); ports bound to 127.0.0.1 |
| `Makefile` | CLI shortcuts for dev, testing, linting, migrations, `bootstrap-prod`, `deploy` and `backup-db` |
| `CHARTS_API.md` | Chart → endpoint → response-field reference and live data coverage |
| `docs/openapi.json`, `docs/openapi.yaml`, `docs/swagger.html` | Exported OpenAPI 3.1 spec and a standalone Swagger UI page (regenerate with `make openapi`) |
| Host-level Nginx | Production HTTPS termination and reverse proxy to the API |

---

## 7. Running Targeted Jobs Manually (Debugging)

```bash
W="docker compose --profile tools run --rm worker python -m"

# Backfill history for just 2 schemes
$W jobs.backfill_history 122639 118989

# Sync holdings for just 2 schemes
$W jobs.monthly_holdings 122639 118989

# Recompute only peer ranks and portfolio stats
$W jobs.monthly_analytics --steps peers,portfolio

# TER for the last 12 months only
$W jobs.amfi_disclosures --ter-months 12

# Rebuild industry_aum_quarterly without loading a new quarter (run after backfill_history,
# whose NAVs the flow estimates use)
$W jobs.amfi_disclosures --rebuild-industry

# Re-evaluate scheme -> benchmark mapping
$W jobs.seed_benchmarks --map-only

# Reference data: list datasets, import one file, or sync the drop folder
$W jobs.import_reference_data --list
$W jobs.import_reference_data security_master data/reference/security_master.csv --source NSE
$W jobs.import_reference_data --sync
```

Holdings already stored can be re-derived without new API calls: `python -m jobs.monthly_analytics --steps portfolio` refreshes constituents, cap classes and portfolio stats from `fund_holdings`.

Reference datasets: `benchmark_tri`, `benchmark_constituents`, `security_master`, `security_valuations`, `fund_facts`, `fund_managers`, `fund_profile`, `risk_free_rates`, `factor_returns`, `yield_curve`. Formats: `worker/data/reference/README.md`. Current gaps that block some charts (sectors, valuations, managers, profile fields) are listed in `CHARTS_API.md` §5.

---

## 8. Known Data-Source Limits & Troubleshooting

| Symptom | Cause | What to do |
| :--- | :--- | :--- |
| `holdings weights sum to 53.36% (incomplete disclosure)` warnings; `is_complete=false` | The holdings API returns a partial list for some schemes (e.g. HDFC: 66 rows summing to 61.73 %, `holdings_count` agrees) | Source limitation, not a parsing bug. Treat those portfolios as partial; `weight_sum_pct` tells you how much is covered |
| TER: `NNN scheme names unmatched` is high for older months (≈ 500 in early 2024 vs ≈ 30 now) | TER rows are matched by **current** scheme names; older files use earlier names ("Smallcap" vs "Small Cap", "Tax Saver" → "ELSS Tax Saver") and closed schemes | Recent TER is complete; older TER history has gaps for renamed schemes |
| `Skipping unrecognised AAUM period label 'March 2010'` warnings | AMFI published monthly figures before Apr 2010; the job loads quarters from Apr–Jun 2010 | Expected; ignore |
| `AAUM …: N schemes (M not in fund master)` | Closed schemes are no longer in AMFI's daily NAV file | Expected |
| Market-cap split all `null`, `security_master` / `benchmark_constituents` = 0 | Holdings of the index proxy funds (147666, 147622, 147623) were not synced | Sync those three, or run the full holdings job |
| Sector charts show one `UNCLASSIFIED` row; attribution has 0 periods | No sector source (holdings API and derived data have none) and no `security_valuations` | Import `security_master` (with `sector`) and `security_valuations` |
| `/managers` empty; riskometer / exit load / minimums null | `fund_managers` / `fund_profile` not imported | Import those datasets (`worker/data/reference/README.md`) |
| `turnover_est_monthly_pct` null | Turnover needs both disclosures complete (`is_complete`) and prices for ≥ 80 % of the previous snapshot's weight | Import `security_valuations` (`close_price`); partial disclosures have no turnover |
| `/market/yield-curve` returns `points: []` | No `yield_curve` import | Import the `yield_curve` dataset |
| Benchmark ids differ between installs | Ids are assigned in insert order (fresh install: NIFTY50 = 1) | Resolve benchmarks by `code` from `GET /api/v1/benchmarks` |
| API tests fail after a reset | `api/tests` are integration tests against the live DB and need scheme 118989 and 119775 with history, metrics and holdings | Run a bootstrap that includes them (both full and the limited recipe do) |

### Fixes from the 2026-12-22 clean-bootstrap verification

| Problem found | Fix |
| :--- | :--- |
| The same quarantined NAVs (AMFI zero/negative placeholders) were re-inserted into `nav_anomalies` on every nightly run (+247 rows/night) | `worker/repositories/nav_repo.py::insert_anomalies` skips an anomaly already recorded for the same scheme, date and NAV; `anomalies_quarantined` now counts new rows only |
| The holdings API tags commercial paper / certificates of deposit as `EQUITY`, so liquid funds showed ~2 % "small-cap equity" | `worker/ingest/holdings_client.py::_infer_asset_class`: a conclusive ISIN structure (security type 01 / 07 / 08 / 14 / 16, sovereign, `INF`) wins over the provider's label |
| REIT / InvIT units counted as equity | Names matching REIT / InvIT are classified `OTHER` |
| Debt funds with 1–2 % equity got a `SMALL` style box | `worker/calculators/portfolio.py`: style size/value only when ≥ 10 % of NAV is classified equity |
| API tests hard-coded a scheme outside the test data and assumed NIFTY50 = benchmark id 2 | Tests use 118989 / 119775 and resolve benchmark ids by code |
