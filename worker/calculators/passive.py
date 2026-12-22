import numpy as np
import pandas as pd

from calculators.risk import _infer_periods_per_year, covers_window


def compute_passive_metrics(
    fund_nav: pd.Series,
    benchmark_nav: pd.Series | None,
) -> dict[str, float | None]:
    """
    Computes 1Y annualized Tracking Error (%) and Tracking Difference (%).
    """
    if fund_nav.empty or benchmark_nav is None or benchmark_nav.empty:
        return {"tracking_error_1y": None, "tracking_diff_1y": None}

    aligned = pd.concat(
        [fund_nav.sort_index().rename("fund"), benchmark_nav.sort_index().rename("bench")],
        axis=1,
        join="inner",
    ).dropna()

    if aligned.empty:
        return {"tracking_error_1y": None, "tracking_diff_1y": None}

    cutoff = aligned.index[-1] - pd.DateOffset(years=1)
    window = aligned.loc[cutoff:]

    # A "1Y" figure needs a full year of overlapping history
    if len(window) < 120 or not covers_window(aligned.index, cutoff):
        return {"tracking_error_1y": None, "tracking_diff_1y": None}

    rets = window.pct_change().dropna()
    active_diff = rets["fund"] - rets["bench"]

    periods = _infer_periods_per_year(window.index)
    tracking_error = float(active_diff.std(ddof=1) * np.sqrt(periods)) * 100.0

    fund_1y = (float(window["fund"].iloc[-1]) / float(window["fund"].iloc[0]) - 1.0) * 100.0
    bench_1y = (float(window["bench"].iloc[-1]) / float(window["bench"].iloc[0]) - 1.0) * 100.0
    tracking_diff = fund_1y - bench_1y

    return {
        "tracking_error_1y": round(tracking_error, 4),
        "tracking_diff_1y": round(tracking_diff, 4),
    }
