import math
from bisect import bisect_right
from datetime import date, timedelta
from typing import Any

# Indian market stress windows. Direct plans start in Jan 2013, so the 2008 window is
# available only for Regular plans / benchmarks with pre-2013 history.
_STRESS_WINDOWS: tuple[tuple[str, date, date], ...] = (
    ("2008 Global Financial Crisis", date(2008, 1, 8), date(2009, 3, 9)),
    ("2018 IL&FS / Midcap Selloff", date(2018, 1, 29), date(2018, 10, 26)),
    ("COVID-19 Crash (2020)", date(2020, 1, 14), date(2020, 3, 23)),
    ("2022 Rate-Hike Correction", date(2021, 10, 18), date(2022, 6, 17)),
)


def _infer_periods_per_year(dates: list[date]) -> int:
    if len(dates) < 10:
        return 252
    span_days = (dates[-1] - dates[0]).days
    if span_days <= 0:
        return 252
    obs_per_year = len(dates) / (span_days / 365.25)
    return 365 if obs_per_year > 300 else 252


def _daily_returns(points: list[tuple[date, float]]) -> list[tuple[date, float]]:
    rets: list[tuple[date, float]] = []
    for i in range(1, len(points)):
        prev_val = points[i - 1][1]
        if prev_val > 0:
            rets.append((points[i][0], (points[i][1] / prev_val) - 1.0))
    return rets


def _monthly_returns(points: list[tuple[date, float]]) -> list[float]:
    month_end: dict[tuple[int, int], float] = {}
    for dt, val in points:
        month_end[(dt.year, dt.month)] = val
    keys = sorted(month_end)
    rets: list[float] = []
    for i in range(1, len(keys)):
        prev_val = month_end[keys[i - 1]]
        if prev_val > 0:
            rets.append((month_end[keys[i]] / prev_val) - 1.0)
    return rets


def _historical_var_cvar(returns: list[float], confidence: float) -> tuple[float, float]:
    sorted_r = sorted(returns)
    tail_idx = max(0, math.ceil((1.0 - confidence) * len(sorted_r)) - 1)
    tail = sorted_r[: tail_idx + 1]
    var_pct = round(sorted_r[tail_idx] * 100.0, 4)
    cvar_pct = round((sum(tail) / len(tail)) * 100.0, 4)
    return var_pct, cvar_pct


def _rolling_vol_1y(
    daily_rets: list[tuple[date, float]],
    periods_per_year: int,
) -> list[dict[str, Any]]:
    if len(daily_rets) < 120:
        return []

    sample_indices: list[int] = []
    last_week: tuple[int, int] | None = None
    for idx, (dt, _) in enumerate(daily_rets):
        iso = dt.isocalendar()
        wk = (iso[0], iso[1])
        if wk != last_week:
            sample_indices.append(idx)
            last_week = wk
        else:
            sample_indices[-1] = idx

    sqrt_p = math.sqrt(periods_per_year)
    series: list[dict[str, Any]] = []
    left = 0

    for idx in sample_indices:
        cur_dt = daily_rets[idx][0]
        cutoff = cur_dt - timedelta(days=365)
        while left < idx and daily_rets[left][0] < cutoff:
            left += 1
        window = [r for _, r in daily_rets[left : idx + 1]]
        n = len(window)
        if n < 120:
            continue
        mean = sum(window) / n
        var = sum((x - mean) ** 2 for x in window) / (n - 1)
        vol_pct = math.sqrt(var) * sqrt_p * 100.0
        series.append({"date": cur_dt.isoformat(), "volatility_pct": round(vol_pct, 2)})

    return series


def _drawdown_episodes(
    points: list[tuple[date, float]],
    top_n: int = 10,
) -> list[dict[str, Any]]:
    if len(points) < 2:
        return []

    episodes: list[dict[str, Any]] = []
    peak_date, peak_nav = points[0]
    trough_date, trough_dd = peak_date, 0.0

    for dt, nav in points[1:]:
        if nav >= peak_nav:
            if trough_dd <= -1.0:
                episodes.append(
                    {
                        "peak_date": peak_date,
                        "trough_date": trough_date,
                        "recovery_date": dt,
                        "max_drawdown_pct": round(trough_dd, 2),
                        "days_to_trough": (trough_date - peak_date).days,
                        "days_to_recovery": (dt - trough_date).days,
                        "total_days": (dt - peak_date).days,
                        "recovered": True,
                    }
                )
            peak_date, peak_nav = dt, nav
            trough_date, trough_dd = dt, 0.0
        else:
            dd = ((nav - peak_nav) / peak_nav) * 100.0
            if dd < trough_dd:
                trough_dd = dd
                trough_date = dt

    if trough_dd <= -1.0:
        end_dt = points[-1][0]
        episodes.append(
            {
                "peak_date": peak_date,
                "trough_date": trough_date,
                "recovery_date": None,
                "max_drawdown_pct": round(trough_dd, 2),
                "days_to_trough": (trough_date - peak_date).days,
                "days_to_recovery": None,
                "total_days": (end_dt - peak_date).days,
                "recovered": False,
            }
        )

    episodes.sort(key=lambda e: e["max_drawdown_pct"])
    return episodes[:top_n]


