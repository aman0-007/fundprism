"""Fund facts: AUM/flows history, managers, profile (costs, tax, investor fit, AMC)."""

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from app.repositories import benchmark_repo, facts_repo, fund_repo, portfolio_repo
from app.services.series import as_points, value_on_or_before
from app.services.tax_rules import tax_rules_for

_DAYS_PER_YEAR = 365.25


def build_facts_history(scheme_code: int) -> dict[str, Any]:
    medians = facts_repo.get_category_median_ter(scheme_code)
    points = [
        {**r, "category_median_ter_pct": medians.get((r["as_of_date"].year,
                                                      r["as_of_date"].month))}
        for r in portfolio_repo.get_facts_history(scheme_code)
    ]
    return {
        "scheme_code": scheme_code,
        "as_of_date": points[-1]["as_of_date"] if points else None,
        "points": points,
    }


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _nav_growth(
    code: int, start: date, prev_start: date, avg_navs: dict[tuple[int, date], float]
) -> float | None:
    now, before = avg_navs.get((code, start)), avg_navs.get((code, prev_start))
    return now / before if now and before else None


def _quarter_growths(
    rows: dict[int, dict[str, Any]],
    prev_rows: dict[int, dict[str, Any]],
    avg_navs: dict[tuple[int, date], float],
) -> dict[int, tuple[float, bool]]:
    """
    {scheme_code: (average-NAV growth, borrowed)} for plans present in both quarters. A plan
    without its own NAVs borrows a sibling's growth (same option type first): plans of one
    fund hold the same portfolio and differ only by expense ratio and distributions.
    """
    own = {
        code: g for code, row in rows.items() if code in prev_rows
        if (g := _nav_growth(code, row["period_start"], prev_rows[code]["period_start"],
                             avg_navs)) is not None
    }
    out: dict[int, tuple[float, bool]] = {code: (g, False) for code, g in own.items()}
    for code, row in rows.items():
        if code in own or code not in prev_rows or not own:
            continue
        same_option = [g for c, g in own.items()
                       if rows[c].get("option_type") == row.get("option_type")]
        out[code] = ((same_option or list(own.values()))[0], True)
    return out


def quarterly_aum_points(
    scheme_code: int,
    plan_rows: list[dict[str, Any]],
    avg_navs: dict[tuple[int, date], float],
) -> list[dict[str, Any]]:
    """
    Quarterly AUM series of one plan and of the whole fund (all plans and options), with a
    flow estimate per quarter:

        net_flow_est = AAUM_q - AAUM_q-1 x (avg NAV_q / avg NAV_q-1)
        market_change = AAUM_q-1 x (avg NAV_q / avg NAV_q-1 - 1)

    Averages are used on both sides because AMFI publishes the quarter's *average* AUM. The
    fund-level estimate sums the plans present in both quarters; ``nav_proxy_plans`` counts
    plans whose NAV growth was borrowed from a sibling plan.
    """
    by_period: dict[date, dict[int, dict[str, Any]]] = defaultdict(dict)
    for r in plan_rows:
        by_period[r["period_end"]][int(r["scheme_code"])] = r

    points: list[dict[str, Any]] = []
    prev_end: date | None = None
    prev_rows: dict[int, dict[str, Any]] = {}
    for period_end in sorted(by_period):
        rows = by_period[period_end]
        period_start = next(iter(rows.values()))["period_start"]
        consecutive = prev_end is not None and prev_end + timedelta(days=1) == period_start

        flows: dict[int, tuple[float, float]] = {}
        borrowed = 0
        if consecutive:
            for code, (growth, is_borrowed) in _quarter_growths(rows, prev_rows,
                                                                 avg_navs).items():
                prev_aum = float(prev_rows[code]["aaum_cr"])
                flows[code] = (float(rows[code]["aaum_cr"]) - prev_aum * growth,
                               prev_aum * (growth - 1.0))
                borrowed += is_borrowed

        own = rows.get(scheme_code)
        fund_total = sum(float(r["aaum_cr"]) for r in rows.values())
        prev_total = sum(float(r["aaum_cr"]) for r in prev_rows.values()) if consecutive else 0
        points.append({
            "period_start": period_start,
            "period_end": period_end,
            "aaum_cr": _round(float(own["aaum_cr"])) if own else None,
            "net_flow_est_cr": _round(flows[scheme_code][0]) if scheme_code in flows else None,
            "market_change_cr": _round(flows[scheme_code][1]) if scheme_code in flows else None,
            "fund_aaum_cr": _round(fund_total),
            "fund_net_flow_est_cr": (
                _round(sum(f[0] for f in flows.values())) if flows else None
            ),
            "fund_aaum_change_pct": (
                _round((fund_total / prev_total - 1.0) * 100.0) if prev_total else None
            ),
            "plans_reported": len(rows),
            "nav_proxy_plans": borrowed,
        })
        prev_end, prev_rows = period_end, rows
    return points


