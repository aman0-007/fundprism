from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.benchmark import BenchmarkSummary
from app.schemas.common import CalendarReturn, DatedValue, MonthlyReturn


class FundVariant(BaseModel):
    scheme_code: int
    scheme_name: str
    plan_type: str
    option_type: str


class FundMetrics(BaseModel):
    as_of_date: date
    ret_1w: float | None = None
    ret_1m: float | None = None
    ret_3m: float | None = None
    ret_6m: float | None = None
    ret_1y: float | None = Field(None, description="Plain 1-year return, %")
    ret_2y: float | None = Field(None, description="CAGR, %")
    ret_3y: float | None = Field(None, description="CAGR, %")
    ret_5y: float | None = Field(None, description="CAGR, %")
    ret_7y: float | None = Field(None, description="CAGR, %")
    ret_10y: float | None = Field(None, description="CAGR, %")
    ret_inception: float | None = None
    std_dev_3y: float | None = None
    beta_3y: float | None = None
    alpha_3y: float | None = None
    sharpe_3y: float | None = None
    sortino_3y: float | None = None
    r_squared_3y: float | None = None
    tracking_error_1y: float | None = None
    tracking_diff_1y: float | None = None
    max_drawdown: float | None = Field(None, description="Over the full history, % (<= 0)")
    max_drawdown_3y: float | None = Field(None, description="Within the last 3 years, % (<= 0)")
    avg_rolling_3y: float | None = None
    min_rolling_3y: float | None = None
    max_rolling_3y: float | None = None
    upside_capture_3y: float | None = None
    downside_capture_3y: float | None = None
    upside_capture_max: float | None = Field(
        None, description="Monthly geometric upside capture over the full common history, %"
    )
    downside_capture_max: float | None = Field(
        None, description="Monthly geometric downside capture over the full common history, %"
    )
    treynor_3y: float | None = Field(
        None, description="(Annualized return - risk-free) / beta, in % points"
    )
    information_ratio_3y: float | None = Field(
        None, description="Annualized active return / tracking error vs benchmark"
    )
    tracking_error_3y: float | None = Field(None, description="Annualized, % (3Y window)")
    history_start_date: date | None = Field(None, description="First stored NAV date")
    risk_free_rate_pct: float | None = Field(
        None, description="Average annual risk-free rate (%) used for Sharpe/Sortino/alpha"
    )


class FundDetail(BaseModel):
    scheme_code: int
    parent_fund_id: str
    scheme_name: str
    amc_name: str
    category: str
    plan_type: str
    option_type: str
    is_passive: bool
    aum_cr: float | None = Field(
        None, description="Latest AUM of this plan, INR crore (see `aum_source`)"
    )
    aum_as_of_date: date | None = Field(None, description="Date the AUM figure refers to")
    aum_source: str | None = Field(
        None,
        description="AMFI_AAUM = AMFI quarterly average AUM (as of the quarter end); "
                    "otherwise a month-end figure from an import",
    )
    ber_pct: float | None = Field(None, description="Base expense ratio, % (AMFI)")
    ter_pct: float | None = Field(
        None, description="Total expense ratio incl. brokerage, levies and GST, % (AMFI)"
    )
    ter_as_of_date: date | None = Field(None, description="Date of the latest AMFI TER")
    tax_treatment: str | None = None
    riskometer: str | None = None
    sebi_category: str | None = Field(None, description="Normalized SEBI category")
    category_group: str | None = Field(
        None, description="EQUITY / DEBT / HYBRID / SOLUTION / INDEX / ETF / FOF / OTHER"
    )
    benchmark_source: str | None = Field(
        None, description="How the benchmark was assigned: OFFICIAL / PASSIVE_RULE / CATEGORY_RULE"
    )
    is_active: bool | None = None
    latest_nav: float | None = None
    latest_nav_date: date | None = None
    benchmark: BenchmarkSummary | None = None
    source: str = "AMFI / MFapi.in"
    metrics: FundMetrics | None = None
    variants: list[FundVariant] = []


