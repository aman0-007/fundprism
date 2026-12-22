"""Portfolio disclosure rules shared by the holdings API sync and file imports."""

# A disclosure is complete when its weights add up to 95-105 % of net assets.
COMPLETE_MIN_PCT = 95.0
COMPLETE_MAX_PCT = 105.0


def is_complete(total_pct: float | None) -> bool:
    return total_pct is not None and COMPLETE_MIN_PCT <= total_pct <= COMPLETE_MAX_PCT
