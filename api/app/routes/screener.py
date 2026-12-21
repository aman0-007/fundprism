from fastapi import APIRouter, Query

from app.core.cache import cache_get, cache_set
from app.repositories import screener_repo
from app.schemas.screener import ScreenerFiltersResponse, ScreenerResponse, SearchResultItem

router = APIRouter(prefix="/api/v1", tags=["Screener & Search"])

_SORT_PATTERN = (
    "^(ret_1y|ret_3y|ret_5y|std_dev_3y|alpha_3y|sharpe_3y|sortino_3y|"
    "max_drawdown|upside_capture_3y|downside_capture_3y|aum_cr|ber_pct)$"
)


@router.get("/screener", response_model=ScreenerResponse)
def screener(
    category: str | None = None,
    amc_name: str | None = None,
    plan_type: str = Query("DIRECT", pattern="^(DIRECT|REGULAR)$"),
    option_type: str = Query("GROWTH", pattern="^(GROWTH|IDCW)$"),
    only_with_metrics: bool = True,
    sort_by: str = Query("ret_3y", pattern=_SORT_PATTERN),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(25, ge=1, le=250),
    offset: int = Query(0, ge=0),
) -> ScreenerResponse:
    cache_key = (
        f"fundprism:screener:{category}:{amc_name}:{plan_type}:{option_type}:"
        f"{only_with_metrics}:{sort_by}:{sort_dir}:{limit}:{offset}"
    )
    cached = cache_get(cache_key)
    if cached is not None:
        return ScreenerResponse(**cached)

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
    resp = ScreenerResponse(total=total, limit=limit, offset=offset, items=items)
    cache_set(cache_key, resp.model_dump(mode="json"))
    return resp


@router.get("/search", response_model=list[SearchResultItem])
def search(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(15, ge=1, le=50),
) -> list[SearchResultItem]:
    rows = screener_repo.search_funds(query=q, limit=limit)
    return [SearchResultItem(**r) for r in rows]


@router.get("/screener/filters", response_model=ScreenerFiltersResponse)
def screener_filters() -> ScreenerFiltersResponse:
    cache_key = "fundprism:screener:filters"
    cached = cache_get(cache_key)
    if cached is not None:
        return ScreenerFiltersResponse(**cached)

    data = screener_repo.get_screener_filters()
    cache_set(cache_key, data)
    return ScreenerFiltersResponse(**data)