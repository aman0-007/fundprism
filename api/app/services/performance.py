"""Fund vs benchmark vs category comparisons and peer views."""

from datetime import date, timedelta
from statistics import median
from typing import Any

from app.repositories import benchmark_repo, fund_repo, performance_repo
from app.repositories.common import effective_period
from app.services.series import as_points, dated_values, value_on_or_before, weekly_sample

ROLLING_WINDOWS = (1, 3, 5)
_MAX_DAILY_POINTS = 1500
_BENCHMARK_ALIGN_LAG = timedelta(days=10)  # benchmark level on/before the fund's first NAV


def _growth_of_10000(
    fund: list[tuple[date, float]], bench: list[tuple[date, float]]
) -> list[dict[str, Any]]:
    if not fund:
        return []
    sampled = fund if len(fund) <= _MAX_DAILY_POINTS else weekly_sample(fund)
    base_fund = fund[0][1]
    base_bench = value_on_or_before(bench, fund[0][0]) if bench else None
    out = []
    for d, nav in sampled:
        bench_val = value_on_or_before(bench, d) if base_bench else None
        out.append(
            {
                "date": d,
                "fund_value": round(10000.0 * nav / base_fund, 2),
                "benchmark_value": (
                    round(10000.0 * bench_val / base_bench, 2)
                    if base_bench and bench_val is not None
                    else None
                ),
            }
        )
    return out


