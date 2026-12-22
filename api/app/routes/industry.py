from fastapi import APIRouter, Query

from app.core.cache import cache_key
from app.routes.common import cached_model
from app.schemas.industry import IndustryAumResponse
from app.services import categories

router = APIRouter(prefix="/api/v1/industry", tags=["Industry"])


@router.get(
    "/aum-history",
    response_model=IndustryAumResponse,
    summary="Industry average AUM and estimated net flows by category or AMC (quarterly)",
    description="Built by the worker from AMFI's scheme-wise quarterly average AUM after each "
                "AMFI load. Flows use the same estimate as `/funds/{scheme_code}/aum-history`; "
                "`flow_coverage_pct` is the share of assets with NAV data for it. Schemes "
                "without a category are grouped under `Unclassified`.",
)
def industry_aum_history(
    group_by: str = Query("category", pattern="^(category|amc)$",
                          description="Group by SEBI category or by AMC"),
    sebi_category: str | None = Query(None, description="Only this normalized SEBI category"),
    amc_name: str | None = Query(None, description="Only this AMC"),
    quarters: int = Query(40, ge=1, le=80, description="Latest quarters to return"),
) -> IndustryAumResponse:
    return cached_model(
        cache_key("industry-aum", group_by, sebi_category, amc_name, quarters),
        IndustryAumResponse,
        lambda: IndustryAumResponse(
            **categories.build_industry_aum(group_by, sebi_category, amc_name, quarters)
        ),
        should_cache=lambda r: bool(r.groups),
    )
