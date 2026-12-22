from datetime import date

from pydantic import BaseModel, Field


class YieldPoint(BaseModel):
    maturity_yrs: float = Field(description="Residual maturity, years")
    yield_pct: float = Field(description="Yield, % a year")


class YieldCurveResponse(BaseModel):
    as_of_date: date | None = None
    source: str | None = None
    points: list[YieldPoint] = Field(
        default_factory=list, description="Government bonds; empty until the curve is loaded"
    )