class NavPoint(BaseModel):
    date: date
    nav: float


class FundNavResponse(BaseModel):
    scheme_code: int
    period: str
    as_of_date: date | None = None
    source: str = "AMFI / MFapi.in"
    points: list[NavPoint]


class FundChartsResponse(BaseModel):
    scheme_code: int
    updated_at: datetime | None = None
    as_of_date: date | None = Field(None, description="Date of the latest data point")
    source: str = "AMFI / MFapi.in"
    drawdown: list[DatedValue] = Field(
        default_factory=list, description="Drawdown from the running peak, % (<= 0)"
    )
    rolling_1y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
    rolling_3y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
    rolling_5y: list[DatedValue] = Field(default_factory=list, description="Rolling CAGR, %")
    monthly_heatmap: list[MonthlyReturn] = []
    calendar_returns: list[CalendarReturn] = []


class HoldingItem(BaseModel):
    as_of_date: date
    isin: str
    security_name: str
    asset_class: str
    sector: str | None = None
    market_cap_class: str | None = Field(None, description="LARGE / MID / SMALL")
    weight_pct: float = Field(description="Percent of net assets (0-100)")
    industry: str | None = None
    issuer: str | None = None
    credit_rating: str | None = None
    maturity_date: date | None = None
    ytm_pct: float | None = None
    benchmark_weight_pct: float | None = Field(
        None, description="Weight in the fund's benchmark (equity; null without constituents)"
    )
    active_weight_pct: float | None = Field(None, description="weight_pct - benchmark_weight_pct")
    modified_duration_yrs: float | None = Field(
        None,
        description="From coupon, maturity and yield (half-yearly coupons for government "
                    "securities, yearly otherwise). T-bills, CP and CD have no coupon (0); "
                    "null for other bonds missing a coupon, and when maturity or yield is "
                    "missing",
    )


class VarMetrics(BaseModel):
    var_95_daily_pct: float | None = None
    cvar_95_daily_pct: float | None = None
    var_99_daily_pct: float | None = None
    cvar_99_daily_pct: float | None = None
    var_95_monthly_pct: float | None = None
    cvar_95_monthly_pct: float | None = None
    var_99_monthly_pct: float | None = None
    cvar_99_monthly_pct: float | None = None


class DrawdownEpisode(BaseModel):
    peak_date: date
    trough_date: date
    recovery_date: date | None = None
    max_drawdown_pct: float
    days_to_trough: int
    days_to_recovery: int | None = None
    total_days: int
    recovered: bool


class StressScenario(BaseModel):
    name: str
    start_date: date
    end_date: date
    available: bool
    return_pct: float | None = None
    max_drawdown_pct: float | None = None
    recovery_date: date | None = None
    benchmark_return_pct: float | None = Field(
        None, description="Benchmark return over the same window (when mapped)"
    )
    excess_return_pct: float | None = None
    category_median_return_pct: float | None = Field(
        None, description="Median return of the category's funds (same plan type) in the window"
    )


class HistogramBin(BaseModel):
    lower_pct: float
    upper_pct: float
    count: int


class ReturnDistribution(BaseModel):
    frequency: str = Field(description="MONTHLY")
    observations: int
    mean_pct: float | None = None
    std_dev_pct: float | None = None
    skewness: float | None = None
    excess_kurtosis: float | None = None
    positive_pct: float | None = Field(None, description="Share of positive periods, %")
    best_pct: float | None = None
    worst_pct: float | None = None
    bins: list[HistogramBin] = []


class FundAnalyticsResponse(BaseModel):
    scheme_code: int
    period: str
    as_of_date: date | None = None
    periods_per_year: int
    source: str = "AMFI / MFapi.in"
    var_metrics: VarMetrics
    rolling_volatility_1y: list[DatedValue] = Field(
        default_factory=list, description="Annualized volatility of daily returns, %"
    )
    drawdown_episodes: list[DrawdownEpisode] = []
    stress_scenarios: list[StressScenario] = []
    return_distribution: ReturnDistribution | None = None
    benchmark: BenchmarkSummary | None = None