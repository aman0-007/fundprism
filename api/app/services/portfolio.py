"""Portfolio views assembled from holdings statistics, factsheet facts and benchmark data."""

import math
from datetime import date
from typing import Any

from app.repositories import benchmark_repo, fund_repo, performance_repo, portfolio_repo
from app.services.bonds import (
    holding_modified_duration,
    is_sovereign,
    maturity_bucket,
    rating_bucket,
)
from app.services.series import as_points, value_on_or_before

_TOP_ISSUERS = 15


def _weights(mapping: dict[str, float] | None, limit: int | None = None) -> list[dict[str, Any]]:
    items = sorted((mapping or {}).items(), key=lambda kv: kv[1], reverse=True)
    return [{"label": k, "weight_pct": v} for k, v in items[:limit]]


UNCLASSIFIED = "UNCLASSIFIED"


def _sectors(
    fund_weights: dict[str, float], bench_weights: dict[str, float]
) -> list[dict[str, Any]]:
    """
    Fund sector weights (% of NAV) against benchmark weights. Securities without a sector are
    shown as UNCLASSIFIED with no benchmark/active weight: comparing two unknown buckets is
    meaningless.
    """
    bench = {k: v for k, v in bench_weights.items() if k != UNCLASSIFIED}
    sectors = sorted(set(fund_weights) | set(bench),
                     key=lambda s: (s == UNCLASSIFIED, -fund_weights.get(s, 0.0)))
    out = []
    for sector in sectors:
        fw = fund_weights.get(sector, 0.0)
        comparable = bool(bench) and sector != UNCLASSIFIED
        bw = bench.get(sector, 0.0) if comparable else None
        out.append(
            {
                "sector": sector,
                "fund_weight_pct": round(fw, 4),
                "benchmark_weight_pct": round(bw, 4) if bw is not None else None,
                "active_weight_pct": round(fw - bw, 4) if bw is not None else None,
            }
        )
    return out


def build_holdings(scheme_code: int, as_of: date | None = None) -> list[dict[str, Any]]:
    """Holdings of the scheme's portfolio with benchmark weights and modified duration."""
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    if portfolio_code is None:
        return []
    bench_id = (performance_repo.get_fund_context(scheme_code) or {}).get("benchmark_id")
    out = []
    for r in fund_repo.get_latest_holdings(portfolio_code, as_of, bench_id):
        weight = float(r["weight_pct"])
        bench_w = None
        if r["bench_loaded"] and r["asset_class"] == "EQUITY":
            bench_w = float(r["bench_weight_pct"] or 0.0)
        out.append({
            **{k: v for k, v in r.items() if k != "instrument_type"},
            "benchmark_weight_pct": _round(bench_w),
            "active_weight_pct": _round(weight - bench_w) if bench_w is not None else None,
            "modified_duration_yrs": holding_modified_duration(
                r["isin"], _float(r["coupon_pct"]), r["maturity_date"], _float(r["ytm_pct"]),
                r["as_of_date"], r["instrument_type"],
            ),
        })
    return out


def _float(value: Any) -> float | None:
    return float(value) if value is not None else None


def _facts_schemes(scheme_code: int, portfolio_code: int) -> list[int]:
    return [scheme_code] if scheme_code == portfolio_code else [scheme_code, portfolio_code]


