from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.core.cache import cache_key
from app.repositories import benchmark_repo, portfolio_repo, tools_repo
from app.repositories.common import LONG_PERIOD_PATTERN, effective_period, window_start
from app.routes.common import EndDate, StartDate, cached_model, check_range
from app.schemas.tools import (
    BacktestPoint,
    BacktestResponse,
    CorrelationResponse,
    OverlapMatrixResponse,
    OverlapResponse,
    OverlapStock,
)
from app.services.analytics import compute_correlation_matrix

router = APIRouter(prefix="/api/v1/tools", tags=["Investor Tools"])


def _compute_xirr(cashflows: list[tuple[date, float]]) -> float | None:
    """Pure-Python Newton-Raphson XIRR solver. Returns annualized %."""
    if len(cashflows) < 2:
        return None
    t0 = cashflows[0][0]
    rate = 0.12
    for _ in range(100):
        npv = 0.0
        d_npv = 0.0
        try:
            for dt, cf in cashflows:
                years = (dt - t0).days / 365.25
                denom = (1.0 + rate) ** years
                npv += cf / denom
                if years != 0:
                    d_npv -= years * cf / (denom * (1.0 + rate))
        except OverflowError:
            return None
        if abs(d_npv) < 1e-12:
            break
        new_rate = rate - npv / d_npv
        if abs(new_rate - rate) < 1e-6:
            return round(new_rate * 100.0, 2)
        rate = min(max(new_rate, -0.99), 10.0)
    return None


def _parse_codes(raw: str, name: str, low: int, high: int) -> list[int]:
    try:
        codes = [int(part.strip()) for part in raw.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=f"{name} must be comma-separated integers"
        ) from exc
    unique = list(dict.fromkeys(codes))
    if not low <= len(unique) <= high:
        raise HTTPException(
            status_code=400, detail=f"Provide between {low} and {high} unique {name}"
        )
    return unique


def simulate_investment(rows: list[dict], mode: str, amount: float) -> dict:
    """
    Units bought on the first NAV (LUMPSUM) or on the first NAV of each month (SIP), valued
    on the last NAV. The series always ends with a point on the valuation date.
    """
    cashflows: list[tuple[date, float]] = []
    series: list[BacktestPoint] = []
    units = 0.0
    total_invested = 0.0

    if mode == "LUMPSUM":
        units = amount / float(rows[0]["nav"])
        total_invested = amount
        cashflows.append((rows[0]["nav_date"], -amount))
        for idx, r in enumerate(rows):
            if idx % 5 == 0:
                series.append(BacktestPoint(date=r["nav_date"],
                                            invested=round(total_invested, 2),
                                            value=round(units * float(r["nav"]), 2)))
    else:
        seen_months: set[tuple[int, int]] = set()
        for r in rows:
            dt: date = r["nav_date"]
            nav = float(r["nav"])
            if (dt.year, dt.month) in seen_months:
                continue
            seen_months.add((dt.year, dt.month))
            units += amount / nav
            total_invested += amount
            cashflows.append((dt, -amount))
            series.append(BacktestPoint(date=dt, invested=round(total_invested, 2),
                                        value=round(units * nav, 2)))

    final_date = rows[-1]["nav_date"]
    final_val = round(units * float(rows[-1]["nav"]), 2)
    if not series or series[-1].date != final_date:
        series.append(BacktestPoint(date=final_date, invested=round(total_invested, 2),
                                    value=final_val))
    cashflows.append((final_date, final_val))
    return {
        "total_invested": round(total_invested, 2),
        "current_value": final_val,
        "absolute_return_pct": round(((final_val / total_invested) - 1.0) * 100.0, 2),
        "xirr_pct": _compute_xirr(cashflows),
        "series": series,
    }


@router.get(
    "/overlap",
    response_model=OverlapResponse,
    summary="Common holdings and overlap % of two funds (latest disclosures)",
    description=(
        "Overlap = sum over common holdings of min(weight_a, weight_b). By default only equity "
        "securities are compared; cash, TREPS and other non-ISIN lines are excluded. A plan "
        "without its own disclosure uses its sibling plan's portfolio."
    ),
)
def portfolio_overlap(
    scheme_a: int = Query(..., description="AMFI scheme code"),
    scheme_b: int = Query(..., description="AMFI scheme code"),
    include_non_equity: bool = Query(
        False, description="Also compare debt/other securities and cash lines"
    ),
) -> OverlapResponse:
    if scheme_a == scheme_b:
        raise HTTPException(status_code=400, detail="Provide two different scheme codes")
    return cached_model(
        cache_key("overlap", scheme_a, scheme_b, include_non_equity),
        OverlapResponse,
        lambda: _overlap(scheme_a, scheme_b, include_non_equity),
    )


