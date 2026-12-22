from typing import Any

from app.repositories.common import fetch_all


def get_industry_rows(
    sebi_category: str | None, amc_name: str | None, quarters: int
) -> list[dict[str, Any]]:
    """Industry AUM rows of the latest ``quarters`` quarters matching the filters."""
    return fetch_all(
        """
        SELECT period_end, sebi_category, amc_name, aaum_cr, net_flow_est_cr,
               market_change_cr, flow_covered_aaum_cr
        FROM industry_aum_quarterly
        WHERE (%(cat)s::text IS NULL OR sebi_category = %(cat)s)
          AND (%(amc)s::text IS NULL OR amc_name = %(amc)s)
          AND period_end IN (SELECT DISTINCT period_end FROM industry_aum_quarterly
                             ORDER BY period_end DESC LIMIT %(n)s)
        ORDER BY period_end;
        """,
        {"cat": sebi_category, "amc": amc_name, "n": quarters},
    )