def build_portfolio(scheme_code: int, as_of: date | None = None) -> dict[str, Any] | None:
    """None when the scheme has no disclosed (or computed) portfolio."""
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    if portfolio_code is None:
        return None
    stats = portfolio_repo.get_portfolio_stats(portfolio_code, as_of)
    if stats is None:
        return None
    snapshot = stats["as_of_date"]
    breakdowns = stats["breakdowns"] or {}
    facts = portfolio_repo.get_facts_near(_facts_schemes(scheme_code, portfolio_code), snapshot)
    facts = facts or {}

    ctx = performance_repo.get_fund_context(scheme_code) or {}
    bench_id = ctx.get("benchmark_id")
    bench_sectors = {"as_of_date": None, "weights": {}}
    bench_val: dict[str, Any] = {}
    if bench_id:
        bench_sectors = portfolio_repo.get_benchmark_sector_weights(bench_id, snapshot)
        bench_val = portfolio_repo.get_benchmark_valuation(bench_id, snapshot) or {}

    cap = breakdowns.get("market_cap") or {}
    constituents = (
        portfolio_repo.get_benchmark_constituent_details(bench_id, snapshot) if bench_id else []
    )
    category_val = portfolio_repo.get_category_median_valuation(scheme_code) or {}
    factsheet_debt = any(
        facts.get(k) is not None for k in ("ytm_pct", "modified_duration_yrs", "avg_maturity_yrs")
    )
    factsheet_val = facts.get("portfolio_pe") is not None
    return {
        "scheme_code": scheme_code,
        "portfolio_scheme_code": portfolio_code,
        "as_of_date": snapshot,
        "is_complete": stats["is_complete"],
        "weight_sum_pct": stats["weight_sum_pct"],
        "n_holdings": stats["n_holdings"],
        "n_equity_holdings": stats["n_equity_holdings"],
        "top10_pct": stats["top10_pct"],
        "asset_allocation": {
            k: stats[k] for k in ("equity_pct", "debt_pct", "cash_pct", "other_pct")
        },
        "market_cap": {
            "large_cap_pct": stats["large_cap_pct"],
            "mid_cap_pct": stats["mid_cap_pct"],
            "small_cap_pct": stats["small_cap_pct"],
            "unclassified_pct": cap.get("UNCLASSIFIED"),
        },
        "benchmark_market_cap": _benchmark_market_cap(constituents),
        "active_share_pct": _active_share(
            portfolio_repo.get_equity_weights(portfolio_code, snapshot), constituents
        ),
        "sectors": _sectors(breakdowns.get("sector") or {}, bench_sectors["weights"]),
        "sector_coverage_pct": stats["sector_coverage_pct"],
        "benchmark_sector_as_of": bench_sectors["as_of_date"],
        "credit_ratings": _weights(breakdowns.get("credit_rating")),
        "maturity_profile": _weights(breakdowns.get("maturity")),
        **_benchmark_debt_profile(constituents, snapshot),
        "issuers": _weights(breakdowns.get("issuer"), _TOP_ISSUERS),
        "debt_metrics": {
            "ytm_pct": facts.get("ytm_pct") if factsheet_debt else stats["ytm_pct"],
            "modified_duration_yrs": facts.get("modified_duration_yrs"),
            "macaulay_duration_yrs": facts.get("macaulay_duration_yrs"),
            "avg_maturity_yrs": (
                facts.get("avg_maturity_yrs") if factsheet_debt else stats["avg_maturity_yrs"]
            ),
            "source": "FACTSHEET" if factsheet_debt else (
                "HOLDINGS" if stats["ytm_pct"] or stats["avg_maturity_yrs"] else None
            ),
            # Bond index constituents carry no yields yet: nothing to compute from.
            "benchmark_modified_duration_yrs": None,
            "benchmark_ytm_pct": None,
        },
        "valuation": {
            "portfolio_pe": facts["portfolio_pe"] if factsheet_val else stats["portfolio_pe"],
            "portfolio_pb": facts.get("portfolio_pb") if factsheet_val else stats["portfolio_pb"],
            "benchmark_pe": _round(bench_val.get("pe")),
            "benchmark_pb": _round(bench_val.get("pb")),
            "source": "FACTSHEET" if factsheet_val else (
                "HOLDINGS" if stats["portfolio_pe"] else None
            ),
            "coverage_pct": breakdowns.get("valuation_coverage_pct") or {},
            "category_median_pe": _round(category_val.get("pe")),
            "category_median_pb": _round(category_val.get("pb")),
        },
        "style_box": {
            "style_size": stats["style_size"],
            "style_value": stats["style_value"],
            "weights": _style_cells(breakdowns, stats["equity_pct"]),
        },
        "turnover_est_monthly_pct": stats["turnover_est_pct"],
        "turnover_reported_pct": facts.get("turnover_pct"),
    }