def build_aum_history(fund: dict[str, Any]) -> dict[str, Any]:
    rows = facts_repo.get_quarterly_aum(fund["parent_fund_id"])
    codes = sorted({int(r["scheme_code"]) for r in rows})
    navs = {(int(r["scheme_code"]), r["period_start"]): float(r["avg_nav"])
            for r in facts_repo.get_quarter_average_navs(codes)}
    points = quarterly_aum_points(fund["scheme_code"], rows, navs)
    return {
        "scheme_code": fund["scheme_code"],
        "parent_fund_id": fund["parent_fund_id"],
        "as_of_date": points[-1]["period_end"] if points else None,
        "source": rows[-1]["source"] if rows else None,
        "points": points,
    }


def build_amc_summary(amc_name: str) -> dict[str, Any] | None:
    """Objective AMC facts: size, rank, growth, share, peer-rank spread and average cost."""
    base = facts_repo.get_amc_summary(amc_name)
    if base is None:
        return None
    standing = facts_repo.get_amc_aum_standing(amc_name) or {}
    track = facts_repo.get_amc_track_record(amc_name) or {}
    costs = facts_repo.get_amc_average_ter(amc_name) or {}

    aaum = standing.get("aaum_cr")
    prev = standing.get("prev_year_aaum_cr")
    industry = standing.get("industry_aaum_cr")
    return {
        **base,
        "aaum_cr": _round(float(aaum)) if aaum is not None else None,
        "aaum_period_end": standing.get("period_end"),
        "aaum_rank": standing.get("aaum_rank"),
        "amc_count": standing.get("amc_count"),
        "industry_share_pct": (
            _round(float(aaum) / float(industry) * 100.0, 3) if aaum and industry else None
        ),
        "aaum_growth_1y_pct": (
            _round((float(aaum) / float(prev) - 1.0) * 100.0) if aaum and prev else None
        ),
        "ranked_funds_3y": track.get("ranked_funds") or 0,
        "top_half_3y_pct": track.get("top_half_pct"),
        "top_quartile_3y_pct": track.get("top_quartile_pct"),
        "peer_rank_period_end": track.get("period_end"),
        "avg_ter_direct_pct": costs.get("avg_ter_direct_pct"),
        "avg_ter_regular_pct": costs.get("avg_ter_regular_pct"),
    }


def _tenure_years(start: date, end: date | None, today: date) -> float:
    return round(((end or today) - start).days / _DAYS_PER_YEAR, 2)


def return_since(
    points: list[tuple[date, float]], start: date, end: date | None
) -> float | None:
    """
    Return (%) from the value on/before ``start`` to the value on/before ``end`` (latest when
    None), both within 7 days; CAGR when the span is over one year.
    """
    if not points:
        return None
    end = min(end or points[-1][0], points[-1][0])
    v0, v1 = value_on_or_before(points, start), value_on_or_before(points, end)
    if not v0 or v1 is None or end <= start:
        return None
    days = (end - start).days
    ratio = v1 / v0
    ret = ratio ** (_DAYS_PER_YEAR / days) - 1.0 if days > 365 else ratio - 1.0
    return round(ret * 100.0, 2)


