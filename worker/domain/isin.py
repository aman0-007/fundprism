"""
Indian ISIN helpers.

Layout: ``IN`` + issuer-type char + 4-char issuer code + 2-char security type + 2-char serial
+ check digit (12 chars). Relevant patterns:

- ``IN0…``-``IN3…``: Government of India / State Development Loans / T-bills (sovereign debt)
- ``IN9…``: partly-paid equity shares
- ``INE…`` / ``INF…`` with security type ``01``: equity shares (``INF`` = mutual-fund units)
- security type ``07``/``08`` (debentures, bonds), ``14`` (commercial paper),
  ``16`` (certificates of deposit): debt
"""

_DEBT_SECURITY_TYPES = {"07", "08", "14", "16"}


def is_valid_isin(isin: str | None) -> bool:
    return bool(isin) and len(isin) == 12 and isin[:2].isalpha() and isin.isalnum()


def is_sovereign(isin: str | None) -> bool:
    return is_valid_isin(isin) and isin.startswith("IN") and isin[2] in "0123"


def asset_class_from_isin(isin: str | None) -> str | None:
    """Returns EQUITY / DEBT / OTHER when the ISIN structure is conclusive, else None."""
    if not is_valid_isin(isin) or not isin.startswith("IN"):
        return None
    if is_sovereign(isin):
        return "DEBT"
    if isin[2] == "9":
        return "EQUITY"
    security_type = isin[7:9]
    if isin.startswith("INF"):
        return "OTHER"  # mutual fund / ETF units held by a FoF or fund
    if security_type == "01":
        return "EQUITY"
    if security_type in _DEBT_SECURITY_TYPES:
        return "DEBT"
    return None


def sovereign_issuer(isin: str | None) -> str | None:
    if not is_sovereign(isin):
        return None
    return "Government of India" if isin[2] == "0" else "State Governments"
