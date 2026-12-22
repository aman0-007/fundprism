"""
Capital-gains rules for mutual fund units held by resident individuals (Finance (No. 2)
Act 2024, effective 23 Jul 2024). Rates exclude surcharge and cess. These are reference
values for display, not tax advice; update this table when the rules change.
"""

from datetime import date
from typing import Any

RULES_EFFECTIVE_FROM = date(2024, 7, 23)

_RULES: dict[str, dict[str, Any]] = {
    "EQUITY": {
        "long_term_after_months": 12,
        "ltcg_rate_pct": 12.5,
        "stcg_rate_pct": 20.0,
        "ltcg_exemption_inr": 125000.0,
        "notes": "Equity-oriented fund (>= 65% domestic equity). LTCG exemption is per year "
                 "across all equity assets.",
    },
    "DEBT_SLAB": {
        "long_term_after_months": None,
        "ltcg_rate_pct": None,
        "stcg_rate_pct": None,
        "ltcg_exemption_inr": None,
        "notes": "Specified mutual fund (more than 65% in debt and money market instruments) "
                 "bought on/after 1 Apr 2023: all gains taxed at slab rate regardless of "
                 "holding period.",
    },
    "HYBRID_NON_EQUITY": {
        "long_term_after_months": 24,
        "ltcg_rate_pct": 12.5,
        "stcg_rate_pct": None,
        "ltcg_exemption_inr": None,
        "notes": "Funds with 35-65% domestic equity: LTCG at 12.5% after 24 months, "
                 "STCG at slab rate.",
    },
    "OVERSEAS_FOF": {
        "long_term_after_months": 24,
        "ltcg_rate_pct": 12.5,
        "stcg_rate_pct": None,
        "ltcg_exemption_inr": None,
        "notes": "Overseas fund of funds: LTCG at 12.5% after 24 months, otherwise slab rate.",
    },
    "LISTED_NON_EQUITY": {
        "long_term_after_months": 12,
        "ltcg_rate_pct": 12.5,
        "stcg_rate_pct": None,
        "ltcg_exemption_inr": None,
        "notes": "Listed gold, silver or overseas ETF: LTCG at 12.5% after 12 months, "
                 "otherwise slab rate.",
    },
}

def tax_rules_for(treatment: str | None) -> dict[str, Any]:
    rules = _RULES.get(treatment or "")
    if rules is None:
        return {"treatment": treatment, "rules_effective_from": None,
                "notes": "Depends on what the fund holds"}
    return {"treatment": treatment, "rules_effective_from": RULES_EFFECTIVE_FROM, **rules}
