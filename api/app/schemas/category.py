from datetime import date

from pydantic import BaseModel, Field


class CategoryItem(BaseModel):
    sebi_category: str
    category_group: str | None = None
    scheme_count: int
    direct_growth_count: int
    with_metrics_count: int


class QuartileCell(BaseModel):
    year: int
    return_pct: float
    rank: int
    peer_count: int
    quartile: int
    percentile: float


class QuartileHeatmapRow(BaseModel):
    scheme_code: int
    scheme_name: str
    amc_name: str
    cells: list[QuartileCell]


class QuartileHeatmapResponse(BaseModel):
    sebi_category: str
    plan_type: str
    years: list[int]
    source: str = "AMFI / MFapi.in (computed monthly)"
    rows: list[QuartileHeatmapRow]


class CategoryStatPoint(BaseModel):
    period_end: date
    peer_count: int
    mean_pct: float | None = None
    median_pct: float | None = None
    p25_pct: float | None = None
    p75_pct: float | None = None


class CategoryStatsResponse(BaseModel):
    sebi_category: str
    plan_type: str
    metric: str = Field(description="CAL_YEAR / TRAILING_1Y / TRAILING_3Y / TRAILING_5Y")
    points: list[CategoryStatPoint]


class CategoryPeriod(BaseModel):
    period: str = Field(description="1M / 3M / 6M / 1Y / 2Y / 3Y / 5Y / 7Y / 10Y")
    start_date: date
    end_date: date
    median_pct: float | None = Field(None, description="Median return of the ranked funds")
    benchmark_id: int | None = Field(
        None, description="Benchmark most funds of the category are mapped to"
    )
    benchmark_return_pct: float | None = None


class PeriodCell(BaseModel):
    period: str
    return_pct: float = Field(description="Plain return up to 1Y, CAGR for longer periods, %")
    rank: int = Field(description="1 = best")
    peer_count: int
    quartile: int = Field(description="1 = top quartile")
    start_nav: float
    end_nav: float
    previous_rank: int | None = Field(None, description="Rank at the last completed month end")
    previous_quartile: int | None = None


class CategoryReturnsFund(BaseModel):
    scheme_code: int
    scheme_name: str
    amc_name: str
    cells: list[PeriodCell] = Field(
        default_factory=list, description="Periods the fund is old enough for"
    )


class CategoryReturnsResponse(BaseModel):
    sebi_category: str
    plan_type: str
    as_of_date: date | None = Field(None, description="Common end date of every period")
    source: str = "AMFI / MFapi.in (computed nightly)"
    periods: list[CategoryPeriod] = []
    funds: list[CategoryReturnsFund] = []


class StressFundReturn(BaseModel):
    scheme_code: int
    scheme_name: str
    return_pct: float


class CategoryStressScenario(BaseModel):
    name: str
    start_date: date
    end_date: date
    median_pct: float | None = None
    benchmark_return_pct: float | None = None
    funds: list[StressFundReturn] = []


class CategoryStressResponse(BaseModel):
    sebi_category: str
    plan_type: str
    source: str = "AMFI / MFapi.in"
    scenarios: list[CategoryStressScenario] = []
