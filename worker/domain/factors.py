"""
Factor definitions built from index series when no academic factor data is imported.

Each factor is a long-short spread of monthly index returns (in %), e.g. size = small caps
minus large caps. ``"RF"`` as the short leg means the risk-free rate. For each leg the first
index with data is used. Imported factor series (any source not starting with ``DERIVED``)
always take precedence over these derived series.
"""

from dataclasses import dataclass

RISK_FREE_LEG = "RF"


@dataclass(frozen=True)
class FactorSpec:
    code: str
    description: str
    long: tuple[str, ...]
    short: tuple[str, ...]


FACTOR_SPECS: tuple[FactorSpec, ...] = (
    FactorSpec("MKT_RF", "Market excess return", ("NIFTY500_TRI", "NIFTY50_TRI"),
               (RISK_FREE_LEG,)),
    FactorSpec("SMB", "Size: small caps minus large caps",
               ("NIFTY_SMALLCAP250_TRI",), ("NIFTY100_TRI", "NIFTY50_TRI")),
    FactorSpec("HML", "Value: value index minus broad market",
               ("NIFTY500_VALUE50_TRI",), ("NIFTY500_TRI",)),
    FactorSpec("WML", "Momentum: momentum index minus large/mid market",
               ("NIFTY200_MOMENTUM30_TRI",), ("NIFTY100_TRI", "NIFTY500_TRI")),
    FactorSpec("QMJ", "Quality: quality index minus large caps",
               ("NIFTY100_QUALITY30_TRI",), ("NIFTY100_TRI",)),
    FactorSpec("BAB", "Low volatility: low-vol index minus large caps",
               ("NIFTY100_LOWVOL30_TRI",), ("NIFTY100_TRI",)),
)

# Index sets that define SEBI market-cap classes (large = top 100, mid = 101-250 by market
# capitalisation; everything else is small). Index membership uses free-float ranking, so the
# derived classes approximate the AMFI list.
LARGE_CAP_INDICES: tuple[tuple[str, ...], ...] = (
    ("NIFTY100_TRI",), ("NIFTY50_TRI", "NIFTY_NEXT50_TRI"),
)
MID_CAP_INDICES: tuple[tuple[str, ...], ...] = (("NIFTY_MIDCAP150_TRI",),)
SMALL_CAP_INDICES: tuple[tuple[str, ...], ...] = (("NIFTY_SMALLCAP250_TRI",),)