def _nav_on_or_before(
    dates: list[date],
    points: list[tuple[date, float]],
    target: date,
    max_lag_days: int = 7,
) -> int | None:
    pos = bisect_right(dates, target) - 1
    if pos < 0:
        return None
    if (target - points[pos][0]).days > max_lag_days:
        return None
    return pos


def _window_return(
    points: list[tuple[date, float]], start_dt: date, end_dt: date
) -> float | None:
    dates = [dt for dt, _ in points]
    s_idx = _nav_on_or_before(dates, points, start_dt)
    e_idx = _nav_on_or_before(dates, points, end_dt)
    if s_idx is None or e_idx is None or e_idx <= s_idx or points[s_idx][1] <= 0:
        return None
    return round((points[e_idx][1] / points[s_idx][1] - 1.0) * 100.0, 2)


def _stress_scenarios(
    points: list[tuple[date, float]],
    benchmark_points: list[tuple[date, float]] | None = None,
) -> list[dict[str, Any]]:
    dates = [dt for dt, _ in points]
    results: list[dict[str, Any]] = []

    for label, start_dt, end_dt in _STRESS_WINDOWS:
        s_idx = _nav_on_or_before(dates, points, start_dt)
        e_idx = _nav_on_or_before(dates, points, end_dt)
        if s_idx is None or e_idx is None or e_idx <= s_idx or points[s_idx][1] <= 0:
            results.append(
                {
                    "name": label,
                    "start_date": start_dt,
                    "end_date": end_dt,
                    "available": False,
                    "return_pct": None,
                    "max_drawdown_pct": None,
                    "recovery_date": None,
                }
            )
            continue

        start_nav = points[s_idx][1]
        end_nav = points[e_idx][1]
        ret_pct = round(((end_nav / start_nav) - 1.0) * 100.0, 2)

        peak = start_nav
        max_dd = 0.0
        for _, nav in points[s_idx : e_idx + 1]:
            if nav > peak:
                peak = nav
            dd = ((nav - peak) / peak) * 100.0
            if dd < max_dd:
                max_dd = dd

        recovery_dt: date | None = None
        if end_nav < start_nav:
            for dt, nav in points[e_idx + 1 :]:
                if nav >= start_nav:
                    recovery_dt = dt
                    break

        bench_ret = (
            _window_return(benchmark_points, points[s_idx][0], points[e_idx][0])
            if benchmark_points
            else None
        )
        results.append(
            {
                "name": label,
                "start_date": points[s_idx][0],
                "end_date": points[e_idx][0],
                "available": True,
                "return_pct": ret_pct,
                "max_drawdown_pct": round(max_dd, 2),
                "recovery_date": recovery_dt,
                "benchmark_return_pct": bench_ret,
                "excess_return_pct": (
                    round(ret_pct - bench_ret, 2) if bench_ret is not None else None
                ),
            }
        )

    return results


def _return_distribution(monthly_vals: list[float], n_bins: int = 20) -> dict[str, Any] | None:
    """Moments and histogram of monthly returns (in %)."""
    n = len(monthly_vals)
    if n < 12:
        return None
    rets = [r * 100.0 for r in monthly_vals]
    mean = sum(rets) / n
    var = sum((x - mean) ** 2 for x in rets) / (n - 1)
    std = math.sqrt(var)
    skew = kurt = None
    if std > 0:
        m2 = sum((x - mean) ** 2 for x in rets) / n
        m3 = sum((x - mean) ** 3 for x in rets) / n
        m4 = sum((x - mean) ** 4 for x in rets) / n
        skew = round(m3 / m2**1.5, 4)
        kurt = round(m4 / m2**2 - 3.0, 4)

    lo, hi = min(rets), max(rets)
    width = (hi - lo) / n_bins if hi > lo else 1.0
    counts = [0] * n_bins
    for x in rets:
        counts[min(int((x - lo) / width), n_bins - 1)] += 1
    bins = [
        {
            "lower_pct": round(lo + i * width, 4),
            "upper_pct": round(lo + (i + 1) * width, 4),
            "count": c,
        }
        for i, c in enumerate(counts)
    ]
    return {
        "frequency": "MONTHLY",
        "observations": n,
        "mean_pct": round(mean, 4),
        "std_dev_pct": round(std, 4),
        "skewness": skew,
        "excess_kurtosis": kurt,
        "positive_pct": round(100.0 * sum(1 for x in rets if x > 0) / n, 2),
        "best_pct": round(hi, 4),
        "worst_pct": round(lo, 4),
        "bins": bins,
    }


