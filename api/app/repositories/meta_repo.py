"""Dataset freshness: latest data date, last refresh time and row counts per dataset."""

from typing import Any

from app.repositories.common import fetch_all, fetch_one

# name -> (description, source, SQL returning as_of_date, updated_at, rows)
_DATASETS: dict[str, tuple[str, str, str]] = {
    "nav_history": (
        "Daily scheme NAVs (rows = schemes with a NAV in the last 400 days)",
        "AMFI NAVAll.txt (daily) + MFapi.in (history)",
        "SELECT MAX(nav_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(DISTINCT scheme_code) AS rows FROM nav_history "
        "WHERE nav_date >= CURRENT_DATE - 400",
    ),
    "benchmark_history": (
        "Benchmark index levels", "Official TRI imports / index-fund proxies",
        "SELECT MAX(price_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM benchmark_history",
    ),
    "fund_metrics": (
        "Pre-computed returns & risk ratios", "Worker nightly pipeline",
        "SELECT MAX(as_of_date) AS as_of_date, MAX(calculated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_metrics_latest",
    ),
    "fund_holdings": (
        "Monthly portfolio disclosures (rows = schemes with holdings)",
        "Holdings API (SEBI monthly disclosures)",
        "SELECT MAX(as_of_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(DISTINCT scheme_code) AS rows FROM fund_holdings",
    ),
    "fund_portfolio_stats": (
        "Portfolio statistics (allocation, style, debt profile)", "Worker monthly analytics",
        "SELECT MAX(as_of_date) AS as_of_date, MAX(calculated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_portfolio_stats",
    ),
    "fund_facts_monthly": (
        "AUM, TER, flows, turnover, debt metrics",
        "AMFI TER disclosure (monthly); factsheet / AMFI imports; holdings API",
        "SELECT MAX(as_of_date) AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_facts_monthly",
    ),
    "fund_ter": (
        "Monthly total expense ratios (rows = plans with a TER in the latest month)",
        "AMFI TER disclosure (monthly, Regular and Direct)",
        "SELECT MAX(as_of_date) AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(DISTINCT scheme_code) FILTER (WHERE as_of_date >= date_trunc('month', "
        "(SELECT MAX(as_of_date) FROM fund_facts_monthly WHERE ter_source = 'AMFI_TER'))) "
        "AS rows FROM fund_facts_monthly WHERE ter_source = 'AMFI_TER'",
    ),
    "fund_aum_quarterly": (
        "Quarterly average AUM (rows = plans in the latest quarter)",
        "AMFI scheme-wise average AUM disclosure (quarterly)",
        "SELECT MAX(period_end) AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) FILTER (WHERE period_end = (SELECT MAX(period_end) FROM fund_aum_quarterly)) "
        "AS rows FROM fund_aum_quarterly",
    ),
    "fund_peer_ranks": (
        "Category peer ranks & quartiles", "Worker monthly analytics",
        "SELECT MAX(period_end) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM fund_peer_ranks",
    ),
    "benchmark_constituents": (
        "Index constituents & weights",
        "Reference import, or derived from proxy index funds' portfolios",
        "SELECT MAX(as_of_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM benchmark_constituents",
    ),
    "security_master": (
        "Security sector / market-cap / rating master",
        "Reference import; market-cap class also derived from index membership",
        "SELECT NULL::date AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) AS rows FROM security_master",
    ),
    "security_valuations": (
        "Security prices, P/E, P/B", "Reference import",
        "SELECT MAX(as_of_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM security_valuations",
    ),
    "fund_managers": (
        "Fund manager assignments", "Reference import",
        "SELECT NULL::date AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_managers",
    ),
    "fund_profile": (
        "Scheme profile (exit load, minimums, documents)", "Reference import + derived lock-ins",
        "SELECT NULL::date AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_profile",
    ),
    "risk_free_rates": (
        "Risk-free rate series",
        "Reference import, else derived from a liquid fund's 91-day yield "
        "(fallback: RISK_FREE_RATE_PCT)",
        "SELECT MAX(rate_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM risk_free_rates",
    ),
    "factor_returns": (
        "Factor return series", "Reference import, else derived from index-proxy spreads",
        "SELECT MAX(return_date) AS as_of_date, NULL::timestamptz AS updated_at, "
        "COUNT(*) AS rows FROM factor_returns",
    ),
    "yield_curve": (
        "Government bond yield curve", "Reference import",
        "SELECT MAX(curve_date) AS as_of_date, MAX(updated_at) AS updated_at, "
        "COUNT(*) AS rows FROM yield_curve",
    ),
    "fund_factor_exposures": (
        "Factor exposures", "Worker monthly analytics",
        "SELECT MAX(as_of_date) AS as_of_date, MAX(calculated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_factor_exposures",
    ),
    "fund_attribution": (
        "Brinson sector attribution", "Worker monthly analytics",
        "SELECT MAX(period_end) AS as_of_date, MAX(calculated_at) AS updated_at, "
        "COUNT(*) AS rows FROM fund_attribution",
    ),
}


def get_dataset_status() -> list[dict[str, Any]]:
    out = []
    for name, (description, source, sql) in _DATASETS.items():
        row = fetch_one(sql) or {}
        out.append(
            {
                "name": name,
                "description": description,
                "source": source,
                "as_of_date": row.get("as_of_date"),
                "updated_at": row.get("updated_at"),
                "rows": int(row.get("rows") or 0),
            }
        )
    return out


def get_latest_job_runs() -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT DISTINCT ON (job_name) job_name, started_at, finished_at, status, details
        FROM job_runs ORDER BY job_name, started_at DESC;
        """
    )


def get_last_successful_runs() -> dict[str, Any]:
    rows = fetch_all(
        """
        SELECT job_name, MAX(finished_at) AS finished_at
        FROM job_runs WHERE status = 'SUCCESS' GROUP BY job_name;
        """
    )
    return {r["job_name"]: r["finished_at"] for r in rows}
