from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.db import close_pool, init_pool
from app.routes import (
    benchmarks,
    categories,
    fund_facts,
    fund_performance,
    fund_portfolio,
    funds,
    health,
    industry,
    market,
    meta,
    screener,
    tools,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_pool()
    yield
    close_pool()


DESCRIPTION = """
Read-only Indian mutual fund analytics API.

**Units.** `*_pct` fields are percentages (12.5 = 12.5 %), `*_cr` fields are INR crore,
`*_yrs` fields are years. Dates are ISO-8601.

**Freshness.** Every data response carries `as_of_date` (date of the latest data point).
`GET /api/v1/data-status` lists the freshness of every dataset and worker job.

**Caching.** Responses are cached in Redis for up to 12 hours and invalidated after each
worker run, so cached data is never older than the database.

**Sources.** NAVs: AMFI (daily) and MFapi.in (history). Scheme AUM: AMFI quarterly
average AUM. Expense ratios: AMFI monthly TER disclosure. Holdings: monthly portfolio
disclosures. Benchmarks, factsheet facts, managers, security and factor data: worker
reference imports or values derived in the worker (see `GET /api/v1/data-status`).
"""

OPENAPI_TAGS = [
    {"name": "Health", "description": "Liveness and dependency checks."},
    {"name": "Funds", "description": "Fund detail, NAV, charts, risk analytics and holdings."},
    {"name": "Fund Performance",
     "description": "Benchmark comparison, rolling risk, peers and category ranks."},
    {"name": "Fund Portfolio",
     "description": "Composition, style, debt profile, attribution and factor exposure."},
    {"name": "Fund Facts",
     "description": "AUM and flow history, expense ratios, managers, tax, profile and AMC."},
    {"name": "Categories",
     "description": "Normalized SEBI categories: statistics, returns table, stress tests."},
    {"name": "Industry", "description": "Industry-wide AUM and flows by category or AMC."},
    {"name": "Benchmarks", "description": "Benchmark series, charts and constituents."},
    {"name": "Market", "description": "Market-wide reference data (government yield curve)."},
    {"name": "Screener & Search", "description": "Fund discovery."},
    {"name": "Investor Tools", "description": "Overlap, backtests and correlation."},
    {"name": "Data Status", "description": "Dataset freshness and worker job runs."},
]

app = FastAPI(
    title="FundPrism API",
    description=DESCRIPTION,
    version="2.0.0",
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,  # public read-only API: no cookies or auth headers
    allow_methods=["GET"],
    allow_headers=["*"],
)

for module in (
    health, benchmarks, funds, fund_performance, fund_portfolio, fund_facts,
    categories, industry, market, screener, tools, meta,
):
    app.include_router(module.router)
