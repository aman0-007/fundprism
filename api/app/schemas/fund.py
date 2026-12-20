from datetime import date
from typing import Any

from pydantic import BaseModel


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
    ret_1y: float | None = None
    ret_3y: float | None = None
    ret_5y: float | None = None
    ret_inception: float | None = None
    std_dev_3y: float | None = None
    beta_3y: float | None = None
    alpha_3y: float | None = None
    sharpe_3y: float | None = None
    sortino_3y: float | None = None
    r_squared_3y: float | None = None
    tracking_error_1y: float | None = None
    tracking_diff_1y: float | None = None
    max_drawdown: float | None = None
    avg_rolling_3y: float | None = None
    min_rolling_3y: float | None = None
    max_rolling_3y: float | None = None
    upside_capture_3y: float | None = None
    downside_capture_3y: float | None = None


class FundDetail(BaseModel):
    scheme_code: int
    parent_fund_id: str
    scheme_name: str
    amc_name: str
    category: str
    plan_type: str
    option_type: str
    is_passive: bool
    aum_cr: float | None = None
    ber_pct: float | None = None
    total_cost_pct: float | None = None
    tax_treatment: str | None = None
    riskometer: str | None = None
    latest_nav: float | None = None
    latest_nav_date: date | None = None
    metrics: FundMetrics | None = None
    variants: list[FundVariant] = []


class NavPoint(BaseModel):
    nav_date: date
    nav: float


class FundNavResponse(BaseModel):
    scheme_code: int
    period: str
    points: list[NavPoint]


class FundChartsResponse(BaseModel):
    scheme_code: int
    drawdown: list[dict[str, Any]] = []
    rolling_3y: list[dict[str, Any]] = []
    rolling_5y: list[dict[str, Any]] = []
    monthly_heatmap: list[dict[str, Any]] = []
    calendar_returns: list[dict[str, Any]] = []


class HoldingItem(BaseModel):
    as_of_date: date
    stock_isin: str
    stock_name: str
    asset_class: str
    sector: str | None = None
    market_cap: str | None = None
    weight_pct: float