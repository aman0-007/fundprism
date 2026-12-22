from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class BenchmarkSummary(BaseModel):
    benchmark_id: int
    name: str
    code: str
    is_tri: bool
    is_proxy: bool
    source: str


class BenchmarkListItem(BenchmarkSummary):
    start_date: date | None = None
    end_date: date | None = None
    points_count: int = 0


class BenchmarkPoint(BaseModel):
    price_date: date
    close_value: float


class BenchmarkSeriesResponse(BenchmarkSummary):
    period: str
    as_of_date: date | None = None
    points: list[BenchmarkPoint] = []

class BenchmarkConstituent(BaseModel):
    isin: str
    security_name: str | None = None
    sector: str | None = None
    market_cap_class: str | None = None
    weight_pct: float
    pe: float | None = None
    pb: float | None = None


class BenchmarkConstituentsResponse(BenchmarkSummary):
    as_of_date: date | None = None
    constituents_source: str | None = Field(
        None,
        description="Import label, or DERIVED_PROXY_HOLDINGS when taken from the proxy index "
                    "fund's disclosed portfolio (equity weights rescaled to 100)",
    )
    constituents: list[BenchmarkConstituent] = []


class BenchmarkChartsResponse(BenchmarkSummary):
    updated_at: datetime | None = None
    monthly_returns: list[dict[str, Any]] = []
    calendar_returns: list[dict[str, Any]] = []
    rolling_1y: list[dict[str, Any]] = []
    rolling_3y: list[dict[str, Any]] = []
    rolling_5y: list[dict[str, Any]] = []
