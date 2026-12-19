from fastapi import APIRouter, HTTPException, Query

from app.repositories import fund_repo
from app.schemas.fund import (
    FundChartsResponse,
    FundDetail,
    FundNavResponse,
    HoldingItem,
)

router = APIRouter(prefix="/api/v1/funds", tags=["Funds"])


@router.get("/{scheme_code}", response_model=FundDetail)
def get_fund(scheme_code: int) -> FundDetail:
    data = fund_repo.get_fund_detail(scheme_code)
    if not data:
        raise HTTPException(status_code=404, detail=f"Scheme {scheme_code} not found")
    return FundDetail(**data)


@router.get("/{scheme_code}/charts", response_model=FundChartsResponse)
def get_fund_charts(scheme_code: int) -> FundChartsResponse:
    return FundChartsResponse(**fund_repo.get_fund_charts(scheme_code))


@router.get("/{scheme_code}/nav", response_model=FundNavResponse)
def get_fund_nav(
    scheme_code: int,
    period: str = Query("5Y", pattern="^(1M|6M|1Y|3Y|5Y|MAX)$"),
) -> FundNavResponse:
    points = fund_repo.get_nav_history(scheme_code, period=period)
    if not points:
        raise HTTPException(status_code=404, detail=f"No NAV history for scheme {scheme_code}")
    return FundNavResponse(scheme_code=scheme_code, period=period, points=points)


@router.get("/{scheme_code}/holdings", response_model=list[HoldingItem])
def get_fund_holdings(scheme_code: int) -> list[HoldingItem]:
    rows = fund_repo.get_latest_holdings(scheme_code)
    return [HoldingItem(**r) for r in rows]