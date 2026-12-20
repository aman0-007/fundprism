from pydantic import BaseModel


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
    ret_1y: float | None = None
    ret_3y: float | None = None
    ret_5y: float | None = None
    sharpe_3y: float | None = None
    max_drawdown: float | None = None


class ScreenerResponse(BaseModel):
    total: int
    limit: int
    offset: int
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
    categories: list[str]
    amcs: list[str]