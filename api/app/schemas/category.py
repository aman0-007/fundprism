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
