from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.common import CalendarReturn, DatedValue, MonthlyReturn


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
    date: date
    value: float = Field(description="Index level")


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
    drawdown: list[DatedValue] = Field(
        default_factory=list,
        description="Drawdown from the running peak, % (weekly points plus the lowest day)",
    )
    monthly_returns: list[MonthlyReturn] = []
    calendar_returns: list[CalendarReturn] = []
    rolling_1y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
    rolling_3y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
    rolling_5y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
