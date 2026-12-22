from datetime import date

from pydantic import BaseModel, Field


class OverlapStock(BaseModel):
    isin: str
    security_name: str
    sector: str | None = None
    weight_a_pct: float
    weight_b_pct: float
    overlap_pct: float


class OverlapResponse(BaseModel):
    scheme_a: int
    scheme_b: int
    as_of_date_a: date | None = None
    as_of_date_b: date | None = None
    source: str = "RapidAPI / SEBI monthly disclosures"
    total_overlap_pct: float
    holdings_count_a: int = Field(description="Holdings of fund A that were compared")
    holdings_count_b: int = Field(description="Holdings of fund B that were compared")
    common_stocks_count: int
    common_stocks: list[OverlapStock]


class BacktestPoint(BaseModel):
    date: date
    invested: float
    value: float


class BacktestResponse(BaseModel):
    scheme_code: int
    mode: str
    start_date: date
    end_date: date
    as_of_date: date | None = None
    source: str = "AMFI / MFapi.in"
    total_invested: float
    current_value: float
    absolute_return_pct: float
    xirr_pct: float | None = None
    series: list[BacktestPoint]


class CorrelationResponse(BaseModel):
    scheme_codes: list[int]
    period: str
    source: str = "AMFI / MFapi.in"
    matrix: list[list[float | None]] = Field(
        description="Pearson correlation of daily returns; rows/columns follow `labels`"
    )
    observations: list[list[int]]
    benchmark_ids: list[int] = []
    labels: list[str] = Field(
        default_factory=list, description="Row/column labels: scheme codes then benchmark codes"
    )
    start_date: date | None = None
    end_date: date | None = None
    as_of_date: date | None = Field(None, description="Latest date used in the matrix")


class OverlapMatrixResponse(BaseModel):
    scheme_codes: list[int]
    source: str = "RapidAPI / SEBI monthly disclosures"
    as_of_dates: list[date | None] = Field(description="Holdings date per scheme (same order)")
    matrix: list[list[float | None]] = Field(
        description="Sum of min(weight_a, weight_b) over common equity ISINs, % of NAV. "
                    "The diagonal is each fund's own equity weight; null = no holdings"
    )
    common_counts: list[list[int]]