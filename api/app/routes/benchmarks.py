from datetime import date

from fastapi import APIRouter, Path, Query

from app.core.cache import cache_key
from app.repositories import benchmark_repo
from app.routes.common import (
    NOT_FOUND,
    EndDate,
    Period,
    StartDate,
    cached_list,
    cached_model,
    check_range,
    not_found,
)
from app.schemas.benchmark import (
    BenchmarkChartsResponse,
    BenchmarkConstituentsResponse,
    BenchmarkListItem,
    BenchmarkSeriesResponse,
)
from app.services.series import dated_values

router = APIRouter(prefix="/api/v1/benchmarks", tags=["Benchmarks"])

BenchmarkId = Path(description="Benchmark id from `GET /api/v1/benchmarks`")


@router.get(
    "",
    response_model=list[BenchmarkListItem],
    summary="All benchmarks with history range and provenance",
    description="`is_proxy=true` means the series is an index fund's NAV, not the official TRI.",
)
def list_benchmarks() -> list[BenchmarkListItem]:
    return cached_list(
        cache_key("benchmarks", "list"),
        BenchmarkListItem,
        lambda: [BenchmarkListItem(**r) for r in benchmark_repo.list_benchmarks()],
    )


@router.get(
    "/{benchmark_id}/series",
    response_model=BenchmarkSeriesResponse,
    summary="Benchmark index levels for a period or date range",
    responses=NOT_FOUND,
)
def get_benchmark_series(
    benchmark_id: int = BenchmarkId,
    period: Period = "5Y",
    start_date: StartDate = None,
    end_date: EndDate = None,
) -> BenchmarkSeriesResponse:
    check_range(start_date, end_date)

    def load() -> BenchmarkSeriesResponse:
        data = benchmark_repo.get_benchmark_series(benchmark_id, period, start_date, end_date)
        if not data:
            raise not_found(f"Benchmark {benchmark_id} not found")
        return BenchmarkSeriesResponse(**data)

    return cached_model(
        cache_key("benchmark", benchmark_id, period, start_date, end_date),
        BenchmarkSeriesResponse,
        load,
        should_cache=lambda r: bool(r.points),
    )


@router.get(
    "/{benchmark_id}/charts",
    response_model=BenchmarkChartsResponse,
    summary="Pre-computed benchmark drawdown and monthly/calendar/rolling returns",
    responses=NOT_FOUND,
)
def get_benchmark_charts(benchmark_id: int = BenchmarkId) -> BenchmarkChartsResponse:
    def load() -> BenchmarkChartsResponse:
        meta = benchmark_repo.get_benchmark_meta(benchmark_id)
        if meta is None:
            raise not_found(f"Benchmark {benchmark_id} not found")
        series = benchmark_repo.get_benchmark_chart_series(benchmark_id)
        for key in ("rolling_1y", "rolling_3y", "rolling_5y"):
            series[key] = dated_values(series.get(key), "rolling_cagr")
        series["drawdown"] = dated_values(series.get("drawdown"), "drawdown_pct")
        return BenchmarkChartsResponse(**meta, **series)

    return cached_model(
        cache_key("benchmark-charts", benchmark_id),
        BenchmarkChartsResponse,
        load,
        should_cache=lambda r: r.updated_at is not None,
    )


@router.get(
    "/{benchmark_id}/constituents",
    response_model=BenchmarkConstituentsResponse,
    summary="Index constituents with weights, sector and valuation",
    description="Available once constituents are imported (dataset `benchmark_constituents`).",
    responses=NOT_FOUND,
)
def get_benchmark_constituents(
    benchmark_id: int = BenchmarkId,
    as_of: date | None = Query(None, description="Snapshot on/before this date"),
) -> BenchmarkConstituentsResponse:
    def load() -> BenchmarkConstituentsResponse:
        meta = benchmark_repo.get_benchmark_meta(benchmark_id)
        if meta is None:
            raise not_found(f"Benchmark {benchmark_id} not found")
        return BenchmarkConstituentsResponse(
            **meta, **benchmark_repo.get_benchmark_constituents(benchmark_id, as_of)
        )

    return cached_model(
        cache_key("benchmark-constituents", benchmark_id, as_of),
        BenchmarkConstituentsResponse,
        load,
        should_cache=lambda r: bool(r.constituents),
    )
