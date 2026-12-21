from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.core.cache import cache_get, cache_set
from app.repositories import tools_repo
from app.schemas.tools import (
    BacktestPoint,
    BacktestResponse,
    CorrelationResponse,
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


@router.get("/overlap", response_model=OverlapResponse)
def portfolio_overlap(
    scheme_a: int = Query(...),
    scheme_b: int = Query(...),
) -> OverlapResponse:
    if scheme_a == scheme_b:
        raise HTTPException(status_code=400, detail="Provide two different scheme codes")

    cache_key = f"fundprism:overlap:{scheme_a}:{scheme_b}"
    cached = cache_get(cache_key)
    if cached is not None:
        return OverlapResponse(**cached)

    fund_a = tools_repo.get_fund_basic(scheme_a)
    fund_b = tools_repo.get_fund_basic(scheme_b)
    if not fund_a or not fund_b:
        missing_funds = [str(c) for c, f in ((scheme_a, fund_a), (scheme_b, fund_b)) if not f]
        raise HTTPException(
            status_code=404,
            detail=f"Scheme(s) not found: {', '.join(missing_funds)}",
        )

    as_of_a = tools_repo.get_holdings_as_of(scheme_a)
    as_of_b = tools_repo.get_holdings_as_of(scheme_b)
    if as_of_a is None or as_of_b is None:
        no_holdings = [str(c) for c, d in ((scheme_a, as_of_a), (scheme_b, as_of_b)) if d is None]
        raise HTTPException(
            status_code=404,
            detail=(
                f"Holdings unavailable for scheme(s): {', '.join(no_holdings)} "
                "(currently synced for Direct Growth schemes only)"
            ),
        )

    rows = tools_repo.get_portfolio_overlap(scheme_a, scheme_b)
    stocks = [OverlapStock(**r) for r in rows]
    total_overlap = round(sum(s.overlap_pct for s in stocks), 2)

    resp = OverlapResponse(
        scheme_a=scheme_a,
        scheme_b=scheme_b,
        as_of_date_a=as_of_a,
        as_of_date_b=as_of_b,
        total_overlap_pct=total_overlap,
        common_stocks_count=len(stocks),
        common_stocks=stocks,
    )
    cache_set(cache_key, resp.model_dump(mode="json"))
    return resp


@router.get("/backtest", response_model=BacktestResponse)
def backtest(
    scheme_code: int = Query(...),
    mode: str = Query("SIP", pattern="^(SIP|LUMPSUM)$"),
    amount: float = Query(10000.0, gt=0),
    start_date: date = Query(...),
    end_date: date | None = None,
) -> BacktestResponse:
    fund = tools_repo.get_fund_basic(scheme_code)
    if not fund:
        raise HTTPException(status_code=404, detail=f"Scheme {scheme_code} not found")
    if fund["option_type"] == "IDCW":
        raise HTTPException(
            status_code=400,
            detail="Backtest supports Growth plans only; IDCW NAVs exclude dividend payouts",
        )

    effective_end = end_date or date.today()
    rows = tools_repo.get_nav_range(scheme_code, start_date, effective_end)
    if len(rows) < 2:
        raise HTTPException(
            status_code=404,
            detail=f"Insufficient NAV data for scheme {scheme_code} in selected range",
        )

    cashflows: list[tuple[date, float]] = []
    series: list[BacktestPoint] = []
    units = 0.0
    total_invested = 0.0

    if mode == "LUMPSUM":
        first_nav = float(rows[0]["nav"])
        units = amount / first_nav
        total_invested = amount
        cashflows.append((rows[0]["nav_date"], -amount))
        for idx, r in enumerate(rows):
            if idx % 5 == 0 or idx == len(rows) - 1:
                series.append(
                    BacktestPoint(
                        nav_date=r["nav_date"],
                        invested=round(total_invested, 2),
                        value=round(units * float(r["nav"]), 2),
                    )
                )
    else:
        seen_months: set[tuple[int, int]] = set()
        for r in rows:
            dt: date = r["nav_date"]
            nav = float(r["nav"])
            ym = (dt.year, dt.month)
            if ym not in seen_months:
                seen_months.add(ym)
                units += amount / nav
                total_invested += amount
                cashflows.append((dt, -amount))
                series.append(
                    BacktestPoint(
                        nav_date=dt,
                        invested=round(total_invested, 2),
                        value=round(units * nav, 2),
                    )
                )

    final_date = rows[-1]["nav_date"]
    final_val = round(units * float(rows[-1]["nav"]), 2)
    cashflows.append((final_date, final_val))

    abs_return = round(((final_val / total_invested) - 1.0) * 100.0, 2)
    xirr = _compute_xirr(cashflows)

    return BacktestResponse(
        scheme_code=scheme_code,
        mode=mode,
        start_date=rows[0]["nav_date"],
        end_date=final_date,
        as_of_date=final_date,
        total_invested=round(total_invested, 2),
        current_value=final_val,
        absolute_return_pct=abs_return,
        xirr_pct=xirr,
        series=series,
    )


@router.get("/correlation", response_model=CorrelationResponse)
def correlation(
    scheme_codes: str = Query(..., description="Comma-separated AMFI scheme codes (2 to 10)"),
    period: str = Query("3Y", pattern="^(1Y|3Y|5Y|MAX)$"),
) -> CorrelationResponse:
    try:
        raw_codes = [int(part.strip()) for part in scheme_codes.split(",") if part.strip()]
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="scheme_codes must be comma-separated integers"
        ) from exc

    codes = list(dict.fromkeys(raw_codes))
    if len(codes) < 2 or len(codes) > 10:
        raise HTTPException(
            status_code=400,
            detail="Provide between 2 and 10 unique scheme codes",
        )

    cache_key = f"fundprism:corr:{','.join(str(c) for c in sorted(codes))}:{period}"
    cached = cache_get(cache_key)
    if cached is not None:
        return CorrelationResponse(**cached)

    series_map = tools_repo.get_nav_series_batch(codes, period=period)
    matrix, observations = compute_correlation_matrix(codes, series_map)
    resp = CorrelationResponse(
        scheme_codes=codes,
        period=period,
        matrix=matrix,
        observations=observations,
    )
    if any(series_map.values()):
        cache_set(cache_key, resp.model_dump(mode="json"))
    return resp