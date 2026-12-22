from datetime import date

import pandas as pd


class RiskFreeCurve:
    """
    Annualized risk-free rate (decimal) over time.

    Built from the ``risk_free_rates`` table (e.g. 91-day T-bill yields, forward-filled
    between observations); falls back to a constant where no observation exists.
    """

    def __init__(self, observations: list[tuple[date, float]], fallback_rate: float) -> None:
        self.fallback_rate = fallback_rate
        if observations:
            idx = pd.to_datetime([d for d, _ in observations])
            self._series = pd.Series([v / 100.0 for _, v in observations], index=idx).sort_index()
        else:
            self._series = pd.Series(dtype=float)

    @classmethod
    def constant(cls, rate: float) -> "RiskFreeCurve":
        return cls([], rate)

    @property
    def is_constant(self) -> bool:
        return self._series.empty

    def on_dates(self, index: pd.DatetimeIndex) -> pd.Series:
        """Rate (annual decimal) valid on each date of ``index``."""
        if self._series.empty or len(index) == 0:
            return pd.Series(self.fallback_rate, index=index, dtype=float)
        aligned = self._series.reindex(self._series.index.union(index)).ffill().reindex(index)
        return aligned.fillna(self.fallback_rate)

    def average(self, index: pd.DatetimeIndex) -> float:
        """Mean annual rate over the dates in ``index``."""
        if len(index) == 0:
            return self.fallback_rate
        return float(self.on_dates(index).mean())


def as_curve(risk_free: float | RiskFreeCurve) -> RiskFreeCurve:
    return risk_free if isinstance(risk_free, RiskFreeCurve) else RiskFreeCurve.constant(risk_free)
