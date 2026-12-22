from datetime import date

from fastapi import APIRouter, Query

from app.core.cache import cache_key
from app.routes.common import NOT_FOUND, SchemeCode, cached_model, not_found
from app.schemas.portfolio import (
    AttributionResponse,
    FactorExposureResponse,
    HoldingDatesResponse,
    PortfolioHistoryResponse,
    PortfolioResponse,
)
from app.services import portfolio

router = APIRouter(prefix="/api/v1/funds", tags=["Fund Portfolio"])

_SIBLING_NOTE = (
    "All plans of a fund share one portfolio: when this scheme has no disclosure of its own, "
    "the sibling plan's disclosure is used (see `portfolio_scheme_code`)."
)


@router.get(
    "/{scheme_code}/portfolio",
    response_model=PortfolioResponse,
    summary="Portfolio composition: allocation, market cap, sectors vs benchmark, credit, "
            "maturity, valuation, style box",
    description=_SIBLING_NOTE + " Sector, market-cap, rating and valuation data depend on "
                "holdings tags and the security reference data; check `*_coverage_pct`.",
    responses=NOT_FOUND,
)
def get_portfolio(
    scheme_code: SchemeCode,
    as_of: date | None = Query(None, description="Snapshot on/before this date"),
) -> PortfolioResponse:
    def load() -> PortfolioResponse:
        data = portfolio.build_portfolio(scheme_code, as_of)
        if data is None:
            raise not_found(f"No portfolio data for scheme {scheme_code}")
        return PortfolioResponse(**data)

    return cached_model(cache_key("portfolio", scheme_code, as_of), PortfolioResponse, load)


@router.get(
    "/{scheme_code}/portfolio/history",
    response_model=PortfolioHistoryResponse,
    summary="Monthly portfolio statistics: allocation drift, concentration, style, "
            "duration/YTM, turnover",
    description=_SIBLING_NOTE,
)
def get_portfolio_history(scheme_code: SchemeCode) -> PortfolioHistoryResponse:
    return cached_model(
        cache_key("portfolio-history", scheme_code),
        PortfolioHistoryResponse,
        lambda: PortfolioHistoryResponse(**portfolio.build_portfolio_history(scheme_code)),
        should_cache=lambda r: bool(r.points),
    )


@router.get(
    "/{scheme_code}/holdings/dates",
    response_model=HoldingDatesResponse,
    summary="Available holdings disclosure dates (newest first)",
    description=_SIBLING_NOTE,
)
def get_holding_dates(scheme_code: SchemeCode) -> HoldingDatesResponse:
    return cached_model(
        cache_key("holding-dates", scheme_code),
        HoldingDatesResponse,
        lambda: HoldingDatesResponse(**portfolio.build_holding_dates(scheme_code)),
        should_cache=lambda r: bool(r.as_of_dates),
    )


@router.get(
    "/{scheme_code}/attribution",
    response_model=AttributionResponse,
    summary="Monthly Brinson-Fachler sector attribution vs benchmark (equity sleeve), linked "
            "over the period, with top and bottom contributors",
    description="Needs benchmark constituents, security sectors and prices (reference "
                "imports). Periods with < 70% priced coverage are skipped. `cumulative` links "
                "the monthly effects (Carino) against this plan's NAV return; it is null when "
                "a month is missing in the run.",
)
def get_attribution(
    scheme_code: SchemeCode,
    months: int = Query(12, ge=1, le=120, description="Most recent months to return"),
) -> AttributionResponse:
    return cached_model(
        cache_key("attribution", scheme_code, months),
        AttributionResponse,
        lambda: AttributionResponse(**portfolio.build_attribution(scheme_code, months)),
        should_cache=lambda r: bool(r.periods),
    )


@router.get(
    "/{scheme_code}/factor-exposure",
    response_model=FactorExposureResponse,
    summary="Factor betas (market, size, value, momentum...) from trailing regressions",
    description="Needs imported factor return series; factors present in the data are used.",
)
def get_factor_exposure(
    scheme_code: SchemeCode,
    months: int = Query(36, ge=1, le=240, description="History points to return"),
) -> FactorExposureResponse:
    return cached_model(
        cache_key("factors", scheme_code, months),
        FactorExposureResponse,
        lambda: FactorExposureResponse(**portfolio.build_factor_exposure(scheme_code, months)),
        should_cache=lambda r: r.latest is not None,
    )