def compute_fund_analytics(
    rows: list[dict[str, Any]],
    benchmark_points: list[tuple[date, float]] | None = None,
    full_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    VaR/CVaR, rolling volatility and the monthly return distribution over ``rows`` (the
    requested period); drawdown episodes and stress scenarios (with the benchmark's return
    over the same windows when ``benchmark_points`` is given) over ``full_rows``, the full
    NAV history (defaults to ``rows``), so old crashes never drop out of a short period.
    """
    points = [(r["nav_date"], float(r["nav"])) for r in rows if float(r["nav"]) > 0]
    full_points = (
        points if full_rows is None
        else [(r["nav_date"], float(r["nav"])) for r in full_rows if float(r["nav"]) > 0]
    )
    if len(points) < 2:
        return {
            "as_of_date": points[-1][0] if points else None,
            "periods_per_year": 252,
            "var_metrics": {},
            "rolling_volatility_1y": [],
            "drawdown_episodes": _drawdown_episodes(full_points),
            "stress_scenarios": (
                _stress_scenarios(full_points, benchmark_points) if len(full_points) >= 2 else []
            ),
            "return_distribution": None,
        }

    dates = [dt for dt, _ in points]
    periods_per_year = _infer_periods_per_year(dates)
    daily_rets = _daily_returns(points)
    daily_vals = [r for _, r in daily_rets]
    monthly_vals = _monthly_returns(points)

    var_metrics: dict[str, float | None] = {
        "var_95_daily_pct": None,
        "cvar_95_daily_pct": None,
        "var_99_daily_pct": None,
        "cvar_99_daily_pct": None,
        "var_95_monthly_pct": None,
        "cvar_95_monthly_pct": None,
        "var_99_monthly_pct": None,
        "cvar_99_monthly_pct": None,
    }
    if len(daily_vals) >= 30:
        v95, c95 = _historical_var_cvar(daily_vals, 0.95)
        v99, c99 = _historical_var_cvar(daily_vals, 0.99)
        var_metrics["var_95_daily_pct"] = v95
        var_metrics["cvar_95_daily_pct"] = c95
        var_metrics["var_99_daily_pct"] = v99
        var_metrics["cvar_99_daily_pct"] = c99

    if len(monthly_vals) >= 18:
        mv95, mc95 = _historical_var_cvar(monthly_vals, 0.95)
        mv99, mc99 = _historical_var_cvar(monthly_vals, 0.99)
        var_metrics["var_95_monthly_pct"] = mv95
        var_metrics["cvar_95_monthly_pct"] = mc95
        var_metrics["var_99_monthly_pct"] = mv99
        var_metrics["cvar_99_monthly_pct"] = mc99

    return {
        "as_of_date": dates[-1],
        "periods_per_year": periods_per_year,
        "var_metrics": var_metrics,
        "rolling_volatility_1y": _rolling_vol_1y(daily_rets, periods_per_year),
        "drawdown_episodes": _drawdown_episodes(full_points),
        "stress_scenarios": _stress_scenarios(full_points, benchmark_points),
        "return_distribution": _return_distribution(monthly_vals),
    }


def compute_correlation_matrix(
    scheme_codes: list[Any],
    series_map: dict[Any, list[tuple[date, float]]],
    min_observations: int = 60,
) -> tuple[list[list[float | None]], list[list[int]]]:
    """Pairwise Pearson correlation of daily returns; keys may be any hashable series id."""
    ret_maps: dict[int, dict[date, float]] = {
        code: dict(_daily_returns(series_map.get(code, []))) for code in scheme_codes
    }
    n = len(scheme_codes)
    matrix: list[list[float | None]] = [[None] * n for _ in range(n)]
    observations: list[list[int]] = [[0] * n for _ in range(n)]

    for i, code_a in enumerate(scheme_codes):
        map_a = ret_maps[code_a]
        matrix[i][i] = 1.0
        observations[i][i] = len(map_a)

        for j in range(i + 1, n):
            code_b = scheme_codes[j]
            map_b = ret_maps[code_b]
            common = map_a.keys() & map_b.keys()
            count = len(common)
            observations[i][j] = count
            observations[j][i] = count
            if count < min_observations:
                continue

            xs = [map_a[d] for d in common]
            ys = [map_b[d] for d in common]
            mean_x = sum(xs) / count
            mean_y = sum(ys) / count
            cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
            var_x = sum((x - mean_x) ** 2 for x in xs)
            var_y = sum((y - mean_y) ** 2 for y in ys)
            denom = math.sqrt(var_x * var_y)
            if denom <= 0:
                continue
            corr = round(max(-1.0, min(1.0, cov / denom)), 4)
            matrix[i][j] = corr
            matrix[j][i] = corr

    return matrix, observations