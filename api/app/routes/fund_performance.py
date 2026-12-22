from fastapi import APIRouter, Query

from app.core.cache import cache_key
from app.routes.common import (
    NOT_FOUND,
    ComparisonPeriod,
    EndDate,
    SchemeCode,
    StartDate,
    cached_model,
    check_range,
    not_found,
)
from app.schemas.performance import (
    BenchmarkComparisonResponse,
    PeerComparisonResponse,
    PeerRankHistoryResponse,
    RollingRiskResponse,
)
from app.services import performance

router = APIRouter(prefix="/api/v1/funds", tags=["Fund Performance"])


@router.get(
    "/{scheme_code}/benchmark-comparison",
    response_model=BenchmarkComparisonResponse,
    summary="Fund vs benchmark vs category: growth of 10,000, calendar, monthly excess, rolling",
    description=(
        "Benchmark data comes from the benchmark mapped to the fund (see `benchmark.source` "
        "for TRI vs proxy). Category medians come from the monthly peer-ranking job and are "
        "computed within the same plan type (Direct / Regular)."
    ),
    responses=NOT_FOUND,
)
def benchmark_comparison(
    scheme_code: SchemeCode,
    period: ComparisonPeriod = "MAX",
    start_date: StartDate = None,
    end_date: EndDate = None,
) -> BenchmarkComparisonResponse:
    check_range(start_date, end_date)

    def load() -> BenchmarkComparisonResponse:
        data = performance.build_benchmark_comparison(scheme_code, period, start_date, end_date)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return BenchmarkComparisonResponse(**data)

    return cached_model(
        cache_key("bench-cmp", scheme_code, period, start_date, end_date),
        BenchmarkComparisonResponse,
        load,
        should_cache=lambda r: bool(r.growth_of_10000),
    )


@router.get(
    "/{scheme_code}/rolling-risk",
    response_model=RollingRiskResponse,
    summary="Rolling 3Y Sharpe, alpha, beta, volatility and 1Y tracking error, with the "
            "benchmark's rolling volatility and Sharpe (weekly points)",
    description=(
        "Points exist only where the full window is available. Alpha/beta/tracking error "
        "and the benchmark series need a mapped benchmark."
    ),
    responses=NOT_FOUND,
)
def rolling_risk(scheme_code: SchemeCode) -> RollingRiskResponse:
    def load() -> RollingRiskResponse:
        data = performance.build_rolling_risk(scheme_code)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return RollingRiskResponse(**data)

    return cached_model(
        cache_key("rolling-risk", scheme_code),
        RollingRiskResponse,
        load,
        should_cache=lambda r: r.updated_at is not None,
    )


@router.get(
    "/{scheme_code}/peers",
    response_model=PeerComparisonResponse,
    summary="Peer funds in the same SEBI category and plan type with their latest metrics",
    responses=NOT_FOUND,
)
def peers(
    scheme_code: SchemeCode,
    limit: int = Query(50, ge=1, le=500, description="Peers returned (best 3Y return first)"),
) -> PeerComparisonResponse:
    def load() -> PeerComparisonResponse:
        data = performance.build_peer_comparison(scheme_code, limit)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return PeerComparisonResponse(**data)

    return cached_model(
        cache_key("peers", scheme_code, limit),
        PeerComparisonResponse,
        load,
        should_cache=lambda r: r.peer_count > 0,
    )


@router.get(
    "/{scheme_code}/peer-ranks",
    response_model=PeerRankHistoryResponse,
    summary="Category rank / quartile history (month ends) and calendar-year ranks",
    description="Peer groups need at least MIN_PEER_GROUP_SIZE funds (worker setting, "
                "default 5).",
    responses=NOT_FOUND,
)
def peer_ranks(
    scheme_code: SchemeCode,
    metric: str = Query(
        "TRAILING_1Y",
        pattern="^(TRAILING_1Y|TRAILING_3Y|TRAILING_5Y)$",
        description="Trailing return used for the rank history",
    ),
) -> PeerRankHistoryResponse:
    def load() -> PeerRankHistoryResponse:
        data = performance.build_peer_rank_history(scheme_code, metric)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return PeerRankHistoryResponse(**data)

    return cached_model(
        cache_key("peer-ranks", scheme_code, metric),
        PeerRankHistoryResponse,
        load,
        should_cache=lambda r: bool(r.points or r.calendar_years),
    )