_SIZES = ("LARGE", "MID", "SMALL")
_STYLES = ("VALUE", "BLEND", "GROWTH")


def _style_cells(breakdowns: dict[str, Any], equity_pct: Any) -> list[dict[str, Any]]:
    """9-box weights: fund cells as % of its equity, benchmark cells as % of the index."""
    fund = breakdowns.get("style") or {}
    bench = breakdowns.get("benchmark_style") or {}
    equity = float(equity_pct or 0.0)
    if not fund or equity <= 0:
        return []
    return [
        {
            "style_size": size,
            "style_value": style,
            "fund_weight_pct": round(100.0 * fund.get(f"{size}|{style}", 0.0) / equity, 4),
            "benchmark_weight_pct": (
                round(bench.get(f"{size}|{style}", 0.0), 4) if bench else None
            ),
        }
        for size in _SIZES
        for style in _STYLES
    ]


def style_mix(breakdowns: dict[str, Any] | None, equity_pct: Any) -> dict[str, float | None]:
    """VALUE / BLEND / GROWTH shares of the equity sleeve (null without style data)."""
    fund = (breakdowns or {}).get("style") or {}
    equity = float(equity_pct or 0.0)
    if not fund or equity <= 0:
        return {"value_pct": None, "blend_pct": None, "growth_pct": None}
    return {
        f"{style.lower()}_pct": round(
            100.0 * sum(w for k, w in fund.items() if k.endswith(f"|{style}")) / equity, 4
        )
        for style in _STYLES
    }


def _active_share(fund: dict[str, float], constituents: list[dict[str, Any]]) -> float | None:
    """0.5 x sum |w_fund - w_bench| with the fund's equity and the index both scaled to 100."""
    bench = {c["isin"]: float(c["weight_pct"]) for c in constituents}
    fund_total, bench_total = sum(fund.values()), sum(bench.values())
    if fund_total <= 0 or bench_total <= 0:
        return None
    keys = fund.keys() | bench.keys()
    diff = sum(abs(100.0 * fund.get(k, 0.0) / fund_total - 100.0 * bench.get(k, 0.0) / bench_total)
               for k in keys)
    return round(0.5 * diff, 2)


def _benchmark_market_cap(constituents: list[dict[str, Any]]) -> dict[str, Any] | None:
    total = sum(float(c["weight_pct"]) for c in constituents)
    if total <= 0:
        return None
    split = {"LARGE": 0.0, "MID": 0.0, "SMALL": 0.0, UNCLASSIFIED: 0.0}
    for c in constituents:
        key = c["market_cap_class"] if c["market_cap_class"] in split else UNCLASSIFIED
        split[key] += float(c["weight_pct"])
    return {
        "large_cap_pct": round(100.0 * split["LARGE"] / total, 4),
        "mid_cap_pct": round(100.0 * split["MID"] / total, 4),
        "small_cap_pct": round(100.0 * split["SMALL"] / total, 4),
        "unclassified_pct": round(100.0 * split[UNCLASSIFIED] / total, 4),
    }


def _benchmark_debt_profile(
    constituents: list[dict[str, Any]], as_of: date
) -> dict[str, list[dict[str, Any]]]:
    """Rating and maturity split of a bond index's constituents (% of the index)."""
    debt = [c for c in constituents
            if is_sovereign(c["isin"]) or c["credit_rating"] or c["maturity_date"]]
    total = sum(float(c["weight_pct"]) for c in constituents)
    ratings: dict[str, float] = {}
    maturities: dict[str, float] = {}
    for c in debt:
        w = 100.0 * float(c["weight_pct"]) / total
        r = rating_bucket(c["credit_rating"], c["isin"])
        ratings[r] = ratings.get(r, 0.0) + w
        m = maturity_bucket(as_of, c["maturity_date"])
        maturities[m] = maturities.get(m, 0.0) + w
    return {
        "benchmark_credit_ratings": _weights({k: round(v, 4) for k, v in ratings.items()}),
        "benchmark_maturity_profile": _weights({k: round(v, 4) for k, v in maturities.items()}),
    }


