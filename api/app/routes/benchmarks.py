from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.core.cache import cache_get, cache_set
from app.repositories import benchmark_repo
from app.schemas.benchmark import BenchmarkListItem, BenchmarkSeriesResponse

router = APIRouter(prefix="/api/v1/benchmarks", tags=["Benchmarks"])


@router.get("", response_model=list[BenchmarkListItem])
def list_benchmarks() -> list[BenchmarkListItem]:
    cache_key = "fundprism:benchmarks:list"
    cached = cache_get(cache_key)
    if cached is not None:
        return [BenchmarkListItem(**r) for r in cached]

    rows = benchmark_repo.list_benchmarks()
    if rows:
        cache_set(cache_key, rows)
    return [BenchmarkListItem(**r) for r in rows]


@router.get("/{benchmark_id}/series", response_model=BenchmarkSeriesResponse)
def get_benchmark_series(
    benchmark_id: int,
    period: str = Query("5Y", pattern="^(1M|6M|1Y|3Y|5Y|MAX)$"),
    start_date: date | None = None,
    end_date: date | None = None,
) -> BenchmarkSeriesResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date must be <= end_date")

    cache_key = f"fundprism:benchmark:{benchmark_id}:{period}:{start_date}:{end_date}"
    cached = cache_get(cache_key)
    if cached is not None:
        return BenchmarkSeriesResponse(**cached)

    data = benchmark_repo.get_benchmark_series(
        benchmark_id=benchmark_id,
        period=period,
        start_date=start_date,
        end_date=end_date,
    )
    if not data:
        raise HTTPException(status_code=404, detail=f"Benchmark {benchmark_id} not found")

    if data["points"]:
        cache_set(cache_key, data)
    return BenchmarkSeriesResponse(**data)