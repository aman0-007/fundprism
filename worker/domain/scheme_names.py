"""
Matching of AMFI disclosure scheme names (one line per scheme, e.g. the monthly TER file)
to plan-level AMFI scheme codes.

AMFI's NAV file names every plan/option ("X Fund - Direct Plan - Growth"); TER disclosures
name the scheme once ("X Fund") and carry Regular and Direct values side by side. Both reduce
to the same key once plan/option words and punctuation are removed.

This key is deliberately separate from ``funds.parent_fund_id`` (which must stay stable): it
may strip additional words to improve matching without changing stored identifiers.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

_VARIANT_WORDS = re.compile(
    r"\b(direct|regular|plan|growth|idcw|dividend|payout|reinvestment|option|bonus|"
    r"cumulative)\b",
    re.IGNORECASE,
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def scheme_match_key(name: str) -> str:
    """'Parag Parikh Flexi Cap Fund - Direct Plan - Growth' -> 'parag parikh flexi cap fund'."""
    stripped = _VARIANT_WORDS.sub(" ", name or "")
    return _NON_ALNUM.sub(" ", stripped.lower()).strip()


@dataclass(frozen=True)
class SchemePlan:
    scheme_code: int
    plan_type: str  # DIRECT / REGULAR


def build_scheme_index(
    funds: Iterable[Mapping[str, object]],
) -> dict[str, list[SchemePlan]]:
    """
    Key -> plan-level schemes, from rows with scheme_code, scheme_name, plan_type, amc_name.
    Keys shared by schemes of different AMCs are ambiguous and left out, so a name can never
    be attributed to the wrong fund house.
    """
    plans: dict[str, list[SchemePlan]] = {}
    amcs: dict[str, set[str]] = {}
    for f in funds:
        key = scheme_match_key(str(f["scheme_name"]))
        if not key:
            continue
        plans.setdefault(key, []).append(SchemePlan(int(f["scheme_code"]), str(f["plan_type"])))
        amcs.setdefault(key, set()).add(str(f["amc_name"]))
    return {key: rows for key, rows in plans.items() if len(amcs[key]) == 1}