def _round(value: Any, digits: int = 4) -> float | None:
    return round(float(value), digits) if value is not None else None


def build_portfolio_history(scheme_code: int) -> dict[str, Any]:
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    stats = portfolio_repo.get_portfolio_stats_history(portfolio_code) if portfolio_code else []
    facts_rows = portfolio_repo.get_facts_history(scheme_code)
    if not facts_rows and portfolio_code and portfolio_code != scheme_code:
        facts_rows = portfolio_repo.get_facts_history(portfolio_code)
    facts_by_month = {(f["as_of_date"].year, f["as_of_date"].month): f for f in facts_rows}

    points = []
    for s in stats:
        f = facts_by_month.get((s["as_of_date"].year, s["as_of_date"].month), {})
        points.append(
            {
                **{k: v for k, v in s.items() if k not in ("turnover_est_pct", "breakdowns")},
                **style_mix(s["breakdowns"], s["equity_pct"]),
                "turnover_est_monthly_pct": s["turnover_est_pct"],
                "turnover_reported_pct": f.get("turnover_pct"),
                "modified_duration_yrs": f.get("modified_duration_yrs"),
                "macaulay_duration_yrs": f.get("macaulay_duration_yrs"),
                "ytm_pct": f.get("ytm_pct") if f.get("ytm_pct") is not None else s["ytm_pct"],
                "avg_maturity_yrs": (
                    f.get("avg_maturity_yrs")
                    if f.get("avg_maturity_yrs") is not None
                    else s["avg_maturity_yrs"]
                ),
            }
        )
    return {
        "scheme_code": scheme_code,
        "portfolio_scheme_code": portfolio_code,
        "as_of_date": points[-1]["as_of_date"] if points else None,
        "points": points,
    }


def build_holding_dates(scheme_code: int) -> dict[str, Any]:
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    return {
        "scheme_code": scheme_code,
        "portfolio_scheme_code": portfolio_code,
        "as_of_dates": fund_repo.list_holding_dates(portfolio_code) if portfolio_code else [],
    }


_EFFECTS = ("allocation_pct", "selection_pct", "interaction_pct")


def _carino_k(r: float, b: float) -> float:
    """Carino log-linking coefficient for returns given as fractions."""
    if abs(r - b) < 1e-12:
        return 1.0 / (1.0 + r)
    return (math.log1p(r) - math.log1p(b)) / (r - b)


def link_attribution(periods: list[dict[str, Any]]) -> dict[str, float] | None:
    """
    Carino-linked effects. Each period needs ``nav_return_pct`` (this plan's NAV return),
    ``bench_series_return_pct`` (the benchmark's own index series over the same dates) and
    the three effects, all in %. The per-period residual (``other``) is linked with the same
    factors, so the four linked parts add up to the compounded NAV return minus the
    compounded benchmark return.
    """
    if not periods:
        return None
    nav = bench = 1.0
    for p in periods:
        nav *= 1.0 + p["nav_return_pct"] / 100.0
        bench *= 1.0 + p["bench_series_return_pct"] / 100.0
    r_total, b_total = nav - 1.0, bench - 1.0
    k_total = _carino_k(r_total, b_total)
    linked = dict.fromkeys(_EFFECTS, 0.0)
    for p in periods:
        r, b = p["nav_return_pct"] / 100.0, p["bench_series_return_pct"] / 100.0
        weight = _carino_k(r, b) / k_total
        for key in _EFFECTS:
            linked[key] += float(p[key] or 0.0) / 100.0 * weight
    gap = r_total - b_total
    return {
        "fund_nav_return_pct": round(r_total * 100.0, 4),
        "benchmark_return_pct": round(b_total * 100.0, 4),
        **{k: round(v * 100.0, 4) for k, v in linked.items()},
        "other_pct": round((gap - sum(linked.values())) * 100.0, 4),
    }


