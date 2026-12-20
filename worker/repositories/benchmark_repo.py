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


def map_funds_to_benchmark(benchmark_id: int, category_pattern: str) -> int:
    """Links active funds matching a category ILIKE pattern to a benchmark_id."""
    sql = """
        UPDATE funds
        SET benchmark_id = %s
        WHERE is_active = TRUE
          AND category ILIKE %s;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (benchmark_id, category_pattern))
        return cur.rowcount


def sync_benchmark_from_proxy_nav(code: str, proxy_scheme_code: int) -> int:
    """Copies the latest daily NAV of a proxy index fund into benchmark_history."""
    sql = """
        INSERT INTO benchmark_history (benchmark_id, price_date, close_value)
        SELECT b.benchmark_id, n.nav_date, n.nav
        FROM benchmarks b
        JOIN nav_history n ON n.scheme_code = %s
        WHERE b.code = %s
        ORDER BY n.nav_date DESC
        LIMIT 1
        ON CONFLICT (benchmark_id, price_date)
        DO UPDATE SET close_value = EXCLUDED.close_value;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (proxy_scheme_code, code))
        return cur.rowcount