from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class WeightItem(BaseModel):
    label: str
    weight_pct: float


class SectorWeight(BaseModel):
    sector: str
    fund_weight_pct: float
    benchmark_weight_pct: float | None = None
    active_weight_pct: float | None = None


class AssetAllocation(BaseModel):
    equity_pct: float | None = None
    debt_pct: float | None = None
    cash_pct: float | None = None
    other_pct: float | None = None


class MarketCapSplit(BaseModel):
    large_cap_pct: float | None = None
    mid_cap_pct: float | None = None
    small_cap_pct: float | None = None
    unclassified_pct: float | None = None


class DebtMetrics(BaseModel):
    ytm_pct: float | None = None
    modified_duration_yrs: float | None = None
    macaulay_duration_yrs: float | None = None
    avg_maturity_yrs: float | None = None
    source: str | None = Field(None, description="FACTSHEET or HOLDINGS (weighted from holdings)")
    benchmark_modified_duration_yrs: float | None = Field(
        None, description="Null until bond index constituents (with yields) are loaded"
    )
    benchmark_ytm_pct: float | None = Field(
        None, description="Null until bond index constituents (with yields) are loaded"
    )


class Valuation(BaseModel):
    portfolio_pe: float | None = None
    portfolio_pb: float | None = None
    benchmark_pe: float | None = None
    benchmark_pb: float | None = None
    source: str | None = None
    coverage_pct: dict[str, float | None] = {}
    category_median_pe: float | None = Field(
        None, description="Median portfolio P/E of the category's funds that have one"
    )
    category_median_pb: float | None = Field(
        None, description="Median portfolio P/B of the category's funds that have one"
    )


class StyleCell(BaseModel):
    style_size: str = Field(description="LARGE / MID / SMALL")
    style_value: str = Field(description="VALUE / BLEND / GROWTH")
    fund_weight_pct: float = Field(description="% of the fund's equity")
    benchmark_weight_pct: float | None = Field(None, description="% of the benchmark")


class StyleBox(BaseModel):
    style_size: str | None = Field(None, description="LARGE / MID / SMALL")
    style_value: str | None = Field(
        None, description="VALUE / BLEND / GROWTH vs market valuation"
    )
    weights: list[StyleCell] = Field(
        default_factory=list,
        description="9 cells (equity only). Each stock is classed by its market-cap class and "
                    "its own P/E and P/B against the market; cells add up to 100 when every "
                    "holding is classified. Empty without valuation data.",
    )


class PortfolioResponse(BaseModel):
    scheme_code: int
    portfolio_scheme_code: int = Field(
        description="Scheme whose disclosure is shown (sibling plan when this plan has none)"
    )
    as_of_date: date
    source: str = "Monthly portfolio disclosure (holdings API) + reference data"
    is_complete: bool = Field(description="Holding weights sum to 95-105 %")
    weight_sum_pct: float
    n_holdings: int
    n_equity_holdings: int
    top10_pct: float | None = None
    asset_allocation: AssetAllocation
    market_cap: MarketCapSplit
    benchmark_market_cap: MarketCapSplit | None = Field(
        None, description="Same split for the benchmark constituents"
    )
    active_share_pct: float | None = Field(
        None,
        description="Half the sum of absolute weight differences against the benchmark "
                    "(equity holdings rescaled to 100), %",
    )
    sectors: list[SectorWeight] = []
    sector_coverage_pct: float | None = None
    benchmark_sector_as_of: date | None = None
    credit_ratings: list[WeightItem] = []
    maturity_profile: list[WeightItem] = []
    benchmark_credit_ratings: list[WeightItem] = []
    benchmark_maturity_profile: list[WeightItem] = []
    issuers: list[WeightItem] = []
    debt_metrics: DebtMetrics
    valuation: Valuation
    style_box: StyleBox
    turnover_est_monthly_pct: float | None = Field(
        None, description="0.5 x sum(|weight change|) vs previous disclosure (approximation)"
    )
    turnover_reported_pct: float | None = Field(None, description="Factsheet turnover ratio")


class PortfolioHistoryPoint(BaseModel):
    as_of_date: date
    is_complete: bool | None = None
    equity_pct: float | None = None
    debt_pct: float | None = None
    cash_pct: float | None = None
    top10_pct: float | None = None
    n_equity_holdings: int | None = None
    large_cap_pct: float | None = None
    mid_cap_pct: float | None = None
    small_cap_pct: float | None = None
    style_size: str | None = None
    style_value: str | None = None
    value_pct: float | None = Field(None, description="% of equity in VALUE stocks")
    blend_pct: float | None = Field(None, description="% of equity in BLEND stocks")
    growth_pct: float | None = Field(None, description="% of equity in GROWTH stocks")
    portfolio_pe: float | None = None
    portfolio_pb: float | None = None
    ytm_pct: float | None = None
    avg_maturity_yrs: float | None = None
    modified_duration_yrs: float | None = None
    macaulay_duration_yrs: float | None = None
    turnover_est_monthly_pct: float | None = None
    turnover_reported_pct: float | None = None


class PortfolioHistoryResponse(BaseModel):
    scheme_code: int
    portfolio_scheme_code: int | None = None
    source: str = "Monthly portfolio disclosures + factsheet imports"
    as_of_date: date | None = None
    points: list[PortfolioHistoryPoint] = []


class HoldingDatesResponse(BaseModel):
    scheme_code: int
    portfolio_scheme_code: int | None = None
    as_of_dates: list[date] = []


class AttributionPeriod(BaseModel):
    period_start: date
    period_end: date
    benchmark_id: int
    fund_return_pct: float | None = None
    benchmark_return_pct: float | None = None
    allocation_pct: float | None = None
    selection_pct: float | None = None
    interaction_pct: float | None = None
    coverage_pct: float | None = None
    by_sector: list[dict[str, Any]] = []


class AttributionResponse(BaseModel):
    scheme_code: int
    portfolio_scheme_code: int | None = None
    method: str = "Brinson-Fachler, monthly, equity sleeve, price returns"
    as_of_date: date | None = None
    periods: list[AttributionPeriod] = []
    cumulative: dict[str, float] = Field(
        default_factory=dict, description="Arithmetic sum of effects over the returned periods"
    )


class FactorBeta(BaseModel):
    beta: float | None = None
    t_stat: float | None = None


class FactorExposurePoint(BaseModel):
    as_of_date: date
    window_months: int
    n_observations: int
    alpha_annual_pct: float | None = None
    r_squared: float | None = Field(None, description="Share of variance explained, 0 to 100")
    exposures: dict[str, FactorBeta] = Field(
        default_factory=dict, description="{factor: {beta, t_stat}}"
    )


class FactorExposureResponse(BaseModel):
    scheme_code: int
    method: str = "OLS of monthly excess returns on factor returns (trailing window)"
    as_of_date: date | None = None
    factor_sources: dict[str, str | None] = Field(
        default_factory=dict,
        description="Source per factor. DERIVED_INDEX_PROXY = long-short spread of index "
                    "returns (MKT_RF market-rf, SMB small-large, HML value-market, "
                    "WML momentum-market, QMJ quality-large, BAB low vol-large)",
    )
    latest: FactorExposurePoint | None = None
    history: list[FactorExposurePoint] = []
