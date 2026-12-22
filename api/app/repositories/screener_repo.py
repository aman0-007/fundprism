from typing import Any

from app.core.db import get_connection

_ALLOWED_SORT_COLUMNS = {
    "ret_1m": "m.ret_1m",
    "ret_3m": "m.ret_3m",
    "ret_6m": "m.ret_6m",
    "ret_1y": "m.ret_1y",
    "ret_2y": "m.ret_2y",
    "ret_3y": "m.ret_3y",
    "ret_5y": "m.ret_5y",
    "ret_7y": "m.ret_7y",
    "ret_10y": "m.ret_10y",
    "ter_pct": "f.total_cost_pct",
    "max_drawdown_3y": "m.max_drawdown_3y",
    "std_dev_3y": "m.std_dev_3y",
    "alpha_3y": "m.alpha_3y",
    "sharpe_3y": "m.sharpe_3y",
    "sortino_3y": "m.sortino_3y",
    "max_drawdown": "m.max_drawdown",
    "upside_capture_3y": "m.upside_capture_3y",
    "downside_capture_3y": "m.downside_capture_3y",
    "aum_cr": "f.aum_cr",
    "ber_pct": "f.ber_pct",
    "treynor_3y": "m.treynor_3y",
    "information_ratio_3y": "m.information_ratio_3y",
    "tracking_error_3y": "m.tracking_error_3y",
    "beta_3y": "m.beta_3y",
    "r_squared_3y": "m.r_squared_3y",
}


def query_screener(
    category: str | None = None,
    amc_name: str | None = None,
    sebi_category: str | None = None,
    plan_type: str = "DIRECT",
    option_type: str = "GROWTH",
    only_with_metrics: bool = True,
    sort_by: str = "ret_3y",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    conditions = ["f.is_active = TRUE"]
    params: list[Any] = []

    if plan_type:
        conditions.append("f.plan_type = %s")
        params.append(plan_type.upper())
    if option_type:
        conditions.append("f.option_type = %s")
        params.append(option_type.upper())
    if category:
        conditions.append("f.category ILIKE %s")
        params.append(f"%{category}%")
    if amc_name:
        conditions.append("f.amc_name ILIKE %s")
        params.append(f"%{amc_name}%")
    if sebi_category:
        conditions.append("f.sebi_category = %s")
        params.append(sebi_category)
    if only_with_metrics:
        conditions.append("m.scheme_code IS NOT NULL")

    where_clause = " AND ".join(conditions)
    sort_col = _ALLOWED_SORT_COLUMNS.get(sort_by, "m.ret_3y")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    count_sql = f"""
        SELECT COUNT(*) AS total
        FROM funds f
        LEFT JOIN fund_metrics_latest m ON f.scheme_code = m.scheme_code
        WHERE {where_clause};
    """
    data_sql = f"""
        SELECT
            f.scheme_code, f.parent_fund_id, f.scheme_name, f.amc_name,
            f.category, f.plan_type, f.option_type, f.is_passive,
            f.aum_cr, f.ber_pct, f.total_cost_pct AS ter_pct, f.sebi_category,
            m.as_of_date, m.ret_1m, m.ret_3m, m.ret_6m, m.ret_1y, m.ret_2y, m.ret_3y,
            m.ret_5y, m.ret_7y, m.ret_10y,
            m.std_dev_3y, m.beta_3y, m.alpha_3y, m.sharpe_3y,
            m.sortino_3y, m.r_squared_3y, m.max_drawdown, m.max_drawdown_3y,
            m.upside_capture_3y, m.downside_capture_3y,
            m.treynor_3y, m.information_ratio_3y, m.tracking_error_3y
        FROM funds f
        LEFT JOIN fund_metrics_latest m ON f.scheme_code = m.scheme_code
        WHERE {where_clause}
        ORDER BY {sort_col} {direction} NULLS LAST
        LIMIT %s OFFSET %s;
    """

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(count_sql, params)
        total = int(cur.fetchone()["total"])

        cur.execute(data_sql, [*params, limit, offset])
        items = list(cur.fetchall())

    return total, items


def search_funds(query: str, limit: int = 15) -> list[dict[str, Any]]:
    sql = """
        SELECT scheme_code, parent_fund_id, scheme_name, amc_name, category, plan_type, option_type
        FROM funds
        WHERE is_active = TRUE
          AND (scheme_name ILIKE %s OR amc_name ILIKE %s)
        ORDER BY
            CASE WHEN plan_type = 'DIRECT' AND option_type = 'GROWTH' THEN 0 ELSE 1 END,
            scheme_name ASC
        LIMIT %s;
    """
    pattern = f"%{query.strip()}%"
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (pattern, pattern, limit))
        return list(cur.fetchall())


def get_screener_filters() -> dict[str, list[str]]:
    sebi_sql = """
        SELECT DISTINCT sebi_category
        FROM funds
        WHERE is_active = TRUE AND sebi_category IS NOT NULL
        ORDER BY sebi_category ASC;
    """
    cat_sql = """
        SELECT DISTINCT category
        FROM funds
        WHERE is_active = TRUE AND category IS NOT NULL
        ORDER BY category ASC;
    """
    amc_sql = """
        SELECT DISTINCT amc_name
        FROM funds
        WHERE is_active = TRUE AND amc_name IS NOT NULL
        ORDER BY amc_name ASC;
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(cat_sql)
        categories = [r["category"] for r in cur.fetchall()]
        cur.execute(amc_sql)
        amcs = [r["amc_name"] for r in cur.fetchall()]
        cur.execute(sebi_sql)
        sebi_categories = [r["sebi_category"] for r in cur.fetchall()]
    return {"categories": categories, "amcs": amcs, "sebi_categories": sebi_categories}