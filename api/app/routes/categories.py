from datetime import date

from fastapi import APIRouter, Path, Query

from app.core.cache import cache_key
from app.repositories import category_repo
from app.routes.common import PlanType, cached_list, cached_model
from app.schemas.category import (
    CategoryItem,
    CategoryReturnsResponse,
    CategoryStatsResponse,
    CategoryStressResponse,
    QuartileHeatmapResponse,
)
from app.services import categories

router = APIRouter(prefix="/api/v1/categories", tags=["Categories"])

CategoryName = Path(description="Normalized SEBI category, e.g. `Flexi Cap Fund`",
                    examples=["Flexi Cap Fund"])


@router.get(
    "",
    response_model=list[CategoryItem],
    summary="Normalized SEBI categories with active scheme counts",
)
def list_categories() -> list[CategoryItem]:
    return cached_list(
        cache_key("categories"),
        CategoryItem,
        lambda: [CategoryItem(**r) for r in category_repo.list_categories()],
    )


@router.get(
    "/{sebi_category}/stats",
    response_model=CategoryStatsResponse,
    summary="Category return distribution (mean, median, quartiles) over time",
)
def category_stats(
    sebi_category: str = CategoryName,
    plan_type: PlanType = "DIRECT",
    metric: str = Query(
        "CAL_YEAR",
        pattern="^(CAL_YEAR|TRAILING_1Y|TRAILING_3Y|TRAILING_5Y)$",
        description="Return measured at each period end",
    ),
) -> CategoryStatsResponse:
    return cached_model(
        cache_key("category-stats", sebi_category, plan_type, metric),
        CategoryStatsResponse,
        lambda: CategoryStatsResponse(
            sebi_category=sebi_category,
            plan_type=plan_type,
            metric=metric,
            points=category_repo.get_category_stat_history(sebi_category, plan_type, metric),
        ),
        should_cache=lambda r: bool(r.points),
    )


@router.get(
    "/{sebi_category}/quartile-heatmap",
    response_model=QuartileHeatmapResponse,
    summary="Calendar-year quartile ranks of every fund in a category",
)
def quartile_heatmap(
    sebi_category: str = CategoryName,
    plan_type: PlanType = "DIRECT",
    years: int = Query(10, ge=1, le=25, description="Calendar years to include"),
) -> QuartileHeatmapResponse:
    from_year = date.today().year - years

    def load() -> QuartileHeatmapResponse:
        rows = category_repo.get_calendar_rank_matrix(sebi_category, plan_type, from_year)
        by_scheme: dict[int, dict] = {}
        for r in rows:
            entry = by_scheme.setdefault(
                r["scheme_code"],
                {"scheme_code": r["scheme_code"], "scheme_name": r["scheme_name"],
                 "amc_name": r["amc_name"], "cells": []},
            )
            entry["cells"].append(r)
        return QuartileHeatmapResponse(
            sebi_category=sebi_category,
            plan_type=plan_type,
            years=sorted({r["year"] for r in rows}),
            rows=list(by_scheme.values()),
        )

    return cached_model(
        cache_key("quartiles", sebi_category, plan_type, years),
        QuartileHeatmapResponse,
        load,
        should_cache=lambda r: bool(r.rows),
    )


@router.get(
    "/{sebi_category}/returns",
    response_model=CategoryReturnsResponse,
    summary="Returns, ranks and quartiles of every fund for 1M to 10Y (one common end date)",
    description="Computed nightly. Up to 1Y the return is a plain return; longer periods are "
                "CAGR. Funds without a NAV in the 7 days before the end date are left out, and "
                "a cell is left out when the fund is too young for the period. `previous_*` is "
                "the rank at the last completed month end. Peer groups need at least "
                "MIN_PEER_GROUP_SIZE funds (worker setting, default 5).",
)
def category_returns(
    sebi_category: str = CategoryName, plan_type: PlanType = "DIRECT"
) -> CategoryReturnsResponse:
    return cached_model(
        cache_key("category-returns", sebi_category, plan_type),
        CategoryReturnsResponse,
        lambda: CategoryReturnsResponse(
            **categories.build_category_returns(sebi_category, plan_type)
        ),
        should_cache=lambda r: bool(r.funds),
    )


@router.get(
    "/{sebi_category}/stress",
    response_model=CategoryStressResponse,
    summary="Return of every fund in the category during each market stress window",
    description="Same windows as `/funds/{scheme_code}/analytics`. Returns use each fund's NAV "
                "on/before the window start and end (within 7 days); funds without both NAVs "
                "are left out. The benchmark is the one most funds of the category use.",
)
def category_stress(
    sebi_category: str = CategoryName, plan_type: PlanType = "DIRECT"
) -> CategoryStressResponse:
    return cached_model(
        cache_key("category-stress", sebi_category, plan_type),
        CategoryStressResponse,
        lambda: CategoryStressResponse(
            sebi_category=sebi_category, plan_type=plan_type,
            scenarios=categories.category_stress(sebi_category, plan_type),
        ),
        should_cache=lambda r: any(s.funds for s in r.scenarios),
    )
