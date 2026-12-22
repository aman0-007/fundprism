from datetime import date

from pydantic import BaseModel, Field

from app.schemas.benchmark import BenchmarkSummary


class FactsPoint(BaseModel):
    as_of_date: date
    aum_cr: float | None = Field(None, description="INR crore")
    ter_pct: float | None = None
    category_median_ter_pct: float | None = Field(
        None, description="Median TER of the category's Growth plans (same plan type), %"
    )
    net_flow_cr: float | None = Field(None, description="Reported net flow, INR crore")
    gross_inflow_cr: float | None = None
    gross_outflow_cr: float | None = None
    turnover_pct: float | None = None
    source: str | None = None
    ter_source: str | None = Field(
        None, description="Provenance of `ter_pct` (AMFI_TER, HOLDINGS_API or an import label)"
    )


class FactsHistoryResponse(BaseModel):
    scheme_code: int
    as_of_date: date | None = None
    points: list[FactsPoint] = []


class AumPoint(BaseModel):
    period_start: date
    period_end: date
    aaum_cr: float | None = Field(
        None, description="This plan's average AUM for the quarter, INR crore"
    )
    net_flow_est_cr: float | None = Field(
        None,
        description="Estimated net flow of this plan: AAUM_q - AAUM_q-1 x (avg NAV_q / "
                    "avg NAV_q-1), INR crore. An estimate, not a reported flow.",
    )
    market_change_cr: float | None = Field(
        None, description="Part of the AUM change explained by the NAV move, INR crore"
    )
    fund_aaum_cr: float | None = Field(
        None, description="Average AUM of the whole fund (all plans and options), INR crore"
    )
    fund_net_flow_est_cr: float | None = Field(
        None, description="Sum of the plan-level flow estimates, INR crore"
    )
    fund_aaum_change_pct: float | None = Field(
        None, description="Quarter-on-quarter change of the fund's average AUM, %"
    )
    plans_reported: int = Field(0, description="Plans/options with AAUM in this quarter")
    nav_proxy_plans: int = Field(
        0,
        description="Plans without their own NAV history whose flow used a sibling plan's "
                    "NAV growth (same portfolio; differs only by expenses and payouts)",
    )


class AumHistoryResponse(BaseModel):
    scheme_code: int
    parent_fund_id: str
    as_of_date: date | None = Field(None, description="End of the latest AMFI quarter")
    source: str | None = Field(None, description="AMFI_AAUM: AMFI scheme-wise average AUM")
    basis: str = Field(
        "QUARTERLY_AVERAGE",
        description="AMFI publishes the average AUM of each calendar quarter, per plan",
    )
    points: list[AumPoint] = []


class ManagerItem(BaseModel):
    manager_name: str
    role: str | None = None
    start_date: date
    end_date: date | None = None
    tenure_years: float
    is_current: bool
    fund_return_since_start_pct: float | None = Field(
        None, description="This plan's return since the manager started (CAGR if over 1 year)"
    )
    benchmark_return_since_start_pct: float | None = Field(
        None, description="Benchmark return over the same dates (CAGR if over 1 year)"
    )


class ManagedFund(BaseModel):
    scheme_code: int
    scheme_name: str
    sebi_category: str | None = None
    ret_3y: float | None = None
    ret_5y: float | None = None


class ManagersResponse(BaseModel):
    scheme_code: int
    parent_fund_id: str
    source: str | None = None
    managers: list[ManagerItem] = []
    current_avg_tenure_years: float | None = None
    longest_current_tenure_years: float | None = None
    changes_last_3y: int = Field(0, description="Manager additions + exits in the last 3 years")
    other_funds_managed: dict[str, list[ManagedFund]] = Field(
        default_factory=dict, description="Track record: other funds run by each current manager"
    )


class TaxRules(BaseModel):
    treatment: str | None = Field(
        None,
        description="EQUITY / DEBT_SLAB / HYBRID_NON_EQUITY / OVERSEAS_FOF / LISTED_NON_EQUITY; "
                    "null = depends on what the fund holds",
    )
    long_term_after_months: int | None = None
    ltcg_rate_pct: float | None = None
    stcg_rate_pct: float | None = Field(None, description="None = taxed at slab rate")
    ltcg_exemption_inr: float | None = None
    notes: str | None = None
    rules_effective_from: date | None = None


class InvestorFit(BaseModel):
    lock_in_years: float | None = None
    min_sip_amount: float | None = None
    min_lumpsum_amount: float | None = None


class Costs(BaseModel):
    ter_pct: float | None = Field(None, description="Latest total expense ratio of this plan, %")
    ter_as_of_date: date | None = Field(None, description="Month of the latest TER")
    ter_source: str | None = Field(None, description="Provenance of `ter_pct`")
    ber_pct: float | None = Field(
        None, description="Base expense ratio, % (AMFI; excludes brokerage, levies and GST)"
    )
    ter_direct_pct: float | None = None
    ter_regular_pct: float | None = None
    exit_load_text: str | None = None
    exit_load_pct: float | None = None
    exit_load_days: int | None = None
    turnover_pct: float | None = None


class AmcSummary(BaseModel):
    """Objective AMC facts. No composite "reputation" score is computed."""

    amc_name: str
    fund_count: int | None = None
    reported_aum_cr: float | None = Field(
        None, description="Sum of the latest AUM of the AMC's active schemes, INR crore"
    )
    schemes_with_aum: int | None = None
    oldest_nav_date: date | None = None
    aaum_cr: float | None = Field(
        None, description="AMC average AUM in the latest AMFI quarter, INR crore"
    )
    aaum_period_end: date | None = None
    aaum_rank: int | None = Field(None, description="Rank by average AUM (1 = largest)")
    amc_count: int | None = Field(None, description="AMCs ranked")
    industry_share_pct: float | None = Field(None, description="Share of industry AAUM, %")
    aaum_growth_1y_pct: float | None = Field(
        None, description="Change vs the same quarter a year earlier, %"
    )
    ranked_funds_3y: int = Field(
        0, description="Direct plans with a trailing-3Y category rank at the latest ranking"
    )
    top_half_3y_pct: float | None = Field(None, description="Share in quartiles 1-2, %")
    top_quartile_3y_pct: float | None = Field(None, description="Share in quartile 1, %")
    peer_rank_period_end: date | None = None
    avg_ter_direct_pct: float | None = Field(
        None, description="Average TER of active Direct Growth plans, %"
    )
    avg_ter_regular_pct: float | None = Field(
        None, description="Average TER of active Regular Growth plans, %"
    )


class FundProfileResponse(BaseModel):
    scheme_code: int
    scheme_name: str
    sebi_category: str | None = None
    category_group: str | None = None
    riskometer: str | None = None
    official_benchmark: str | None = Field(None, description="Benchmark named in the SID")
    benchmark: BenchmarkSummary | None = Field(None, description="Benchmark used for analytics")
    benchmark_source: str | None = None
    launch_date: date | None = None
    launch_date_source: str | None = Field(None, description="PROFILE or FIRST_NAV")
    merged_into_scheme_code: int | None = None
    is_active: bool
    tax: TaxRules
    investor_fit: InvestorFit
    costs: Costs
    sid_url: str | None = None
    kim_url: str | None = None
    amc: AmcSummary | None = None
    source: str | None = None
