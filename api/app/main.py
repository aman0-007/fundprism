from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.db import close_pool, init_pool
from app.routes import benchmarks, funds, health, screener, tools


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_pool()
    yield
    close_pool()


app = FastAPI(
    title="FundPrism API",
    description="Read-only Indian Mutual Fund Analytics API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(benchmarks.router)
app.include_router(funds.router)
app.include_router(screener.router)
app.include_router(tools.router)