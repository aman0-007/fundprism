from datetime import date
from typing import Any

from psycopg.types.json import Jsonb

from core.db import get_connection
from domain.benchmarks import SchemeForMapping


def upsert_benchmark(
    name: str,
    code: str,
    source: str = "INDEX_TRI",
    proxy_scheme_code: int | None = None,
    asset_class: str | None = None,
) -> int:
    """Inserts or updates a benchmark definition and returns its benchmark_id."""
    sql = """
        INSERT INTO benchmarks (name, code, source, is_tri, proxy_scheme_code, asset_class)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (code) DO UPDATE SET
            name = EXCLUDED.name,
            source = EXCLUDED.source,
            is_tri = EXCLUDED.is_tri,
            proxy_scheme_code = EXCLUDED.proxy_scheme_code,
            asset_class = COALESCE(EXCLUDED.asset_class, benchmarks.asset_class)
        RETURNING benchmark_id;
    """
    is_tri = source == "INDEX_TRI"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (name, code, source, is_tri, proxy_scheme_code, asset_class))
        row = cur.fetchone()
        return int(row["benchmark_id"])


def upsert_benchmark_history(rows: list[tuple[int, date, float]]) -> int:
    """Bulk upserts (benchmark_id, price_date, close_value) rows."""
    if not rows:
        return 0

    sql = """
        INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
        VALUES (%s, %s, %s)
        ON CONFLICT (benchmark_id, price_date)
        DO UPDATE SET close_value = EXCLUDED.close_value;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


def get_benchmark_source(code: str) -> tuple[int, str] | None:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT benchmark_id, source FROM benchmarks WHERE code = %s;", (code,))
        row = cur.fetchone()
    return (int(row["benchmark_id"]), row["source"]) if row else None


def delete_benchmark_history(benchmark_id: int) -> int:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM benchmark_history WHERE benchmark_id = %s;", (benchmark_id,))
        return cur.rowcount


def list_proxy_benchmarks() -> list[dict[str, Any]]:
    sql = """
        SELECT benchmark_id, code, proxy_scheme_code
        FROM benchmarks
        WHERE source = 'PROXY_FUND' AND proxy_scheme_code IS NOT NULL
        ORDER BY benchmark_id;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        return list(cur.fetchall())


def list_benchmark_ids() -> list[int]:
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT benchmark_id FROM benchmarks ORDER BY benchmark_id;")
        return [int(r["benchmark_id"]) for r in cur.fetchall()]


def sync_benchmark_from_proxy_nav(
    code: str,
    proxy_scheme_code: int,
    lookback_days: int = 30,
) -> int:
    """
    Copies recent NAV rows (default 30d) of a proxy index fund into benchmark_history.
    Benchmarks upgraded to an official TRI (source <> 'PROXY_FUND') are never touched.
    """
    sql = """
        INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
        SELECT b.benchmark_id, n.nav_date, n.nav
        FROM benchmarks b
        JOIN nav_history n ON n.scheme_code = %s
        WHERE b.code = %s
          AND b.source = 'PROXY_FUND'
          AND n.nav_date >= CURRENT_DATE - (%s * INTERVAL '1 day')
        ON CONFLICT (benchmark_id, price_date)
        DO UPDATE SET close_value = EXCLUDED.close_value;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (proxy_scheme_code, code, lookback_days))
        return cur.rowcount


def get_benchmarks_with_history(min_points: int) -> tuple[dict[str, int], dict[str, str]]:
    """
    Returns ({code: benchmark_id} for benchmarks with >= min_points history rows,
             {lower(name) | lower(code): code} for every benchmark).
    """
    sql = """
        SELECT b.benchmark_id, b.code, b.name, COUNT(h.price_date) AS points
        FROM benchmarks b
        LEFT JOIN benchmark_history h ON h.benchmark_id = b.benchmark_id
        GROUP BY b.benchmark_id, b.code, b.name;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()

    available = {r["code"]: int(r["benchmark_id"]) for r in rows if r["points"] >= min_points}
    names: dict[str, str] = {}
    for r in rows:
        names[r["code"].lower()] = r["code"]
        names[r["name"].lower()] = r["code"]
        names[r["name"].lower().replace(" (proxy)", "")] = r["code"]
    return available, names


def get_schemes_for_mapping() -> list[tuple[SchemeForMapping, int | None, str | None]]:
    """Active schemes with their current (benchmark_id, benchmark_source)."""
    sql = """
        SELECT f.scheme_code, f.scheme_name, f.sebi_category, f.is_passive,
               f.benchmark_id, f.benchmark_source, p.official_benchmark
        FROM funds f
        LEFT JOIN fund_profile p ON p.scheme_code = f.scheme_code
        WHERE f.is_active = TRUE;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return [
        (
            SchemeForMapping(
                scheme_code=int(r["scheme_code"]),
                scheme_name=r["scheme_name"],
                sebi_category=r["sebi_category"],
                is_passive=bool(r["is_passive"]),
                official_benchmark=r["official_benchmark"],
            ),
            r["benchmark_id"],
            r["benchmark_source"],
        )
        for r in rows
    ]


def apply_benchmark_assignments(assignments: list[tuple[int, int | None, str | None]]) -> int:
    """Bulk-updates (scheme_code, benchmark_id, benchmark_source); None clears the mapping."""
    if not assignments:
        return 0
    sql = """
        UPDATE funds
        SET benchmark_id = %s, benchmark_source = %s, updated_at = NOW()
        WHERE scheme_code = %s;
    """
    rows = [(bench_id, source, code) for code, bench_id, source in assignments]
    with get_connection() as conn, conn.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


def upsert_benchmark_chart_series(
    benchmark_id: int, series_type: str, data: list[dict[str, Any]]
) -> None:
    sql = """
        INSERT INTO benchmark_chart_series (benchmark_id, series_type, data, updated_at)
        VALUES (%s, %s, %s, NOW())
        ON CONFLICT (benchmark_id, series_type) DO UPDATE SET
            data = EXCLUDED.data,
            updated_at = NOW();
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (benchmark_id, series_type, Jsonb(data)))