def _overlap(scheme_a: int, scheme_b: int, include_non_equity: bool) -> OverlapResponse:
    fund_a = tools_repo.get_fund_basic(scheme_a)
    fund_b = tools_repo.get_fund_basic(scheme_b)
    if not fund_a or not fund_b:
        missing_funds = [str(c) for c, f in ((scheme_a, fund_a), (scheme_b, fund_b)) if not f]
        raise HTTPException(
            status_code=404,
            detail=f"Scheme(s) not found: {', '.join(missing_funds)}",
        )

    # All plans of a fund share one portfolio: use the sibling plan's disclosure if needed.
    port_a = portfolio_repo.resolve_portfolio_scheme(scheme_a)
    port_b = portfolio_repo.resolve_portfolio_scheme(scheme_b)
    as_of_a = tools_repo.get_holdings_as_of(port_a) if port_a else None
    as_of_b = tools_repo.get_holdings_as_of(port_b) if port_b else None
    if as_of_a is None or as_of_b is None:
        no_holdings = [str(c) for c, d in ((scheme_a, as_of_a), (scheme_b, as_of_b)) if d is None]
        raise HTTPException(
            status_code=404,
            detail=f"Holdings unavailable for scheme(s): {', '.join(no_holdings)}",
        )

    rows = tools_repo.get_portfolio_overlap(port_a, port_b, include_non_equity)
    stocks = [OverlapStock(**r) for r in rows]
    total_overlap = round(sum(s.overlap_pct for s in stocks), 2)

    return OverlapResponse(
        scheme_a=scheme_a,
        scheme_b=scheme_b,
        as_of_date_a=as_of_a,
        as_of_date_b=as_of_b,
        total_overlap_pct=total_overlap,
        holdings_count_a=tools_repo.count_compared_holdings(port_a, include_non_equity),
        holdings_count_b=tools_repo.count_compared_holdings(port_b, include_non_equity),
        common_stocks_count=len(stocks),
        common_stocks=stocks,
    )


@router.get(
    "/overlap-matrix",
    response_model=OverlapMatrixResponse,
    summary="Pairwise equity overlap % for 2-10 funds (latest disclosures)",
    description="A plan without its own disclosure uses its sibling plan's portfolio.",
)
def overlap_matrix(
    scheme_codes: str = Query(..., description="Comma-separated AMFI scheme codes (2 to 10)"),
) -> OverlapMatrixResponse:
    codes = _parse_codes(scheme_codes, "scheme_codes", 2, 10)

    def load() -> OverlapMatrixResponse:
        # All plans of a fund share one portfolio: use the sibling plan's disclosure if needed.
        portfolio_of = {c: portfolio_repo.resolve_portfolio_scheme(c) for c in codes}
        by_portfolio = tools_repo.get_latest_equity_weights(
            sorted({p for p in portfolio_of.values() if p is not None})
        )
        holdings = {c: by_portfolio.get(p, {}) for c, p in portfolio_of.items() if p}
        n = len(codes)
        matrix: list[list[float | None]] = [[None] * n for _ in range(n)]
        counts = [[0] * n for _ in range(n)]
        for i, a in enumerate(codes):
            wa = holdings.get(a, {}).get("weights")
            for j, b in enumerate(codes):
                wb = holdings.get(b, {}).get("weights")
                if wa is None or wb is None:
                    continue
                common = wa.keys() & wb.keys()
                counts[i][j] = len(common)
                matrix[i][j] = round(sum(min(wa[k], wb[k]) for k in common), 2)
        return OverlapMatrixResponse(
            scheme_codes=codes,
            as_of_dates=[holdings.get(c, {}).get("as_of_date") for c in codes],
            matrix=matrix,
            common_counts=counts,
        )

    return cached_model(
        cache_key("overlap-matrix", ",".join(map(str, codes))),  # order matters
        OverlapMatrixResponse,
        load,
        should_cache=lambda r: any(d is not None for d in r.as_of_dates),
    )


