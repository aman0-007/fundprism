"""Portfolio views assembled from holdings statistics, factsheet facts and benchmark data."""

from datetime import date
from typing import Any

from app.repositories import fund_repo, performance_repo, portfolio_repo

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
        "sectors": _sectors(breakdowns.get("sector") or {}, bench_sectors["weights"]),
        "sector_coverage_pct": stats["sector_coverage_pct"],
        "benchmark_sector_as_of": bench_sectors["as_of_date"],
        "credit_ratings": _weights(breakdowns.get("credit_rating")),
        "maturity_profile": _weights(breakdowns.get("maturity")),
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
        },
        "style_box": {"style_size": stats["style_size"], "style_value": stats["style_value"]},
        "turnover_est_monthly_pct": stats["turnover_est_pct"],
        "turnover_reported_pct": facts.get("turnover_pct"),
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
                **{k: v for k, v in s.items() if k != "turnover_est_pct"},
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


def build_attribution(scheme_code: int, limit: int) -> dict[str, Any]:
    portfolio_code = portfolio_repo.resolve_portfolio_scheme(scheme_code)
    rows = portfolio_repo.get_attribution(portfolio_code, limit) if portfolio_code else []
    rows.sort(key=lambda r: r["period_end"])
    cumulative = {
        key: round(sum(float(r[key] or 0.0) for r in rows), 4)
        for key in ("allocation_pct", "selection_pct", "interaction_pct")
    } if rows else {}
    return {
        "scheme_code": scheme_code,
        "portfolio_scheme_code": portfolio_code,
        "as_of_date": rows[-1]["period_end"] if rows else None,
        "periods": rows,
        "cumulative": cumulative,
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
