from datetime import date

from calculators.portfolio import compute_portfolio_stats, is_complete_weight_sum, style_weights
from core.logging import get_logger
from repositories.analytics_repo import (
    load_benchmark_equity,
    load_enriched_holdings,
    load_market_valuation,
    load_previous_weights,
    load_prices,
    upsert_portfolio_stats,
)

logger = get_logger(__name__)


class MarketValuationCache:
    """Memoizes the market P/E-P/B reference per date (one query per disclosure date)."""

    def __init__(self) -> None:
        self._cache: dict[date, tuple[float | None, float | None]] = {}

    def get(self, as_of: date) -> tuple[float | None, float | None]:
        if as_of not in self._cache:
            self._cache[as_of] = load_market_valuation(as_of)
        return self._cache[as_of]


def _price_returns(isins: list[str], start: date, end: date) -> dict[str, float]:
    """Price return (%) between two dates for every ISIN priced at both."""
    p0, p1 = load_prices(isins, start), load_prices(isins, end)
    return {isin: (p1[isin] / price - 1.0) * 100.0 for isin, price in p0.items() if isin in p1}


def refresh_portfolio_stats(
    snapshots: list[tuple[int, date]], market: MarketValuationCache | None = None
) -> int:
    """Computes and stores ``fund_portfolio_stats`` for each (scheme_code, as_of_date)."""
    market = market or MarketValuationCache()
    written = 0
    for scheme_code, as_of in snapshots:
        try:
            holdings = load_enriched_holdings(scheme_code, as_of)
            if not holdings:
                continue
            market_pe, market_pb = market.get(as_of)
            previous = load_previous_weights(scheme_code, as_of)
            stats = compute_portfolio_stats(
                holdings,
                as_of,
                previous_weights=previous.weights if previous else None,
                market_pe=market_pe,
                market_pb=market_pb,
                previous_returns=_price_returns(list(previous.weights), previous.as_of, as_of)
                if previous else None,
                previous_is_complete=(
                    is_complete_weight_sum(previous.weight_sum_pct) if previous else True
                ),
            )
            stats.breakdowns["benchmark_style"] = style_weights(
                load_benchmark_equity(scheme_code, as_of), market_pe, market_pb
            )
            upsert_portfolio_stats(scheme_code, as_of, stats)
            written += 1
            if not stats.is_complete:
                logger.warning(
                    "Scheme %d @ %s: holdings weights sum to %.2f%% (incomplete disclosure).",
                    scheme_code, as_of, stats.weight_sum_pct,
                )
        except Exception as exc:
            logger.error("Portfolio stats failed for %d @ %s: %s", scheme_code, as_of, exc)
    return written
