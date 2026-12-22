from datetime import date
from typing import Any

from fastapi import APIRouter, Query

from app.core.cache import cache_key
from app.repositories import benchmark_repo, fund_repo, performance_repo
from app.repositories.common import effective_period, window_start
from app.routes.common import (
    NOT_FOUND,
    EndDate,
    LongPeriod,
    Period,
    SchemeCode,
    StartDate,
    cached_list,
    cached_model,
    check_range,
    not_found,
)
from app.schemas.fund import (
    FundAnalyticsResponse,
    FundChartsResponse,
    FundDetail,
    FundNavResponse,
    HoldingItem,
)
from app.services import portfolio
from app.services.analytics import compute_fund_analytics
from app.services.categories import category_stress
from app.services.series import as_points

router = APIRouter(prefix="/api/v1/funds", tags=["Funds"])

_CHART_KEYS = (
    "drawdown", "rolling_1y", "rolling_3y", "rolling_5y", "monthly_heatmap", "calendar_returns",
)


@router.get(
    "/{scheme_code}",
    response_model=FundDetail,
    summary="Fund detail with latest NAV, metrics and benchmark",
    responses=NOT_FOUND,
)
def get_fund(scheme_code: SchemeCode) -> FundDetail:
    def load() -> FundDetail:
        data = fund_repo.get_fund_detail(scheme_code)
        if not data:
            raise not_found(f"Scheme {scheme_code} not found")
        return FundDetail(**data)

    return cached_model(cache_key("fund", scheme_code), FundDetail, load)


@router.get(
    "/{scheme_code}/charts",
    response_model=FundChartsResponse,
    summary="Pre-computed chart series (drawdown, rolling returns, heatmap, calendar)",
    responses=NOT_FOUND,
)
def get_fund_charts(scheme_code: SchemeCode) -> FundChartsResponse:
    def load() -> FundChartsResponse:
        data = fund_repo.get_fund_charts(scheme_code)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return FundChartsResponse(**data)

    return cached_model(
        cache_key("charts", scheme_code),
        FundChartsResponse,
        load,
        should_cache=lambda r: any(getattr(r, k) for k in _CHART_KEYS),
    )


@router.get(
    "/{scheme_code}/nav",
    response_model=FundNavResponse,
    summary="NAV history for a period or an explicit date range",
    description="Preset periods are measured back from the latest available NAV.",
    responses=NOT_FOUND,
)
def get_fund_nav(
    scheme_code: SchemeCode,
    period: Period = "5Y",
    start_date: StartDate = None,
    end_date: EndDate = None,
) -> FundNavResponse:
    check_range(start_date, end_date)

    def load() -> FundNavResponse:
        points = fund_repo.get_nav_history(scheme_code, period, start_date, end_date)
        if not points:
            raise not_found(f"No NAV history for scheme {scheme_code}")
        return FundNavResponse(
            scheme_code=scheme_code,
            period=effective_period(period, start_date, end_date),
            as_of_date=points[-1]["nav_date"],
            points=[{"date": p["nav_date"], "nav": p["nav"]} for p in points],
        )

    return cached_model(
        cache_key("nav", scheme_code, period, start_date, end_date), FundNavResponse, load
    )


@router.get(
    "/{scheme_code}/analytics",
    response_model=FundAnalyticsResponse,
    summary="VaR/CVaR, rolling volatility, drawdown episodes, stress tests, return distribution",
    description=(
        "`period` applies to VaR/CVaR, rolling volatility and the return distribution only. "
        "Stress scenarios and drawdown episodes always use the full NAV history. Stress "
        "scenarios include the benchmark's return over the same window when the fund has a "
        "mapped benchmark. The 2008 window needs pre-2013 history (Regular plans)."
    ),
    responses=NOT_FOUND,
)
def get_fund_analytics(
    scheme_code: SchemeCode, period: LongPeriod = "MAX"
) -> FundAnalyticsResponse:
    def load() -> FundAnalyticsResponse:
        full = fund_repo.get_nav_history(scheme_code, period="MAX")
        if not full:
            raise not_found(f"No NAV history for scheme {scheme_code}")
        start = window_start(full[-1]["nav_date"], period)
        rows = [r for r in full if start is None or r["nav_date"] >= start]
        benchmark, bench_points = _benchmark_for(scheme_code, full[0]["nav_date"])
        computed = compute_fund_analytics(rows, bench_points, full_rows=full)
        ctx = performance_repo.get_fund_context(scheme_code) or {}
        if ctx.get("sebi_category"):
            medians = {s["name"]: s["median_pct"]
                       for s in category_stress(ctx["sebi_category"], ctx["plan_type"])}
            for scenario in computed["stress_scenarios"]:
                scenario["category_median_return_pct"] = medians.get(scenario["name"])
        return FundAnalyticsResponse(
            scheme_code=scheme_code, period=period, benchmark=benchmark, **computed
        )

    return cached_model(
        cache_key("analytics", scheme_code, period),
        FundAnalyticsResponse,
        load,
        should_cache=lambda r: bool(r.var_metrics),  # at least two NAV points
    )


def _benchmark_for(
    scheme_code: int, start: date
) -> tuple[dict[str, Any] | None, list[tuple[date, float]] | None]:
    """Mapped benchmark meta and its levels from ``start`` onwards (None when unmapped)."""
    ctx = performance_repo.get_fund_context(scheme_code)
    if not ctx or not ctx["benchmark_id"]:
        return None, None
    benchmark = benchmark_repo.get_benchmark_meta(ctx["benchmark_id"])
    rows = benchmark_repo.get_benchmark_points(ctx["benchmark_id"], "MAX", start_date=start)
    return benchmark, as_points(rows, "price_date", "close_value")


@router.get(
    "/{scheme_code}/holdings",
    response_model=list[HoldingItem],
    summary="Portfolio holdings of the latest (or a given) disclosure",
    description="Use `/holdings/dates` to list available disclosure dates. All plans of a fund "
                "share one portfolio: when this scheme has no disclosure of its own, the sibling "
                "plan's disclosure is used. Empty security fields are filled from the security "
                "master. Benchmark weights need the benchmark's constituents.",
)
def get_fund_holdings(
    scheme_code: SchemeCode,
    as_of: date | None = Query(None, description="Snapshot on/before this date"),
) -> list[HoldingItem]:
    def load() -> list[HoldingItem]:
        return [HoldingItem(**r) for r in portfolio.build_holdings(scheme_code, as_of)]

    return cached_list(cache_key("holdings", scheme_code, as_of), HoldingItem, load)