def build_managers(fund: dict[str, Any], today: date) -> dict[str, Any]:
    rows = facts_repo.get_managers(fund["parent_fund_id"])
    nav: list[tuple[date, float]] = []
    bench: list[tuple[date, float]] = []
    if rows:
        nav = as_points(fund_repo.get_nav_history(fund["scheme_code"], "MAX"), "nav_date", "nav")
        if fund.get("benchmark_id"):
            bench = as_points(benchmark_repo.get_benchmark_points(fund["benchmark_id"], "MAX"),
                              "price_date", "close_value")
    managers = [
        {
            **r,
            "tenure_years": _tenure_years(r["start_date"], r["end_date"], today),
            "is_current": r["end_date"] is None or r["end_date"] >= today,
            "fund_return_since_start_pct": return_since(nav, r["start_date"], r["end_date"]),
            "benchmark_return_since_start_pct": return_since(bench, r["start_date"],
                                                             r["end_date"]),
        }
        for r in rows
    ]
    current = [m for m in managers if m["is_current"]]
    three_years_ago = date(today.year - 3, today.month, min(today.day, 28))
    changes = sum(1 for m in managers if m["start_date"] >= three_years_ago) + sum(
        1 for m in managers if m["end_date"] and three_years_ago <= m["end_date"] <= today
    )
    track: dict[str, list[dict[str, Any]]] = {}
    for r in facts_repo.get_other_funds_managed(
        [m["manager_name"] for m in current], fund["parent_fund_id"]
    ):
        track.setdefault(r["manager_name"], []).append(r)
    tenures = [m["tenure_years"] for m in current]
    return {
        "scheme_code": fund["scheme_code"],
        "parent_fund_id": fund["parent_fund_id"],
        "source": rows[0]["source"] if rows else None,
        "managers": managers,
        "current_avg_tenure_years": round(sum(tenures) / len(tenures), 2) if tenures else None,
        "longest_current_tenure_years": max(tenures) if tenures else None,
        "changes_last_3y": changes,
        "other_funds_managed": track,
    }


def build_profile(scheme_code: int) -> dict[str, Any] | None:
    p = facts_repo.get_profile(scheme_code)
    if p is None:
        return None
    costs_by_plan = {c["plan_type"]: c for c in facts_repo.get_plan_costs(p["parent_fund_id"])}
    own_costs = costs_by_plan.get(p["plan_type"], {})
    amc = build_amc_summary(p["amc_name"])
    launch_date = p["launch_date"] or p["first_nav_date"]
    return {
        "scheme_code": p["scheme_code"],
        "scheme_name": p["scheme_name"],
        "sebi_category": p["sebi_category"],
        "category_group": p["category_group"],
        "riskometer": p["riskometer"],
        "official_benchmark": p["official_benchmark"],
        "benchmark": (
            benchmark_repo.get_benchmark_meta(p["benchmark_id"]) if p["benchmark_id"] else None
        ),
        "benchmark_source": p["benchmark_source"],
        "launch_date": launch_date,
        "launch_date_source": (
            "PROFILE" if p["launch_date"] else ("FIRST_NAV" if launch_date else None)
        ),
        "merged_into_scheme_code": p["merged_into_scheme_code"],
        "is_active": p["is_active"],
        "tax": tax_rules_for(p["tax_treatment"]),
        "investor_fit": {
            "lock_in_years": p["lock_in_years"],
            "min_sip_amount": p["min_sip_amount"],
            "min_lumpsum_amount": p["min_lumpsum_amount"],
        },
        "costs": {
            "ter_pct": own_costs.get("ter_pct"),
            "ter_as_of_date": own_costs.get("ter_as_of_date"),
            "ter_source": own_costs.get("ter_source"),
            "ber_pct": p["ber_pct"],
            "ter_direct_pct": costs_by_plan.get("DIRECT", {}).get("ter_pct"),
            "ter_regular_pct": costs_by_plan.get("REGULAR", {}).get("ter_pct"),
            "exit_load_text": p["exit_load_text"],
            "exit_load_pct": p["exit_load_pct"],
            "exit_load_days": p["exit_load_days"],
            "turnover_pct": own_costs.get("turnover_pct"),
        },
        "sid_url": p["sid_url"],
        "kim_url": p["kim_url"],
        "amc": amc,
        "source": p["profile_source"],
    }
