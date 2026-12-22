"""Category-wide views: the period returns table, stress tests and industry AUM."""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any

from app.repositories import benchmark_repo, category_repo, industry_repo
from app.services.analytics import STRESS_WINDOWS
from app.services.series import as_points, value_on_or_before

PERIOD_ORDER = ("1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y")
_LONG_PERIODS = {"2Y", "3Y", "5Y", "7Y", "10Y"}  # annualized (CAGR)


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _median(values: list[float]) -> float | None:
    return round(median(values), 4) if values else None


def period_return(
    points: list[tuple[date, float]], start: date, end: date, annualize: bool
) -> float | None:
    """Return between the values on/before ``start`` and ``end`` (within 7 days), in %."""
    v0, v1 = value_on_or_before(points, start), value_on_or_before(points, end)
    if not v0 or v1 is None:
        return None
    ratio = v1 / v0
    if not annualize:
        return (ratio - 1.0) * 100.0
    years = (end - start).days / 365.25
    return (ratio ** (1.0 / years) - 1.0) * 100.0 if years > 0 and ratio > 0 else None


def _category_benchmark(
    sebi_category: str, plan_type: str, since: date | None
) -> tuple[int | None, list[tuple[date, float]]]:
    bench_id = category_repo.get_category_benchmark_id(sebi_category, plan_type)
    if bench_id is None or since is None:
        return bench_id, []
    rows = benchmark_repo.get_benchmark_points(
        bench_id, "MAX", start_date=since - timedelta(days=10)  # value on/before the start
    )
    return bench_id, as_points(rows, "price_date", "close_value")


def build_category_returns(sebi_category: str, plan_type: str) -> dict[str, Any]:
    rows = category_repo.get_period_ranks(sebi_category, plan_type)
    by_period: dict[str, list[dict[str, Any]]] = defaultdict(list)
    funds: dict[int, dict[str, Any]] = {}
    for r in rows:
        by_period[r["period"]].append(r)
        fund = funds.setdefault(r["scheme_code"], {
            "scheme_code": r["scheme_code"], "scheme_name": r["scheme_name"],
            "amc_name": r["amc_name"], "cells": []})
        fund["cells"].append(r)
    for fund in funds.values():
        fund["cells"].sort(key=lambda c: PERIOD_ORDER.index(c["period"]))

    earliest = min((r["start_date"] for r in rows), default=None)
    bench_id, bench = _category_benchmark(sebi_category, plan_type, earliest)
    periods = []
    for period in PERIOD_ORDER:
        cells = by_period.get(period)
        if not cells:
            continue
        start, end = cells[0]["start_date"], cells[0]["end_date"]
        periods.append({
            "period": period,
            "start_date": start,
            "end_date": end,
            "median_pct": _median([float(c["return_pct"]) for c in cells]),
            "benchmark_id": bench_id,
            "benchmark_return_pct": _round(
                period_return(bench, start, end, period in _LONG_PERIODS)
            ) if bench else None,
        })
    return {
        "sebi_category": sebi_category,
        "plan_type": plan_type,
        "as_of_date": rows[0]["end_date"] if rows else None,
        "periods": periods,
        "funds": list(funds.values()),
    }


def category_stress(sebi_category: str, plan_type: str) -> list[dict[str, Any]]:
    """Every fund's return in each market stress window (same windows as /analytics)."""
    schemes = category_repo.get_category_schemes(sebi_category, plan_type)
    codes = [s["scheme_code"] for s in schemes]
    names = {s["scheme_code"]: s["scheme_name"] for s in schemes}
    _bench_id, bench = _category_benchmark(
        sebi_category, plan_type, min(w[1] for w in STRESS_WINDOWS)
    )
    scenarios = []
    for name, start, end in STRESS_WINDOWS:
        start_navs = category_repo.get_navs_on_or_before(codes, start)
        end_navs = category_repo.get_navs_on_or_before(codes, end)
        funds = [
            {"scheme_code": code, "scheme_name": names[code],
             "return_pct": round((end_navs[code] / nav0 - 1.0) * 100.0, 2)}
            for code, nav0 in start_navs.items() if code in end_navs
        ]
        funds.sort(key=lambda f: f["return_pct"], reverse=True)
        bench_ret = period_return(bench, start, end, annualize=False) if bench else None
        scenarios.append({
            "name": name,
            "start_date": start,
            "end_date": end,
            "median_pct": _round(_median([f["return_pct"] for f in funds]), 2),
            "benchmark_return_pct": _round(bench_ret, 2),
            "funds": funds,
        })
    return scenarios


def build_industry_aum(
    group_by: str, sebi_category: str | None, amc_name: str | None, quarters: int
) -> dict[str, Any]:
    rows = industry_repo.get_industry_rows(sebi_category, amc_name, quarters)
    key = "sebi_category" if group_by == "category" else "amc_name"
    totals: dict[date, float] = defaultdict(float)
    groups: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        aaum = float(r["aaum_cr"])
        totals[r["period_end"]] += aaum
        point = groups[r[key]].setdefault(r["period_end"], {
            "aaum_cr": 0.0, "net_flow_est_cr": None, "market_change_cr": None, "covered": 0.0})
        point["aaum_cr"] += aaum
        point["covered"] += float(r["flow_covered_aaum_cr"])
        for col in ("net_flow_est_cr", "market_change_cr"):
            if r[col] is not None:
                point[col] = (point[col] or 0.0) + float(r[col])

    out_groups = []
    for name, by_period in groups.items():
        points = []
        for period_end in sorted(by_period):
            p = by_period[period_end]
            total = totals[period_end]
            points.append({
                "period_end": period_end,
                "aaum_cr": round(p["aaum_cr"], 2),
                "share_pct": round(100.0 * p["aaum_cr"] / total, 4) if total else None,
                "net_flow_est_cr": _round(p["net_flow_est_cr"], 2),
                "market_change_cr": _round(p["market_change_cr"], 2),
                "flow_coverage_pct": (
                    round(100.0 * p["covered"] / p["aaum_cr"], 2) if p["aaum_cr"] else None
                ),
            })
        out_groups.append({"name": name, "points": points})
    out_groups.sort(key=lambda g: -(g["points"][-1]["aaum_cr"] if g["points"] else 0.0))
    return {
        "group_by": group_by,
        "sebi_category": sebi_category,
        "amc_name": amc_name,
        "as_of_date": max(totals) if totals else None,
        "groups": out_groups,
    }