def _point_return(points: list[tuple[date, float]], start: date, end: date) -> float | None:
    """Return (%) between the values on/before ``start`` and ``end`` (within 7 days)."""
    v0, v1 = value_on_or_before(points, start), value_on_or_before(points, end)
    if not v0 or v1 is None:
        return None
    return (v1 / v0 - 1.0) * 100.0


def is_unbroken(periods: list[dict[str, Any]]) -> bool:
    """Each period starts where the previous one ended (no missing month)."""
    return all(cur["period_start"] == prev["period_end"]
               for prev, cur in zip(periods, periods[1:], strict=False))


def top_contributors(periods: list[dict[str, Any]], n: int = 5) -> dict[str, list]:
    """Top and bottom ``n`` holdings by summed monthly contribution over ``periods``."""
    agg: dict[str, dict[str, Any]] = {}
    for p in periods:
        for s in p.get("by_security") or []:
            row = agg.setdefault(s["isin"], {"isin": s["isin"], "security_name": None,
                                             "sector": None, "contribution_pct": 0.0,
                                             "weight_sum": 0.0, "months_held": 0})
            row["security_name"] = s.get("security_name") or row["security_name"]
            row["sector"] = s.get("sector") or row["sector"]
            row["contribution_pct"] += float(s["contribution_pct"])
            row["weight_sum"] += float(s["weight_pct"])
            row["months_held"] += 1
    items = [
        {
            "isin": r["isin"], "security_name": r["security_name"], "sector": r["sector"],
            "contribution_pct": round(r["contribution_pct"], 4),
            "average_weight_pct": round(r["weight_sum"] / r["months_held"], 4),
            "months_held": r["months_held"],
        }
        for r in agg.values()
    ]
    items.sort(key=lambda r: r["contribution_pct"], reverse=True)
    top = items[:n]
    bottom = sorted(items[n:], key=lambda r: r["contribution_pct"])[:n]
    return {"top": top, "bottom": bottom}


def build_attribution(scheme_code: int, limit: int) -> dict[str, Any]:
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    rows = portfolio_repo.get_attribution(portfolio_code, limit) if portfolio_code else []
    rows.sort(key=lambda r: r["period_end"])
    cumulative = None
    if rows and is_unbroken(rows):
        nav = as_points(fund_repo.get_nav_history(scheme_code, "MAX"), "nav_date", "nav")
        bench_series: dict[int, list[tuple[date, float]]] = {}
        linked_rows = []
        for r in rows:
            bid = r["benchmark_id"]
            if bid not in bench_series:
                bench_series[bid] = as_points(benchmark_repo.get_benchmark_points(bid, "MAX"),
                                              "price_date", "close_value")
            nav_ret = _point_return(nav, r["period_start"], r["period_end"])
            bench_ret = _point_return(bench_series[bid], r["period_start"], r["period_end"])
            if nav_ret is None or bench_ret is None:
                linked_rows = []
                break
            linked_rows.append({**r, "nav_return_pct": nav_ret,
                                "bench_series_return_pct": bench_ret})
        cumulative = link_attribution(linked_rows)
    return {
        "scheme_code": scheme_code,
        "portfolio_scheme_code": portfolio_code,
        "as_of_date": rows[-1]["period_end"] if rows else None,
        "periods": [{k: v for k, v in r.items() if k != "by_security"} for r in rows],
        "cumulative": cumulative,
        "contributors": top_contributors(rows),
    }


def build_factor_exposure(scheme_code: int, limit: int) -> dict[str, Any]:
    rows = portfolio_repo.get_factor_exposures(scheme_code, limit)
    rows.sort(key=lambda r: r["as_of_date"])
    return {
        "scheme_code": scheme_code,
        "as_of_date": rows[-1]["as_of_date"] if rows else None,
        "factor_sources": portfolio_repo.get_factor_sources() if rows else {},
        "latest": rows[-1] if rows else None,
        "history": rows,
    }
