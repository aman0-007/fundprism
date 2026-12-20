from datetime import date

from fastapi import APIRouter, HTTPException, Query

from app.core.cache import cache_get, cache_set
from app.repositories import tools_repo
from app.schemas.tools import BacktestPoint, BacktestResponse, OverlapResponse, OverlapStock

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
        for dt, cf in cashflows:
            years = (dt - t0).days / 365.25
            denom = (1.0 + rate) ** years
            npv += cf / denom
            if years != 0:
                d_npv -= years * cf / (denom * (1.0 + rate))
        if abs(d_npv) < 1e-12:
            break
        new_rate = rate - npv / d_npv
        if abs(new_rate - rate) < 1e-6:
            return round(new_rate * 100.0, 2)
        rate = max(new_rate, -0.99)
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

    rows = tools_repo.get_portfolio_overlap(scheme_a, scheme_b)
    stocks = [OverlapStock(**r) for r in rows]
    total_overlap = round(sum(s.overlap_pct for s in stocks), 2)

    resp = OverlapResponse(
        scheme_a=scheme_a,
        scheme_b=scheme_b,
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
        total_invested=round(total_invested, 2),
        current_value=final_val,
        absolute_return_pct=abs_return,
        xirr_pct=xirr,
        series=series,
    )