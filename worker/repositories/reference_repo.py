"""Persistence for reference datasets (see ``ingest/reference_data.py`` for the schemas)."""

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from core.db import get_connection
from core.logging import get_logger
from domain.holdings import is_complete
from domain.isin import sovereign_issuer
from ingest.holdings_client import _infer_asset_class
from repositories.benchmark_repo import (
    delete_benchmark_history,
    get_benchmark_source,
    upsert_benchmark,
    upsert_benchmark_history,
)
from repositories.fund_repo import refresh_fund_aum_snapshot
from repositories.holdings_repo import replace_fund_holdings

logger = get_logger(__name__)


# --------------------------------------------------------------------------- ledger
def already_imported(dataset: str, sha256: str) -> bool:
    sql = "SELECT 1 FROM reference_imports WHERE dataset = %s AND content_sha256 = %s;"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (dataset, sha256))
        return cur.fetchone() is not None


def record_import(dataset: str, source_uri: str, sha256: str, rows: int) -> None:
    sql = """
        INSERT INTO reference_imports (dataset, source_uri, content_sha256, rows_loaded)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (dataset, content_sha256) DO UPDATE
            SET source_uri = EXCLUDED.source_uri, rows_loaded = EXCLUDED.rows_loaded,
                imported_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (dataset, source_uri[:1000], sha256, rows))


def _existing_scheme_codes(codes: set[int]) -> set[int]:
    if not codes:
        return set()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT scheme_code FROM funds WHERE scheme_code = ANY(%s);", (list(codes),)
        )
        return {int(r["scheme_code"]) for r in cur.fetchall()}


def _known_schemes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    known = _existing_scheme_codes({r["scheme_code"] for r in rows if r.get("scheme_code")})
    skipped = sum(1 for r in rows if r.get("scheme_code") not in known)
    if skipped:
        logger.warning("Skipped %d rows for scheme codes not present in funds.", skipped)
    return [r for r in rows if r.get("scheme_code") in known]


# --------------------------------------------------------------------------- writers
def write_benchmark_tri(rows: list[dict[str, Any]], source: str) -> int:
    by_code: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_code[r["code"]].append(r)

    written = 0
    for code, items in by_code.items():
        first = items[0]
        kind = "INDEX_PRICE" if (first.get("kind") or "TRI") == "PRICE" else "INDEX_TRI"
        existing = get_benchmark_source(code)
        if existing and existing[1] != kind:
            removed = delete_benchmark_history(existing[0])
            logger.info("Benchmark %s: replacing %s series (%d rows).", code, existing[1], removed)
        bench_id = upsert_benchmark(
            first["name"], code, source=kind, proxy_scheme_code=None,
            asset_class=first.get("asset_class"),
        )
        written += upsert_benchmark_history([(bench_id, r["date"], r["value"]) for r in items])
    return written


def write_benchmark_constituents(rows: list[dict[str, Any]], source: str) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT code, benchmark_id FROM benchmarks;")
        ids = {r["code"]: int(r["benchmark_id"]) for r in cur.fetchall()}

    usable = [r for r in rows if r["code"] in ids]
    if len(usable) < len(rows):
        logger.warning("Skipped %d constituent rows for unknown benchmark codes.",
                       len(rows) - len(usable))
    snapshots = {(ids[r["code"]], r["as_of_date"]) for r in usable}
    insert_sql = """
        INSERT INTO benchmark_constituents
            (benchmark_id, as_of_date, isin, security_name, sector, weight_pct, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s);
    """
    with get_connection() as conn, conn.cursor() as cur:
        for bench_id in {b for b, _ in snapshots}:
            # Official constituents supersede every snapshot derived from index-fund holdings.
            cur.execute(
                "DELETE FROM benchmark_constituents "
                "WHERE benchmark_id = %s AND source LIKE 'DERIVED%%';",
                (bench_id,),
            )
        for bench_id, as_of in snapshots:  # each file replaces whole snapshots
            cur.execute(
                "DELETE FROM benchmark_constituents WHERE benchmark_id = %s AND as_of_date = %s;",
                (bench_id, as_of),
            )
        cur.executemany(
            insert_sql,
            [
                (ids[r["code"]], r["as_of_date"], r["isin"], r.get("security_name"),
                 r.get("sector"), r["weight_pct"], source)
                for r in usable
            ],
        )
    return len(usable)


def write_security_master(rows: list[dict[str, Any]], source: str) -> int:
    cols = ("security_name", "sector", "industry", "market_cap_class", "instrument_type",
            "issuer", "credit_rating", "maturity_date", "coupon_pct")
    updates = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, security_master.{c})" for c in cols)
    sql = f"""
        INSERT INTO security_master (isin, {", ".join(cols)}, source, updated_at)
        VALUES (%(isin)s, {", ".join(f"%({c})s" for c in cols)}, %(source)s, NOW())
        ON CONFLICT (isin) DO UPDATE SET {updates}, source = EXCLUDED.source, updated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, [{**r, "source": source} for r in rows])
    return len(rows)


