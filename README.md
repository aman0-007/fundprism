<div align="center">

<img src=".github/assets/logo.svg" alt="FundPrism logo" width="150" />

# FundPrism API

**The data and calculations behind FundPrism**

A free, read-only API for Indian mutual funds: prices, risk, holdings, peers and backtests. No key needed.

[![Python](https://img.shields.io/badge/Python-3.13-3776ab?logo=python&logoColor=white)](https://www.python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![TimescaleDB](https://img.shields.io/badge/TimescaleDB-PostgreSQL_17-1c2538?logo=timescale&logoColor=white)](https://www.timescale.com)
[![Redis](https://img.shields.io/badge/Redis-7-d82c20?logo=redis&logoColor=white)](https://redis.io)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ed?logo=docker&logoColor=white)](docker-compose.yml)
[![OpenAPI](https://img.shields.io/badge/OpenAPI-3.1-6ba539?logo=openapiinitiative&logoColor=white)](docs/openapi.yaml)
[![License: all rights reserved](https://img.shields.io/badge/license-all_rights_reserved-5b667a)](LICENSE)

[**Try the API in your browser**](https://aman0-007.github.io/fundprism/) or see the [website built on it](https://fundprism.sai9.tech) ([code](https://github.com/aman0-007/fundprism-web))

</div>

![The FundPrism API documentation and a real response](.github/assets/social-preview.jpg)

- **Kept up to date:** prices are loaded every night, holdings every month.
- **Ready-made calculations:** returns, risk, ranks and chart series are worked out in advance, so requests only read them.
- **Dated and sourced:** data responses say which day the figures are for.
- **Documented:** 38 endpoints, each with its fields, in Swagger.

The figures describe the past. They are not investment advice.

## Try it

Open the [Swagger page](https://aman0-007.github.io/fundprism/) (or the [copy on the API server](https://api.fundprism.sai9.tech/docs)), pick an endpoint, press **Try it out**, then **Execute**.

![Running a SIP backtest in Swagger](.github/assets/try-it.gif)

Or call it from anywhere:

```bash
curl "https://api.fundprism.sai9.tech/api/v1/search?q=hdfc%20flexi"
curl "https://api.fundprism.sai9.tech/api/v1/funds/118955"
curl "https://api.fundprism.sai9.tech/api/v1/tools/backtest?scheme_code=118955&start_date=2016-12-01"
```

The last one invests ₹10,000 a month. On 24 December 2026 it returned:

```json
{
  "scheme_code": 118955,
  "mode": "SIP",
  "start_date": "2016-12-01",
  "end_date": "2026-12-23",
  "as_of_date": "2026-12-23",
  "source": "AMFI / MFapi.in",
  "total_invested": 1210000,
  "current_value": 3153693.35,
  "absolute_return_pct": 160.64,
  "xirr_pct": 18.13,
  "series": [{ "date": "2016-12-01", "invested": 10000, "value": 10000 }, "..."]
}
```

## What is in it

| Group | Endpoints | What you get |
|---|:-:|---|
| Funds | 5 | Details, price history, chart series, risk analytics, holdings |
| Fund performance | 4 | Against the benchmark, rolling risk, peers, category ranks |
| Fund portfolio | 5 | Composition, monthly history, disclosure dates, attribution, factor exposure |
| Fund facts | 4 | Size, cost and flows over time, managers, scheme profile |
| Categories | 5 | Category list, statistics, returns, quartiles, market falls |
| Benchmarks | 4 | Index list, levels, charts, constituents |
| Screener and search | 3 | Filter and sort funds, search by name |
| Investor tools | 4 | Overlap of two or more funds, SIP and lump-sum backtest, correlation |
| Industry, market, status, health | 4 | Industry size and flows, yield curve, freshness of each dataset, health |

`*_pct` fields are percentages, `*_cr` are ₹ crore and `*_yrs` are years. Dates are `YYYY-MM-DD`.

## How it works

```mermaid
flowchart LR
  S["AMFI, MFapi.in<br/>and monthly holdings"] --> W["Worker<br/>loads and calculates"]
  W --> D[("TimescaleDB")]
  W -. clears .-> R[("Redis cache")]
  D --> A["FastAPI"]
  R <--> A
  A --> N["Nginx, HTTPS"] --> U["Website and<br/>other apps"]
```

- **Prices:** AMFI every night, with MFapi.in for older history. Sudden jumps are held back for checking.
- **Size and cost:** AMFI's quarterly assets and monthly expense ratios.
- **Holdings:** each fund's monthly list, through RapidAPI.
- **Benchmarks:** 13 indexes, each followed through an index fund's own prices.
- **Cache:** responses are kept for up to 12 hours and cleared after each worker run. If Redis is down, the API reads the database.

Built with Python 3.13, FastAPI, Pydantic, psycopg 3, NumPy, Pandas and SciPy.

## Run it

Needs Docker and Make.

```bash
cp .env.example .env     # set a database password (in both places) and the holdings API key
make up                  # database, cache and API
make migrate-up          # create the tables
curl http://localhost:8000/health
```

The database starts empty. `make bootstrap-prod` fills it with the full history, which is a long job: read
[section 4 of the guide](BACKEND_GUIDE.md#4-production-deployment-one-time-vps-setup) first. Swagger is then at `http://localhost:8000/docs`.

| Command | What it does |
|---|---|
| `make run-worker` | Runs the nightly job now |
| `make run-holdings` | Runs the monthly holdings job now |
| `make test` | Runs the tests. The API tests need a filled database |
| `make lint` | Checks the code style |
| `make verify-data` | Reports missing or odd data. Changes nothing |
| `make openapi` | Rewrites the API description in `docs/` after an endpoint changes. Push it to update the Swagger page |
| `make deploy` | Updates a server after `git pull`: backup, build, migrate, restart |

Server setup, scheduled jobs, backups and a description of every file are in [BACKEND_GUIDE.md](BACKEND_GUIDE.md).

## Where things are

```
api/app/routes/          The endpoints
api/app/services/        Shapes the data for each endpoint
api/app/repositories/    Database queries
api/app/schemas/         The fields each endpoint returns
worker/jobs/             Nightly, monthly and one-time jobs
worker/ingest/           Downloads from AMFI, MFapi.in and RapidAPI
worker/calculators/      The formulas
db/migrations/           The tables
docs/                    The API description, and the Swagger page on GitHub Pages
```

## Problems and wrong figures

Please [open an issue](https://github.com/aman0-007/fundprism/issues/new/choose) with the request and the figure.

## Licence

© 2026 aman0-007. All rights reserved. You can read the code here, but not reuse it without permission. See [LICENSE](LICENSE).
