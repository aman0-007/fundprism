from datetime import date

from pydantic import BaseModel


class OverlapStock(BaseModel):
    stock_isin: str
    stock_name: str
    sector: str | None = None
    weight_a_pct: float
    weight_b_pct: float
    overlap_pct: float


class OverlapResponse(BaseModel):
    scheme_a: int
    scheme_b: int
    total_overlap_pct: float
    common_stocks_count: int
    common_stocks: list[OverlapStock]


class BacktestPoint(BaseModel):
    nav_date: date
    invested: float
    value: float


class BacktestResponse(BaseModel):
    scheme_code: int
    mode: str
    start_date: date
    end_date: date
    total_invested: float
    current_value: float
    absolute_return_pct: float
    xirr_pct: float | None = None
    series: list[BacktestPoint]