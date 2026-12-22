from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

MIN_OBSERVATIONS = 24


@dataclass(frozen=True)
class FactorExposure:
    n_observations: int
    alpha_annual_pct: float
    r_squared: float
    exposures: dict[str, dict[str, float]]


def monthly_returns_pct(nav: pd.Series) -> pd.Series:
    """Month-end to month-end returns in percent, indexed by month end."""
    month_end = nav.sort_index().dropna().resample("ME").last().dropna()
    return month_end.pct_change().dropna() * 100.0


def compute_factor_exposure(
    fund_monthly_pct: pd.Series,
    factors_pct: pd.DataFrame,
    rf_monthly_pct: pd.Series | float,
    window_months: int = 36,
) -> FactorExposure | None:
    """
    Time-series OLS of monthly fund excess returns on factor returns:
        r_fund - r_f = alpha + sum(beta_k * factor_k) + e
    Factor columns must already be excess/long-short returns in percent (e.g. MKT_RF, SMB,
    HML, WML). Uses the trailing ``window_months`` of the fund; factors without data for
    every month of that window are excluded.
    """
    if fund_monthly_pct.empty or factors_pct.empty:
        return None

    frame = factors_pct.join(fund_monthly_pct.rename("__fund__"), how="inner")
    if isinstance(rf_monthly_pct, pd.Series):
        frame = frame.join(rf_monthly_pct.rename("__rf__"), how="left")
        frame["__rf__"] = frame["__rf__"].ffill()
    else:
        frame["__rf__"] = float(rf_monthly_pct)
    frame = frame.dropna(subset=["__fund__", "__rf__"]).sort_index().tail(window_months)
    # Factors with a shorter history than the window are left out instead of shrinking it.
    factor_cols: list[str] = [
        c for c in factors_pct.columns if c in frame.columns and frame[c].notna().all()
    ]
    if not factor_cols or len(frame) < MIN_OBSERVATIONS:
        return None
    frame = frame[[*factor_cols, "__fund__", "__rf__"]]
    y = (frame["__fund__"] - frame["__rf__"]).to_numpy()
    x = np.column_stack([np.ones(len(frame)), frame[factor_cols].to_numpy()])

    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    residuals = y - x @ coef
    dof = len(y) - x.shape[1]
    if dof <= 0:
        return None
    sigma2 = float(residuals @ residuals) / dof
    try:
        cov = sigma2 * np.linalg.inv(x.T @ x)
    except np.linalg.LinAlgError:
        return None
    std_err = np.sqrt(np.clip(np.diag(cov), 0.0, None))

    ss_tot = float(((y - y.mean()) ** 2).sum())
    r_squared = 1.0 - float(residuals @ residuals) / ss_tot if ss_tot > 0 else 0.0

    exposures: dict[str, dict[str, Any]] = {}
    for i, name in enumerate(factor_cols, start=1):
        t_stat = coef[i] / std_err[i] if std_err[i] > 0 else None
        exposures[name] = {
            "beta": round(float(coef[i]), 4),
            "t_stat": round(float(t_stat), 3) if t_stat is not None else None,
        }

    return FactorExposure(
        n_observations=len(frame),
        alpha_annual_pct=round(float(coef[0]) * 12.0, 4),
        r_squared=round(r_squared * 100.0, 4),
        exposures=exposures,
    )
