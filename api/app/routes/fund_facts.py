from datetime import date

from fastapi import APIRouter

from app.core.cache import cache_key
from app.repositories import performance_repo
from app.routes.common import NOT_FOUND, SchemeCode, cached_model, not_found
from app.schemas.facts import (
    AumHistoryResponse,
    FactsHistoryResponse,
    FundProfileResponse,
    ManagersResponse,
)
from app.services import fund_facts

router = APIRouter(prefix="/api/v1/funds", tags=["Fund Facts"])


@router.get(
    "/{scheme_code}/facts/history",
    response_model=FactsHistoryResponse,
    summary="Monthly AUM, TER, flows and turnover",
    description="`ter_pct` is filled monthly from AMFI's TER disclosure (`ter_source`). "
                "Month-end AUM and reported flows come from imports. `net_flow_est_cr` "
                "estimates flows from AUM change net of NAV return when reported flows are "
                "unavailable. Quarterly AMFI AUM is served by `/aum-history`.",
)
def facts_history(scheme_code: SchemeCode) -> FactsHistoryResponse:
    return cached_model(
        cache_key("facts-history", scheme_code),
        FactsHistoryResponse,
        lambda: FactsHistoryResponse(**fund_facts.build_facts_history(scheme_code)),
        should_cache=lambda r: bool(r.points),
    )


@router.get(
    "/{scheme_code}/aum-history",
    response_model=AumHistoryResponse,
    summary="Quarterly average AUM and estimated net flows (AMFI)",
    description="AMFI scheme-wise average AUM per calendar quarter since Apr-Jun 2010, for "
                "this plan and for the whole fund (all plans and options). Net flows are "
                "estimated from the AUM change net of the average-NAV move; AMFI does not "
                "publish scheme-level flows.",
    responses=NOT_FOUND,
)
def aum_history(scheme_code: SchemeCode) -> AumHistoryResponse:
    def load() -> AumHistoryResponse:
        ctx = performance_repo.get_fund_context(scheme_code)
        if ctx is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return AumHistoryResponse(**fund_facts.build_aum_history(ctx))

    return cached_model(
        cache_key("aum-history", scheme_code), AumHistoryResponse, load,
        should_cache=lambda r: bool(r.points),
    )


@router.get(
    "/{scheme_code}/managers",
    response_model=ManagersResponse,
    summary="Fund managers, tenure, changes and other funds they manage",
    responses=NOT_FOUND,
)
def managers(scheme_code: SchemeCode) -> ManagersResponse:
    def load() -> ManagersResponse:
        ctx = performance_repo.get_fund_context(scheme_code)
        if ctx is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return ManagersResponse(**fund_facts.build_managers(ctx, date.today()))

    return cached_model(
        cache_key("managers", scheme_code), ManagersResponse, load,
        should_cache=lambda r: bool(r.managers),
    )


@router.get(
    "/{scheme_code}/profile",
    response_model=FundProfileResponse,
    summary="Scheme profile: costs, exit load, tax rules, lock-in, minimums, documents, AMC",
    responses=NOT_FOUND,
)
def profile(scheme_code: SchemeCode) -> FundProfileResponse:
    def load() -> FundProfileResponse:
        data = fund_facts.build_profile(scheme_code)
        if data is None:
            raise not_found(f"Scheme {scheme_code} not found")
        return FundProfileResponse(**data)

    return cached_model(cache_key("profile", scheme_code), FundProfileResponse, load)
