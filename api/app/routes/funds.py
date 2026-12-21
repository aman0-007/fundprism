from fastapi import APIRouter, HTTPException, Query

from app.core.cache import cache_get, cache_set
from app.repositories import fund_repo
from app.schemas.fund import (
    FundAnalyticsResponse,
    FundChartsResponse,
    FundDetail,
    FundNavResponse,
    HoldingItem,
)
from app.services.analytics import compute_fund_analytics

router = APIRouter(prefix="/api/v1/funds", tags=["Funds"])


@router.get("/{scheme_code}", response_model=FundDetail)
def get_fund(scheme_code: int) -> FundDetail:
    cache_key = f"fundprism:fund:{scheme_code}"
    cached = cache_get(cache_key)
    if cached is not None:
        return FundDetail(**cached)

    data = fund_repo.get_fund_detail(scheme_code)
    if not data:
        raise HTTPException(status_code=404, detail=f"Scheme {scheme_code} not found")
    cache_set(cache_key, data)
    return FundDetail(**data)


@router.get("/{scheme_code}/charts", response_model=FundChartsResponse)
def get_fund_charts(scheme_code: int) -> FundChartsResponse:
    cache_key = f"fundprism:charts:{scheme_code}"
    cached = cache_get(cache_key)
    if cached is not None:
        return FundChartsResponse(**cached)

    data = fund_repo.get_fund_charts(scheme_code)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Scheme {scheme_code} not found")

    has_data = any(
        data.get(k)
        for k in (
            "drawdown",
            "rolling_1y",
            "rolling_3y",
            "rolling_5y",
            "monthly_heatmap",
            "calendar_returns",
        )
    )
    if has_data:
        cache_set(cache_key, data)
    return FundChartsResponse(**data)


@router.get("/{scheme_code}/nav", response_model=FundNavResponse)
def get_fund_nav(
    scheme_code: int,
    period: str = Query("5Y", pattern="^(1M|6M|1Y|3Y|5Y|MAX)$"),
) -> FundNavResponse:
    cache_key = f"fundprism:nav:{scheme_code}:{period}"
    cached = cache_get(cache_key)
    if cached is not None:
        return FundNavResponse(**cached)

    points = fund_repo.get_nav_history(scheme_code, period=period)
    if not points:
        raise HTTPException(status_code=404, detail=f"No NAV history for scheme {scheme_code}")
    resp = FundNavResponse(
        scheme_code=scheme_code,
        period=period,
        as_of_date=points[-1]["nav_date"],
        points=points,
    )
    cache_set(cache_key, resp.model_dump(mode="json"))
    return resp


@router.get("/{scheme_code}/analytics", response_model=FundAnalyticsResponse)
def get_fund_analytics(
    scheme_code: int,
    period: str = Query("MAX", pattern="^(1Y|3Y|5Y|MAX)$"),
) -> FundAnalyticsResponse:
    cache_key = f"fundprism:analytics:{scheme_code}:{period}"
    cached = cache_get(cache_key)
    if cached is not None:
        return FundAnalyticsResponse(**cached)

    rows = fund_repo.get_nav_history(scheme_code, period=period)
    if not rows:
        raise HTTPException(status_code=404, detail=f"No NAV history for scheme {scheme_code}")

    computed = compute_fund_analytics(rows)
    resp = FundAnalyticsResponse(
        scheme_code=scheme_code,
        period=period,
        **computed,
    )
    if len(rows) >= 2:
        cache_set(cache_key, resp.model_dump(mode="json"))
    return resp


@router.get("/{scheme_code}/holdings", response_model=list[HoldingItem])
def get_fund_holdings(scheme_code: int) -> list[HoldingItem]:
    cache_key = f"fundprism:holdings:{scheme_code}"
    cached = cache_get(cache_key)
    if cached is not None:
        return [HoldingItem(**r) for r in cached]

    rows = fund_repo.get_latest_holdings(scheme_code)
    if rows:
        cache_set(cache_key, rows)
    return [HoldingItem(**r) for r in rows]