def _calendar_comparison(
    fund_cal: list[dict[str, Any]],
    bench_cal: list[dict[str, Any]],
    category_stats: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    bench_by_year = {r["year"]: r["return_pct"] for r in bench_cal}
    median_by_year = {r["period_end"].year: r["median_pct"] for r in category_stats}
    return [
        {
            "year": r["year"],
            "fund_pct": r["return_pct"],
            "benchmark_pct": bench_by_year.get(r["year"]),
            "category_median_pct": None if r.get("is_ytd") else median_by_year.get(r["year"]),
            "is_ytd": bool(r.get("is_ytd")),
        }
        for r in fund_cal
    ]


def _monthly_excess(
    fund_months: list[dict[str, Any]], bench_months: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    bench = {(r["year"], r["month"]): r["return_pct"] for r in bench_months}
    out = []
    for r in fund_months:
        b = bench.get((r["year"], r["month"]))
        out.append(
            {
                "year": r["year"],
                "month": r["month"],
                "fund_pct": r["return_pct"],
                "benchmark_pct": b,
                "excess_pct": round(r["return_pct"] - b, 4) if b is not None else None,
            }
        )
    return out


def build_benchmark_comparison(
    scheme_code: int,
    period: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any] | None:
    ctx = performance_repo.get_fund_context(scheme_code)
    if ctx is None:
        return None
    nav_rows = fund_repo.get_nav_history(scheme_code, period, start_date, end_date)
    fund_points = as_points(nav_rows, "nav_date", "nav")

    bench_id = ctx["benchmark_id"]
    benchmark = benchmark_repo.get_benchmark_meta(bench_id) if bench_id else None
    bench_points: list[tuple[date, float]] = []
    bench_charts: dict[str, Any] = {}
    if benchmark and fund_points:
        bench_rows = benchmark_repo.get_benchmark_points(
            bench_id, "MAX", start_date=fund_points[0][0] - _BENCHMARK_ALIGN_LAG, end_date=end_date
        )
        bench_points = as_points(bench_rows, "price_date", "close_value")
        bench_charts = benchmark_repo.get_benchmark_chart_series(bench_id)

    fund_charts = performance_repo.get_fund_series(
        scheme_code,
        ("calendar_returns", "monthly_heatmap", *(f"rolling_{n}y" for n in ROLLING_WINDOWS)),
    )
    stats: list[dict[str, Any]] = []
    if ctx["sebi_category"]:
        stats = performance_repo.get_category_stats(
            ctx["sebi_category"],
            ctx["plan_type"],
            ("CAL_YEAR", *(f"TRAILING_{n}Y" for n in ROLLING_WINDOWS)),
        )

    rolling = {}
    for n in ROLLING_WINDOWS:
        key = f"rolling_{n}y"
        rolling[f"{n}Y"] = {
            "fund": dated_values(fund_charts.get(key), "rolling_cagr"),
            "benchmark": dated_values(bench_charts.get(key), "rolling_cagr"),
            "category_median": [
                {"date": s["period_end"], "value": s["median_pct"]}
                for s in stats
                if s["metric"] == f"TRAILING_{n}Y" and s["median_pct"] is not None
            ],
        }

    return {
        "scheme_code": scheme_code,
        "sebi_category": ctx["sebi_category"],
        "plan_type": ctx["plan_type"],
        "benchmark": benchmark,
        "period": effective_period(period, start_date, end_date),
        "start_date": fund_points[0][0] if fund_points else None,
        "as_of_date": fund_points[-1][0] if fund_points else None,
        "growth_of_10000": _growth_of_10000(fund_points, bench_points),
        "calendar_returns": _calendar_comparison(
            fund_charts.get("calendar_returns") or [],
            bench_charts.get("calendar_returns") or [],
            [s for s in stats if s["metric"] == "CAL_YEAR"],
        ),
        "monthly_excess": _monthly_excess(
            fund_charts.get("monthly_heatmap") or [], bench_charts.get("monthly_returns") or []
        ),
        "rolling": rolling,
    }


def build_rolling_risk(scheme_code: int) -> dict[str, Any] | None:
    ctx = performance_repo.get_fund_context(scheme_code)
    if ctx is None:
        return None
    keys = ("rolling_sharpe_3y", "rolling_alpha_3y", "rolling_beta_3y",
            "rolling_tracking_error_1y", "rolling_volatility_3y")
    series = performance_repo.get_fund_series(scheme_code, keys)
    snapshot = performance_repo.get_metrics_snapshot(scheme_code) or {}
    bench_id = snapshot.get("benchmark_id") or ctx["benchmark_id"]
    bench_series = benchmark_repo.get_benchmark_chart_series(bench_id) if bench_id else {}
    last_dates = [s[-1]["date"] for k in keys if (s := series.get(k))]
    return {
        "scheme_code": scheme_code,
        "benchmark": benchmark_repo.get_benchmark_meta(bench_id) if bench_id else None,
        "as_of_date": max(last_dates) if last_dates else None,
        "updated_at": series.get("updated_at"),
        "risk_free_rate_pct": snapshot.get("risk_free_rate_pct"),
        **{k: series.get(k) or [] for k in keys},
        **{f"benchmark_{k}": bench_series.get(k) or []
           for k in ("rolling_volatility_1y", "rolling_volatility_3y", "rolling_sharpe_3y")},
    }


def peer_comparison(
    scheme_code: int, category_rows: list[dict[str, Any]], limit: int
) -> dict[str, Any]:
    """
    Medians and ``peer_count`` over the whole category; ``limit`` only trims the ``peers``
    list (the scheme itself is always kept).
    """
    medians: dict[str, float | None] = {}
    for col in performance_repo.PEER_MEDIAN_COLUMNS:
        values = [float(p[col]) for p in category_rows if p[col] is not None]
        medians[col] = round(median(values), 4) if values else None
    peers = [p for p in category_rows if p["rn"] <= limit or p["scheme_code"] == scheme_code]
    return {
        "as_of_date": max((p["as_of_date"] for p in category_rows if p["as_of_date"]),
                          default=None),
        "peer_count": len(category_rows),
        "category_median": medians,
        "peers": [{**p, "is_self": p["scheme_code"] == scheme_code} for p in peers],
    }


def build_peer_comparison(scheme_code: int, limit: int) -> dict[str, Any] | None:
    ctx = performance_repo.get_fund_context(scheme_code)
    if ctx is None:
        return None
    rows: list[dict[str, Any]] = []
    if ctx["sebi_category"]:
        rows = performance_repo.get_category_peer_metrics(ctx["sebi_category"], ctx["plan_type"])
    return {
        "scheme_code": scheme_code,
        "sebi_category": ctx["sebi_category"],
        "plan_type": ctx["plan_type"],
        **peer_comparison(scheme_code, rows, limit),
    }


def build_peer_rank_history(scheme_code: int, metric: str) -> dict[str, Any] | None:
    ctx = performance_repo.get_fund_context(scheme_code)
    if ctx is None:
        return None
    rows = performance_repo.get_peer_rank_history(scheme_code, (metric, "CAL_YEAR"))
    points = [r for r in rows if r["metric"] == metric]
    calendar = [r for r in rows if r["metric"] == "CAL_YEAR"]
    return {
        "scheme_code": scheme_code,
        "sebi_category": ctx["sebi_category"],
        "plan_type": ctx["plan_type"],
        "metric": metric,
        "as_of_date": points[-1]["period_end"] if points else None,
        "points": points,
        "calendar_years": calendar,
    }
