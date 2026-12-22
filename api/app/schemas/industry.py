from datetime import date

from pydantic import BaseModel, Field


class IndustryAumPoint(BaseModel):
    period_end: date
    aaum_cr: float = Field(description="Average AUM in the quarter, INR crore")
    share_pct: float | None = Field(
        None, description="Share of all assets matching the filters in this quarter, %"
    )
    net_flow_est_cr: float | None = Field(
        None,
        description="Estimated net flow, INR crore: sum over plans of AAUM_q - AAUM_q-1 x "
                    "(avg NAV_q / avg NAV_q-1), as in /funds/{c}/aum-history",
    )
    market_change_cr: float | None = Field(
        None, description="Part of the AUM change explained by NAV moves, INR crore"
    )
    flow_coverage_pct: float | None = Field(
        None, description="Share of this group's assets with NAV data for the flow estimate, %"
    )


class IndustryAumGroup(BaseModel):
    name: str
    points: list[IndustryAumPoint] = []


class IndustryAumResponse(BaseModel):
    group_by: str = Field(description="category or amc")
    sebi_category: str | None = None
    amc_name: str | None = None
    as_of_date: date | None = Field(None, description="End of the latest AMFI quarter")
    source: str = "AMFI scheme-wise average AUM (quarterly), computed by the worker"
    groups: list[IndustryAumGroup] = []
