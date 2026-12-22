from datetime import date

from fastapi import APIRouter, Query

from app.core.cache import cache_key
from app.repositories import market_repo
from app.routes.common import cached_model
from app.schemas.market import YieldCurveResponse

router = APIRouter(prefix="/api/v1/market", tags=["Market"])


@router.get(
    "/yield-curve",
    response_model=YieldCurveResponse,
    summary="Government bond yield curve",
    description="Latest curve on or before `as_of` (latest overall when omitted), from the "
                "`yield_curve` reference dataset. `points` is empty until it is loaded.",
)
def yield_curve(
    as_of: date | None = Query(None, description="Curve date (YYYY-MM-DD); latest on/before"),
) -> YieldCurveResponse:
    def load() -> YieldCurveResponse:
        rows = market_repo.get_yield_curve(as_of)
        return YieldCurveResponse(
            as_of_date=rows[0]["curve_date"] if rows else None,
            source=rows[0]["source"] if rows else None,
            points=[{"maturity_yrs": float(r["maturity_yrs"]),
                     "yield_pct": float(r["yield_pct"])} for r in rows],
        )

    return cached_model(
        cache_key("yield-curve", as_of), YieldCurveResponse, load,
        should_cache=lambda r: bool(r.points),
    )
