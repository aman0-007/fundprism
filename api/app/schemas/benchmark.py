from datetime import date

from pydantic import BaseModel


class BenchmarkSummary(BaseModel):
    benchmark_id: int
    name: str
    code: str
    is_tri: bool
    is_proxy: bool
    source: str


class BenchmarkListItem(BenchmarkSummary):
    start_date: date | None = None
    end_date: date | None = None
    points_count: int = 0


class BenchmarkPoint(BaseModel):
    price_date: date
    close_value: float


class BenchmarkSeriesResponse(BenchmarkSummary):
    period: str
    as_of_date: date | None = None
    points: list[BenchmarkPoint] = []