"""
Single-period Brinson-Fachler sector attribution.

For each sector s (weights w as fractions of the priced, sector-mapped portfolio, returns r):
    allocation  = (w_p - w_b) * (r_b,s - R_b)
    selection   = w_b * (r_p,s - r_b,s)
    interaction = (w_p - w_b) * (r_p,s - r_b,s)
Sum of the three effects = R_p - R_b. Monthly holdings disclosures do not allow a separate
"timing" effect (it is folded into selection/interaction).
"""

from dataclasses import dataclass, field
from typing import Any

MIN_COVERAGE_PCT = 70.0


@dataclass(frozen=True)
class Position:
    sector: str
    weight: float  # percent of net assets at period start
    return_pct: float  # security return over the period, percent


@dataclass
class AttributionResult:
    fund_return_pct: float
    benchmark_return_pct: float
    allocation_pct: float
    selection_pct: float
    interaction_pct: float
    coverage_pct: float
    by_sector: list[dict[str, Any]] = field(default_factory=list)
    by_security: list[dict[str, Any]] = field(default_factory=list)


def _sector_table(positions: list[Position]) -> tuple[dict[str, tuple[float, float]], float]:
    """Returns ({sector: (weight_fraction, return_fraction)}, total_return_fraction)."""
    total_w = sum(p.weight for p in positions)
    if total_w <= 0:
        return {}, 0.0
    sectors: dict[str, list[Position]] = {}
    for p in positions:
        sectors.setdefault(p.sector, []).append(p)
    table: dict[str, tuple[float, float]] = {}
    for name, items in sectors.items():
        w = sum(p.weight for p in items)
        r = sum(p.weight * p.return_pct for p in items) / w / 100.0 if w > 0 else 0.0
        table[name] = (w / total_w, r)
    total_r = sum(w * r for w, r in table.values())
    return table, total_r


def brinson_fachler(
    fund_positions: list[Position],
    benchmark_positions: list[Position],
    fund_weight_total_pct: float,
) -> AttributionResult | None:
    """
    ``fund_weight_total_pct`` is the fund's total holding weight before filtering, used to
    report coverage (weight of positions that had a sector and both prices).
    """
    covered = sum(p.weight for p in fund_positions)
    coverage = 100.0 * covered / fund_weight_total_pct if fund_weight_total_pct > 0 else 0.0
    if coverage < MIN_COVERAGE_PCT or not benchmark_positions:
        return None

    fund, r_p = _sector_table(fund_positions)
    bench, r_b = _sector_table(benchmark_positions)
    if not fund or not bench:
        return None

    rows = []
    totals = {"allocation": 0.0, "selection": 0.0, "interaction": 0.0}
    for sector in sorted(set(fund) | set(bench)):
        w_p, r_ps = fund.get(sector, (0.0, 0.0))
        w_b, r_bs = bench.get(sector, (0.0, 0.0))
        if w_p == 0:
            r_ps = r_bs  # no position: selection/interaction are zero by definition
        allocation = (w_p - w_b) * (r_bs - r_b)
        selection = w_b * (r_ps - r_bs)
        interaction = (w_p - w_b) * (r_ps - r_bs)
        totals["allocation"] += allocation
        totals["selection"] += selection
        totals["interaction"] += interaction
        rows.append(
            {
                "sector": sector,
                "fund_weight_pct": round(w_p * 100.0, 4),
                "benchmark_weight_pct": round(w_b * 100.0, 4),
                "fund_return_pct": round(r_ps * 100.0, 4),
                "benchmark_return_pct": round(r_bs * 100.0, 4),
                "allocation_pct": round(allocation * 100.0, 4),
                "selection_pct": round(selection * 100.0, 4),
                "interaction_pct": round(interaction * 100.0, 4),
            }
        )

    return AttributionResult(
        fund_return_pct=round(r_p * 100.0, 4),
        benchmark_return_pct=round(r_b * 100.0, 4),
        allocation_pct=round(totals["allocation"] * 100.0, 4),
        selection_pct=round(totals["selection"] * 100.0, 4),
        interaction_pct=round(totals["interaction"] * 100.0, 4),
        coverage_pct=round(coverage, 2),
        by_sector=rows,
    )


@dataclass(frozen=True)
class SecurityReturn:
    isin: str
    name: str
    sector: str | None
    weight: float  # percent of net assets at period start
    return_pct: float  # price return over the period, percent


def security_contributions(items: list[SecurityReturn]) -> list[dict[str, Any]]:
    """Contribution (% of NAV) of each priced holding over one period: weight x return."""
    return [
        {
            "isin": s.isin,
            "security_name": s.name,
            "sector": s.sector,
            "weight_pct": round(s.weight, 4),
            "return_pct": round(s.return_pct, 4),
            "contribution_pct": round(s.weight * s.return_pct / 100.0, 4),
        }
        for s in items
    ]
