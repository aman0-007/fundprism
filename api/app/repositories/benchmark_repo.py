from datetime import date
from typing import Any

from app.core.db import get_connection
from app.repositories.common import fetch_all, fetch_one, latest_benchmark_date, window_start

_SOURCE_LABELS = {
    "PROXY_FUND": "MFapi.in (Index Fund NAV proxy)",
    "INDEX_TRI": "Official Index TRI",
    "INDEX_PRICE": "Official Index (price return)",
}


def format_benchmark_meta(row: dict[str, Any]) -> dict[str, Any]:
    name = row["name"]
    kind = row.get("source")
    if kind is None:  # rows read without the provenance column
        kind = "PROXY_FUND" if "proxy" in (name or "").lower() else "INDEX_TRI"
    is_proxy = kind == "PROXY_FUND"
    return {
        "benchmark_id": row["benchmark_id"],
        "name": name,
        "code": row["code"],
        "is_tri": kind == "INDEX_TRI" and bool(row["is_tri"]),
        "is_proxy": is_proxy,
        "source": _SOURCE_LABELS.get(kind, kind),
    }


def list_benchmarks() -> list[dict[str, Any]]:
    sql = """
        SELECT
            b.benchmark_id,
            b.name,
            b.code,
            b.is_tri,
            b.source,
            MIN(h.price_date) AS start_date,
            MAX(h.price_date) AS end_date,
            COUNT(h.price_date) AS points_count
        FROM benchmarks b
        LEFT JOIN benchmark_history h ON h.benchmark_id = b.benchmark_id
        GROUP BY b.benchmark_id, b.name, b.code, b.is_tri, b.source
        ORDER BY b.benchmark_id ASC;
    """
    rows = fetch_all(sql)
    return [
        {
            **format_benchmark_meta(r),
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "points_count": int(r["points_count"]),
        }
        for r in rows
    ]


def get_benchmark_meta(benchmark_id: int) -> dict[str, Any] | None:
    row = fetch_one(
        "SELECT benchmark_id, name, code, is_tri, source FROM benchmarks WHERE benchmark_id = %s;",
        (benchmark_id,),
    )
    return format_benchmark_meta(row) if row else None


def get_benchmark_points(
    benchmark_id: int,
    period: str = "MAX",
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    start = window_start(latest_benchmark_date(benchmark_id, end_date), period, start_date)
    sql = """
        SELECT price_date, close_value
        FROM benchmark_history
        WHERE benchmark_id = %s
          AND (%s::date IS NULL OR price_date >= %s::date)
          AND (%s::date IS NULL OR price_date <= %s::date)
        ORDER BY price_date ASC;
    """
    return fetch_all(sql, (benchmark_id, start, start, end_date, end_date))


def get_benchmark_series(
    benchmark_id: int,
    period: str = "5Y",
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any] | None:
    meta = get_benchmark_meta(benchmark_id)
    if meta is None:
        return None
    points = get_benchmark_points(benchmark_id, period, start_date, end_date)
    effective_period = "CUSTOM" if (start_date or end_date) else period
    return {
        **meta,
        "period": effective_period,
        "as_of_date": points[-1]["price_date"] if points else None,
        "points": [{"date": p["price_date"], "value": p["close_value"]} for p in points],
    }


def get_benchmark_chart_series(benchmark_id: int) -> dict[str, Any]:
    """
    {series_type: data, "updated_at": max(updated_at)} from benchmark_chart_series, as
    stored (rolling points keep their ``rolling_cagr`` key).
    """
    rows = fetch_all(
        "SELECT series_type, data, updated_at FROM benchmark_chart_series WHERE benchmark_id = %s;",
        (benchmark_id,),
    )
    result: dict[str, Any] = {r["series_type"]: r["data"] for r in rows}
    result["updated_at"] = max((r["updated_at"] for r in rows), default=None)
    return result


def get_benchmark_constituents(benchmark_id: int, as_of: date | None = None) -> dict[str, Any]:
    """Constituents of the latest snapshot on/before ``as_of`` with sector/valuation filled."""
    sql = """
        WITH snap AS (
            SELECT MAX(as_of_date) AS d FROM benchmark_constituents
            WHERE benchmark_id = %(bid)s AND (%(as_of)s::date IS NULL OR as_of_date <= %(as_of)s)
        )
        SELECT c.as_of_date, c.isin, COALESCE(c.security_name, m.security_name) AS security_name,
               COALESCE(c.sector, m.sector) AS sector, m.market_cap_class, c.weight_pct,
               v.pe, v.pb, c.source
        FROM benchmark_constituents c
        JOIN snap ON c.as_of_date = snap.d
        LEFT JOIN security_master m ON m.isin = c.isin
        LEFT JOIN LATERAL (
            SELECT pe, pb FROM security_valuations sv
            WHERE sv.isin = c.isin AND sv.as_of_date BETWEEN c.as_of_date - 10 AND c.as_of_date
            ORDER BY sv.as_of_date DESC LIMIT 1
        ) v ON TRUE
        WHERE c.benchmark_id = %(bid)s
        ORDER BY c.weight_pct DESC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, {"bid": benchmark_id, "as_of": as_of})
        rows = list(cur.fetchall())
    return {
        "as_of_date": rows[0]["as_of_date"] if rows else None,
        "constituents_source": rows[0]["source"] if rows else None,
        "constituents": rows,
    }
