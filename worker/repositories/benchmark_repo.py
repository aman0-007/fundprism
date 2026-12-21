from datetime import date

from core.db import get_connection


def upsert_benchmark(name: str, code: str) -> int:
    """Inserts or updates a benchmark and returns its benchmark_id."""
    sql = """
        INSERT INTO benchmarks (name, code)
        VALUES (%s, %s)
        ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name
        RETURNING benchmark_id;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (name, code))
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


def clear_mismapped_large_mid_cap() -> int:
    """Removes incorrect Midcap 150 mappings from Large & Mid Cap schemes."""
    sql = """
        UPDATE funds
        SET benchmark_id = NULL
        WHERE (category ILIKE %s OR category ILIKE %s)
          AND benchmark_id IN (
              SELECT benchmark_id FROM benchmarks WHERE code = %s
          );
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, ("%Large & Mid%", "%Large and Mid%", "NIFTY_MIDCAP150_TRI"))
        return cur.rowcount

def map_funds_to_benchmark(
    benchmark_id: int,
    category_pattern: str,
    exclude_patterns: list[str] | None = None,
    only_unmapped: bool = False,
) -> int:
    """Links active funds matching a category ILIKE pattern to a benchmark_id."""
    clauses = ["is_active = TRUE", "category ILIKE %s"]
    params: list[object] = [benchmark_id, category_pattern]

    if only_unmapped:
        clauses.append("benchmark_id IS NULL")

    for exc in exclude_patterns or []:
        clauses.append("category NOT ILIKE %s")
        params.append(exc)

    sql = f"UPDATE funds SET benchmark_id = %s WHERE {' AND '.join(clauses)};"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        return cur.rowcount


def map_passive_funds_to_benchmark(
    benchmark_id: int,
    name_regex: str,
    exclude_name_patterns: list[str] | None = None,
    only_unmapped: bool = False,
) -> int:
    """Links active passive index funds/ETFs whose scheme_name matches name_regex."""
    clauses = ["is_active = TRUE", "is_passive = TRUE", "scheme_name ~* %s"]
    params: list[object] = [benchmark_id, name_regex]

    if only_unmapped:
        clauses.append("benchmark_id IS NULL")

    for exc in exclude_name_patterns or []:
        clauses.append("scheme_name NOT ILIKE %s")
        params.append(exc)

    sql = f"UPDATE funds SET benchmark_id = %s WHERE {' AND '.join(clauses)};"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        return cur.rowcount


def sync_benchmark_from_proxy_nav(
    code: str,
    proxy_scheme_code: int,
    lookback_days: int = 30,
) -> int:
    """Copies recent NAV rows (default 30d) of a proxy index fund into benchmark_history."""
    sql = """
        INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
        SELECT b.benchmark_id, n.nav_date, n.nav
        FROM benchmarks b
        JOIN nav_history n ON n.scheme_code = %s
        WHERE b.code = %s
          AND n.nav_date >= CURRENT_DATE - (%s * INTERVAL '1 day')
        ON CONFLICT (benchmark_id, price_date)
        DO UPDATE SET close_value = EXCLUDED.close_value;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (proxy_scheme_code, code, lookback_days))
        return cur.rowcount