def write_security_valuations(rows: list[dict[str, Any]], source: str) -> int:
    cols = ("close_price", "market_cap_cr", "pe", "pb")
    updates = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, security_valuations.{c})" for c in cols)
    sql = f"""
        INSERT INTO security_valuations (isin, as_of_date, {", ".join(cols)})
        VALUES (%(isin)s, %(date)s, {", ".join(f"%({c})s" for c in cols)})
        ON CONFLICT (isin, as_of_date) DO UPDATE SET {updates};
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


FACT_COLUMNS = (
    "aum_cr", "ter_pct", "net_flow_cr", "gross_inflow_cr", "gross_outflow_cr", "turnover_pct",
    "ytm_pct", "modified_duration_yrs", "macaulay_duration_yrs", "avg_maturity_yrs",
    "portfolio_pe", "portfolio_pb",
)


def upsert_fund_facts(rows: list[dict[str, Any]], source: str) -> int:
    """
    Upserts monthly facts (NULLs never erase values already stored for the month). A TER
    written here also records its own provenance in ``ter_source``.
    """
    if not rows:
        return 0
    updates = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, fund_facts_monthly.{c})"
                        for c in FACT_COLUMNS)
    sql = f"""
        INSERT INTO fund_facts_monthly (scheme_code, as_of_date, {", ".join(FACT_COLUMNS)},
                                        source, ter_source, updated_at)
        VALUES (%(scheme_code)s, %(as_of_date)s,
                {", ".join(f"%({c})s" for c in FACT_COLUMNS)}, %(source)s, %(ter_source)s,
                NOW())
        ON CONFLICT (scheme_code, as_of_date) DO UPDATE SET
            {updates}, source = EXCLUDED.source,
            ter_source = COALESCE(EXCLUDED.ter_source, fund_facts_monthly.ter_source),
            updated_at = NOW();
    """
    payload = [
        {**dict.fromkeys(FACT_COLUMNS), **r, "source": source,
         "ter_source": source if r.get("ter_pct") is not None else None}
        for r in rows
    ]
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, payload)
    refresh_fund_aum_snapshot(list({r["scheme_code"] for r in rows}))
    return len(rows)


def write_fund_facts(rows: list[dict[str, Any]], source: str) -> int:
    return upsert_fund_facts(_known_schemes(rows), source)


def write_fund_holdings(rows: list[dict[str, Any]], source: str) -> int:
    """
    Each (scheme, date) list replaces the stored one in a single transaction; a list whose
    weights do not add up to 95-105 % is rejected, and a complete stored list is never
    replaced by an incomplete one.
    """
    lists: dict[tuple[int, Any], list[dict[str, Any]]] = defaultdict(list)
    for r in _known_schemes(rows):
        lists[(r["scheme_code"], r["as_of_date"])].append(r)

    written = 0
    for (code, as_of), items in sorted(lists.items()):
        total = sum(r["weight_pct"] for r in items)
        if not is_complete(total):
            logger.warning("fund_holdings: rejected scheme %d @ %s: weights add up to %.2f%% "
                           "(need 95-105%%).", code, as_of, total)
            continue
        holdings = [
            {
                "stock_isin": r["isin"],
                "stock_name": r["security_name"][:255],
                "asset_class": r.get("asset_class") or _infer_asset_class(
                    {"isin": r["isin"]}, r["security_name"], has_isin=True),
                "industry": r.get("industry"),
                "issuer": sovereign_issuer(r["isin"]),
                "weight_pct": round(r["weight_pct"], 4),
            }
            for r in items
        ]
        written += replace_fund_holdings(code, as_of, holdings)
    return written


def write_fund_managers(rows: list[dict[str, Any]], source: str) -> int:
    codes = {r["scheme_code"] for r in rows if r.get("scheme_code")}
    parents: dict[int, str] = {}
    if codes:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT scheme_code, parent_fund_id FROM funds WHERE scheme_code = ANY(%s);",
                (list(codes),),
            )
            parents = {int(r["scheme_code"]): r["parent_fund_id"] for r in cur.fetchall()}

    payload = []
    for r in rows:
        parent = r.get("parent_fund_id") or parents.get(r.get("scheme_code"))
        if parent:
            payload.append({**r, "parent_fund_id": parent, "source": source})
    if len(payload) < len(rows):
        logger.warning("Skipped %d manager rows without a resolvable fund.",
                       len(rows) - len(payload))

    sql = """
        INSERT INTO fund_managers
            (parent_fund_id, manager_name, role, start_date, end_date, source, updated_at)
        VALUES (%(parent_fund_id)s, %(manager_name)s, %(role)s, %(start_date)s, %(end_date)s,
                %(source)s, NOW())
        ON CONFLICT (parent_fund_id, manager_name, start_date) DO UPDATE SET
            end_date = EXCLUDED.end_date,
            role = COALESCE(EXCLUDED.role, fund_managers.role),
            source = EXCLUDED.source,
            updated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, payload)
    return len(payload)


