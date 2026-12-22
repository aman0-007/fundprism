from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.benchmark import BenchmarkSummary
from app.schemas.common import DatedValue


class GrowthPoint(BaseModel):
    date: date
    fund_value: float = Field(description="Value of INR 10,000 invested in the fund at start")
    benchmark_value: float | None = Field(None, description="Same for the benchmark")


class CalendarComparison(BaseModel):
    year: int
    fund_pct: float | None = None
    benchmark_pct: float | None = None
    category_median_pct: float | None = None
    is_ytd: bool = False


class MonthlyExcess(BaseModel):
    year: int
    month: int
    fund_pct: float
    benchmark_pct: float | None = None
    excess_pct: float | None = Field(None, description="fund_pct - benchmark_pct")


class RollingComparison(BaseModel):
    fund: list[DatedValue] = []
    benchmark: list[DatedValue] = []
    category_median: list[DatedValue] = Field(
        default_factory=list, description="Month-end category median (same plan type)"
    )


class BenchmarkComparisonResponse(BaseModel):
    scheme_code: int
    sebi_category: str | None = None
    plan_type: str | None = None
    benchmark: BenchmarkSummary | None = None
    period: str
    start_date: date | None = None
    as_of_date: date | None = None
    source: str = "AMFI / MFapi.in; benchmark source per `benchmark.source`"
    growth_of_10000: list[GrowthPoint] = []
    calendar_returns: list[CalendarComparison] = []
    monthly_excess: list[MonthlyExcess] = []
    rolling: dict[str, RollingComparison] = Field(
        default_factory=dict, description="Keys: 1Y, 3Y, 5Y (CAGR %)"
    )


class RollingRiskResponse(BaseModel):
    scheme_code: int
    benchmark: BenchmarkSummary | None = None
    as_of_date: date | None = None
    updated_at: datetime | None = None
    risk_free_rate_pct: float | None = Field(
        None, description="Average risk-free rate (%) over the latest 3Y window"
    )
    source: str = "AMFI / MFapi.in (computed nightly)"
    rolling_sharpe_3y: list[DatedValue] = []
    rolling_alpha_3y: list[DatedValue] = Field(
        default_factory=list, description="Jensen's alpha, % p.a."
    )
    rolling_beta_3y: list[DatedValue] = []
    rolling_tracking_error_1y: list[DatedValue] = Field(
        default_factory=list, description="% p.a."
    )
    rolling_volatility_3y: list[DatedValue] = Field(default_factory=list, description="% p.a.")
    benchmark_rolling_volatility_1y: list[DatedValue] = Field(
        default_factory=list, description="% p.a."
    )
    benchmark_rolling_volatility_3y: list[DatedValue] = Field(
        default_factory=list, description="% p.a."
    )
    benchmark_rolling_sharpe_3y: list[DatedValue] = []


class PeerItem(BaseModel):
    scheme_code: int
    scheme_name: str
    amc_name: str
    aum_cr: float | None = None
    is_self: bool = False
    ret_1y: float | None = None
    ret_3y: float | None = None
    ret_5y: float | None = None
    std_dev_3y: float | None = None
    sharpe_3y: float | None = None
    sortino_3y: float | None = None
    alpha_3y: float | None = None
    beta_3y: float | None = None
    upside_capture_3y: float | None = None
    downside_capture_3y: float | None = None
    max_drawdown: float | None = None
    max_drawdown_3y: float | None = None
    ter_pct: float | None = Field(None, description="Total expense ratio, % (AMFI)")


class PeerComparisonResponse(BaseModel):
    scheme_code: int
    sebi_category: str | None = None
    plan_type: str | None = None
    as_of_date: date | None = None
    source: str = "AMFI / MFapi.in (computed nightly)"
    peer_count: int = Field(description="Funds in the category and plan type (not `limit`)")
    category_median: dict[str, float | None] = Field(
        default_factory=dict, description="Median of each metric across the whole category"
    )
    peers: list[PeerItem] = []


class PeerRankPoint(BaseModel):
    period_end: date
    return_pct: float
    rank: int = Field(description="1 = best")
    peer_count: int
    quartile: int = Field(description="1 = top quartile")
    percentile: float = Field(description="100 = best")
    category_median_pct: float | None = None


class PeerRankHistoryResponse(BaseModel):
    scheme_code: int
    sebi_category: str | None = None
    plan_type: str | None = None
    metric: str
    source: str = "AMFI / MFapi.in (computed monthly)"
    as_of_date: date | None = None
    points: list[PeerRankPoint] = Field(
        default_factory=list, description="Trailing-return ranks at every completed month end"
    )
    calendar_years: list[PeerRankPoint] = Field(
        default_factory=list, description="Calendar-year ranks (period_end = 31 Dec)"
    )
