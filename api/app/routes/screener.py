from fastapi import APIRouter, Query

from app.repositories import screener_repo
from app.schemas.screener import ScreenerFiltersResponse, ScreenerResponse, SearchResultItem

router = APIRouter(prefix="/api/v1", tags=["Screener & Search"])


@router.get("/screener", response_model=ScreenerResponse)
def screener(
    category: str | None = None,
    amc_name: str | None = None,
    plan_type: str = Query("DIRECT", pattern="^(DIRECT|REGULAR)$"),
    option_type: str = Query("GROWTH", pattern="^(GROWTH|IDCW)$"),
    only_with_metrics: bool = True,
    sort_by: str = Query(
        "ret_3y",
        pattern="^(ret_1y|ret_3y|ret_5y|sharpe_3y|max_drawdown|aum_cr|ber_pct)$",
    ),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> ScreenerResponse:
    total, items = screener_repo.query_screener(
        category=category,
        amc_name=amc_name,
        plan_type=plan_type,
        option_type=option_type,
        only_with_metrics=only_with_metrics,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    return ScreenerResponse(total=total, limit=limit, offset=offset, items=items)


@router.get("/search", response_model=list[SearchResultItem])
def search(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(15, ge=1, le=50),
) -> list[SearchResultItem]:
    rows = screener_repo.search_funds(query=q, limit=limit)
    return [SearchResultItem(**r) for r in rows]

@router.get("/screener/filters", response_model=ScreenerFiltersResponse)
def screener_filters() -> ScreenerFiltersResponse:
    return ScreenerFiltersResponse(**screener_repo.get_screener_filters())