@router.get(
    "/backtest",
    response_model=BacktestResponse,
    summary="SIP or lump-sum backtest with XIRR (Growth plans only)",
)
def backtest(
    scheme_code: int = Query(..., description="AMFI scheme code"),
    mode: str = Query("SIP", pattern="^(SIP|LUMPSUM)$", description="SIP (monthly) or LUMPSUM"),
    amount: float = Query(10000.0, gt=0, description="INR per instalment / lump sum"),
    start_date: date = Query(..., description="First investment date"),
    end_date: date | None = Query(None, description="Valuation date (default: latest NAV)"),
) -> BacktestResponse:
    fund = tools_repo.get_fund_basic(scheme_code)
    if not fund:
        raise HTTPException(status_code=404, detail=f"Scheme {scheme_code} not found")
    if fund["option_type"] != "GROWTH":
        raise HTTPException(
            status_code=400,
            detail="Backtest supports Growth plans only; IDCW/Bonus NAVs exclude distributions",
        )

    effective_end = end_date or date.today()
    rows = tools_repo.get_nav_range(scheme_code, start_date, effective_end)
    if len(rows) < 2:
        raise HTTPException(
            status_code=404,
            detail=f"Insufficient NAV data for scheme {scheme_code} in selected range",
        )

    result = simulate_investment(rows, mode, amount)
    final_date = rows[-1]["nav_date"]
    return BacktestResponse(
        scheme_code=scheme_code,
        mode=mode,
        start_date=rows[0]["nav_date"],
        end_date=final_date,
        as_of_date=final_date,
        **result,
    )


@router.get(
    "/correlation",
    response_model=CorrelationResponse,
    summary="Correlation matrix of daily returns for funds and (optionally) benchmarks",
    description=(
        "Rows/columns are the scheme codes followed by the benchmark codes (see `labels`). "
        "Pairs with fewer than 60 common observations are null."
    ),
)
def correlation(
    scheme_codes: str = Query(..., description="Comma-separated AMFI scheme codes (2 to 10)"),
    period: str = Query("3Y", pattern=LONG_PERIOD_PATTERN, description="1Y, 3Y, 5Y or MAX"),
    benchmark_ids: str | None = Query(
        None, description="Optional comma-separated benchmark ids (up to 5)"
    ),
    start_date: StartDate = None,
    end_date: EndDate = None,
) -> CorrelationResponse:
    check_range(start_date, end_date)
    codes = _parse_codes(scheme_codes, "scheme_codes", 2, 10)
    bench_ids = _parse_codes(benchmark_ids, "benchmark_ids", 1, 5) if benchmark_ids else []

    def load() -> CorrelationResponse:
        series_map = tools_repo.get_nav_series_batch(codes, period, start_date, end_date)
        fund_dates = [pts[-1][0] for pts in series_map.values() if pts]
        latest = max(fund_dates) if fund_dates else None
        start = window_start(latest, period, start_date)
        bench_codes: dict[int, str] = {}
        for b in bench_ids:
            meta = benchmark_repo.get_benchmark_meta(b)
            if meta is None:
                raise HTTPException(status_code=404, detail=f"Benchmark {b} not found")
            bench_codes[b] = meta["code"]
        bench_series = tools_repo.get_benchmark_series_batch(bench_ids, start, end_date)
        keys: list[object] = [*codes, *(("B", b) for b in bench_ids)]
        combined: dict[object, list] = {**series_map, **{("B", b): v
                                                         for b, v in bench_series.items()}}
        matrix, observations = compute_correlation_matrix(keys, combined)
        all_dates = [pts[-1][0] for pts in combined.values() if pts]
        return CorrelationResponse(
            scheme_codes=codes,
            period=effective_period(period, start_date, end_date),
            matrix=matrix,
            observations=observations,
            benchmark_ids=bench_ids,
            labels=[str(c) for c in codes] + [bench_codes[b] for b in bench_ids],
            start_date=min((pts[0][0] for pts in combined.values() if pts), default=None),
            end_date=max(all_dates) if all_dates else None,
            as_of_date=max(all_dates) if all_dates else None,
        )

    return cached_model(
        cache_key(
            "corr", ",".join(map(str, codes)), period,  # rows follow the requested order
            ",".join(map(str, bench_ids)), start_date, end_date,
        ),
        CorrelationResponse,
        load,
        should_cache=lambda r: r.as_of_date is not None,
    )
