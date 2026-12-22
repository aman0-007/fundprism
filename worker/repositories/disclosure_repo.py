"""Storage for AMFI statutory disclosures: quarterly average AUM, monthly TER, load ledger."""

from datetime import date, datetime
from typing import Any

from core.db import get_connection
from repositories.reference_repo import FACT_COLUMNS

DATASET_AAUM = "AAUM"
DATASET_TER = "TER"


def _fetch(sql: str, params: Any = None) -> list[dict[str, Any]]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


# --- Load ledger ------------------------------------------------------------------------

def loaded_periods(dataset: str) -> dict[date, datetime]:
    """{period_end: loaded_at} of every period already loaded for ``dataset``."""
    rows = _fetch(
        "SELECT period_end, loaded_at FROM amfi_disclosure_loads WHERE dataset = %s;",
        (dataset,),
    )
    return {r["period_end"]: r["loaded_at"] for r in rows}


def record_period_load(
    dataset: str, period_end: date, label: str, rows_loaded: int, rows_unmatched: int
) -> None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO amfi_disclosure_loads
                (dataset, period_end, period_label, rows_loaded, rows_unmatched, loaded_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (dataset, period_end) DO UPDATE SET
                period_label = EXCLUDED.period_label, rows_loaded = EXCLUDED.rows_loaded,
                rows_unmatched = EXCLUDED.rows_unmatched, loaded_at = NOW();
            """,
            (dataset, period_end, label, rows_loaded, rows_unmatched),
        )


# --- Scheme lookup ----------------------------------------------------------------------

def known_scheme_codes() -> set[int]:
    return {int(r["scheme_code"]) for r in _fetch("SELECT scheme_code FROM funds;")}


def funds_for_name_matching() -> list[dict[str, Any]]:
    """Every stored scheme (active or not: disclosures can predate a scheme's closure)."""
    return _fetch("SELECT scheme_code, scheme_name, plan_type, amc_name FROM funds;")


# --- Quarterly average AUM --------------------------------------------------------------

def upsert_quarterly_aum(
    rows: list[dict[str, Any]], period_start: date, period_end: date, source: str
) -> int:
    if not rows:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO fund_aum_quarterly
                (scheme_code, period_start, period_end, aaum_cr, fof_domestic_cr, source,
                 updated_at)
            VALUES (%(scheme_code)s, %(period_start)s, %(period_end)s, %(aaum_cr)s,
                    %(fof_domestic_cr)s, %(source)s, NOW())
            ON CONFLICT (scheme_code, period_end) DO UPDATE SET
                period_start = EXCLUDED.period_start, aaum_cr = EXCLUDED.aaum_cr,
                fof_domestic_cr = EXCLUDED.fof_domestic_cr, source = EXCLUDED.source,
                updated_at = NOW();
            """,
            [{**r, "period_start": period_start, "period_end": period_end, "source": source}
             for r in rows],
        )
    return len(rows)


# --- Monthly TER ------------------------------------------------------------------------

def upsert_monthly_ter(rows: list[dict[str, Any]], source: str) -> int:
    """
    Writes TER into ``fund_facts_monthly`` at the date it was last published in its month
    (the month end once the month has closed, never a future date). Only the TER columns
    change on an existing row: other facts and their ``source`` are left alone.

    A month keeps one TER point per scheme: when the running month is refreshed, the TER this
    source wrote at an earlier date of the same month is moved, and rows left empty are
    removed.
    """
    if not rows:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE fund_facts_monthly f SET ter_pct = NULL, ter_source = NULL
            FROM unnest(%s::int[], %s::date[]) AS i(scheme_code, as_of_date)
            WHERE f.scheme_code = i.scheme_code AND f.ter_source = %s
              AND date_trunc('month', f.as_of_date) = date_trunc('month', i.as_of_date)
              AND f.as_of_date <> i.as_of_date;
            """,
            ([r["scheme_code"] for r in rows], [r["as_of_date"] for r in rows], source),
        )
        empty = " AND ".join(f"{c} IS NULL" for c in FACT_COLUMNS)
        cur.execute(
            f"DELETE FROM fund_facts_monthly WHERE source = %s AND {empty};", (source,)
        )
        cur.executemany(
            """
            INSERT INTO fund_facts_monthly
                (scheme_code, as_of_date, ter_pct, source, ter_source, updated_at)
            VALUES (%(scheme_code)s, %(as_of_date)s, %(ter_pct)s, %(source)s, %(source)s, NOW())
            ON CONFLICT (scheme_code, as_of_date) DO UPDATE SET
                ter_pct = EXCLUDED.ter_pct, ter_source = EXCLUDED.ter_source,
                updated_at = NOW();
            """,
            [{**r, "source": source} for r in rows],
        )
    return len(rows)


def update_fund_cost_snapshot(rows: list[dict[str, Any]]) -> int:
    """
    Sets ``funds.ber_pct`` (base expense ratio), ``total_cost_pct`` (total TER) and
    ``ter_as_of_date`` unless the fund already holds a more recent figure.
    """
    if not rows:
        return 0
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE funds
            SET ber_pct = COALESCE(%(ber_pct)s, ber_pct), total_cost_pct = %(ter_pct)s,
                ter_as_of_date = %(ter_date)s, updated_at = NOW()
            WHERE scheme_code = %(scheme_code)s
              AND (ter_as_of_date IS NULL OR ter_as_of_date <= %(ter_date)s);
            """,
            rows,
        )
    return len(rows)