_PROFILE_COLUMNS = (
    "launch_date", "exit_load_text", "exit_load_pct", "exit_load_days", "min_sip_amount",
    "min_lumpsum_amount", "lock_in_years", "official_benchmark", "sid_url", "kim_url",
)


def write_fund_profile(rows: list[dict[str, Any]], source: str) -> int:
    rows = _known_schemes(rows)
    updates = ", ".join(f"{c} = COALESCE(EXCLUDED.{c}, fund_profile.{c})"
                        for c in _PROFILE_COLUMNS)
    profile_sql = f"""
        INSERT INTO fund_profile (scheme_code, {", ".join(_PROFILE_COLUMNS)}, source, updated_at)
        VALUES (%(scheme_code)s, {", ".join(f"%({c})s" for c in _PROFILE_COLUMNS)},
                %(source)s, NOW())
        ON CONFLICT (scheme_code) DO UPDATE SET
            {updates}, source = EXCLUDED.source, updated_at = NOW();
    """
    funds_sql = """
        UPDATE funds SET
            riskometer = COALESCE(%(riskometer)s, riskometer),
            tax_treatment = COALESCE(%(tax_treatment)s, tax_treatment),
            merged_into_scheme_code = COALESCE(%(merged_into_scheme_code)s,
                                               merged_into_scheme_code),
            updated_at = NOW()
        WHERE scheme_code = %(scheme_code)s;
    """
    merged_targets = _existing_scheme_codes(
        {r["merged_into_scheme_code"] for r in rows if r.get("merged_into_scheme_code")}
    )
    fund_updates = [
        {
            **r,
            "merged_into_scheme_code": (
                r.get("merged_into_scheme_code")
                if r.get("merged_into_scheme_code") in merged_targets else None
            ),
        }
        for r in rows
        if r.get("riskometer") or r.get("tax_treatment") or r.get("merged_into_scheme_code")
    ]
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(profile_sql, [{**r, "source": source} for r in rows])
        if fund_updates:
            cur.executemany(funds_sql, fund_updates)
    return len(rows)


def write_risk_free_rates(rows: list[dict[str, Any]], source: str) -> int:
    sql = """
        INSERT INTO risk_free_rates (rate_date, rate_pct, source)
        VALUES (%(date)s, %(rate_pct)s, %(source)s)
        ON CONFLICT (rate_date) DO UPDATE SET rate_pct = EXCLUDED.rate_pct,
                                              source = EXCLUDED.source;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, [{**r, "source": source} for r in rows])
    return len(rows)


def write_factor_returns(rows: list[dict[str, Any]], source: str) -> int:
    sql = """
        INSERT INTO factor_returns (factor_code, return_date, return_pct, frequency, source)
        VALUES (%(factor_code)s, %(date)s, %(return_pct)s, %(frequency)s, %(source)s)
        ON CONFLICT (factor_code, return_date, frequency) DO UPDATE SET
            return_pct = EXCLUDED.return_pct, source = EXCLUDED.source;
    """
    payload = [{**r, "frequency": r.get("frequency") or "M", "source": source} for r in rows]
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, payload)
    return len(payload)


def write_yield_curve(rows: list[dict[str, Any]], source: str) -> int:
    sql = """
        INSERT INTO yield_curve (curve_date, maturity_yrs, yield_pct, source)
        VALUES (%(date)s, %(maturity_yrs)s, %(yield_pct)s, %(source)s)
        ON CONFLICT (curve_date, maturity_yrs) DO UPDATE SET
            yield_pct = EXCLUDED.yield_pct, source = EXCLUDED.source;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, [{**r, "source": source} for r in rows])
    return len(rows)


WRITERS: dict[str, Callable[[list[dict[str, Any]], str], int]] = {
    "benchmark_tri": write_benchmark_tri,
    "benchmark_constituents": write_benchmark_constituents,
    "security_master": write_security_master,
    "security_valuations": write_security_valuations,
    "fund_facts": write_fund_facts,
    "fund_holdings": write_fund_holdings,
    "fund_managers": write_fund_managers,
    "fund_profile": write_fund_profile,
    "risk_free_rates": write_risk_free_rates,
    "factor_returns": write_factor_returns,
    "yield_curve": write_yield_curve,
}
