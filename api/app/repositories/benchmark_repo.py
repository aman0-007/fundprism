from datetime import date, timedelta
from typing import Any

from app.core.db import get_connection


def format_benchmark_meta(row: dict[str, Any]) -> dict[str, Any]:
    name = row["name"]
    is_proxy = "proxy" in (name or "").lower()
    src = "MFapi.in (Index Fund NAV proxy)" if is_proxy else "Official Index TRI"
    return {
        "benchmark_id": row["benchmark_id"],
        "name": name,
        "code": row["code"],
        "is_tri": False if is_proxy else bool(row["is_tri"]),
        "is_proxy": is_proxy,
        "source": src,
    }


def list_benchmarks() -> list[dict[str, Any]]:
    sql = """
        SELECT
            b.benchmark_id,
            b.name,
            b.code,
            b.is_tri,
            MIN(h.price_date) AS start_date,
            MAX(h.price_date) AS end_date,
            COUNT(h.price_date) AS points_count
        FROM benchmarks b
        LEFT JOIN benchmark_history h ON h.benchmark_id = b.benchmark_id
        GROUP BY b.benchmark_id, b.name, b.code, b.is_tri
        ORDER BY b.benchmark_id ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchall()
    return [
        {
            **format_benchmark_meta(r),
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "points_count": int(r["points_count"]),
        }
        for r in rows
    ]


def get_benchmark_series(
    benchmark_id: int,
    period: str = "5Y",
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any] | None:
    meta_sql = """
        SELECT benchmark_id, name, code, is_tri
        FROM benchmarks
        WHERE benchmark_id = %s;
    """
    days_map = {"1M": 31, "6M": 183, "1Y": 366, "3Y": 1096, "5Y": 1827}

    conditions = ["benchmark_id = %s"]
    params: list[Any] = [benchmark_id]

    if start_date is not None:
        conditions.append("price_date >= %s")
        params.append(start_date)
    elif period in days_map:
        cutoff = date.today() - timedelta(days=days_map[period])
        conditions.append("price_date >= %s")
        params.append(cutoff)

    if end_date is not None:
        conditions.append("price_date <= %s")
        params.append(end_date)

    series_sql = f"""
        SELECT price_date, close_value
        FROM benchmark_history
        WHERE {' AND '.join(conditions)}
        ORDER BY price_date ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(meta_sql, (benchmark_id,))
        meta_row = cur.fetchone()
        if not meta_row:
            return None
        cur.execute(series_sql, tuple(params))
        points = list(cur.fetchall())

    effective_period = "CUSTOM" if (start_date or end_date) else period
    return {
        **format_benchmark_meta(meta_row),
        "period": effective_period,
        "as_of_date": points[-1]["price_date"] if points else None,
        "points": points,
    }