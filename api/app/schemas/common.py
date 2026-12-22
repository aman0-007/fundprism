from datetime import date

from pydantic import BaseModel, Field


class DatedValue(BaseModel):
    date: date
    value: float


class MonthlyReturn(BaseModel):
    year: int
    month: int
    return_pct: float


class CalendarReturn(BaseModel):
    year: int
    return_pct: float
    is_ytd: bool = Field(False, description="Latest year is not complete yet")
