from datetime import date

from pydantic import BaseModel, Field


class ScreenerItem(BaseModel):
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
    ter_pct: float | None = Field(None, description="Total expense ratio, % (AMFI)")
    as_of_date: date | None = None
    ret_1m: float | None = None
    ret_3m: float | None = None
    ret_6m: float | None = None
    ret_1y: float | None = None
    ret_2y: float | None = None
    ret_3y: float | None = None
    ret_5y: float | None = None
    ret_7y: float | None = None
    ret_10y: float | None = None
    std_dev_3y: float | None = None
    beta_3y: float | None = None
    alpha_3y: float | None = None
    sharpe_3y: float | None = None
    sortino_3y: float | None = None
    r_squared_3y: float | None = None
    max_drawdown: float | None = None
    max_drawdown_3y: float | None = None
    upside_capture_3y: float | None = None
    downside_capture_3y: float | None = None
    sebi_category: str | None = None
    treynor_3y: float | None = None
    information_ratio_3y: float | None = None
    tracking_error_3y: float | None = None


class ScreenerResponse(BaseModel):
    total: int
    limit: int
    offset: int
    source: str = "AMFI / MFapi.in"
    items: list[ScreenerItem]


class SearchResultItem(BaseModel):
    scheme_code: int
    parent_fund_id: str
    scheme_name: str
    amc_name: str
    category: str
    plan_type: str
    option_type: str


class ScreenerFiltersResponse(BaseModel):
    categories: list[str] = Field(description="Raw AMFI category headers")
    amcs: list[str]
    sebi_categories: list[str] = Field(
        default_factory=list, description="Normalized SEBI categories (use `sebi_category`)"
    )