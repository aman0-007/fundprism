# Reference data drop folder

Files placed here are imported by the nightly pipeline (`services.reference_import.sync_reference_data`)
or on demand:

```bash
docker compose --profile tools run --rm worker python -m jobs.import_reference_data --list
docker compose --profile tools run --rm worker python -m jobs.import_reference_data benchmark_tri data/reference/benchmark_tri_nifty500.csv --source NSE
docker compose --profile tools run --rm worker python -m jobs.import_reference_data --sync
```

* File name must start with the dataset name (`fund_facts_2026_11.csv`) or sit in a folder
  named after it (`fund_facts/2026-11.csv`). CSV (header row) or JSON (array of objects).
* Each distinct file content is imported once (`reference_imports` ledger); use `--force` to re-import.
* Remote sources can be configured with `REFERENCE_FEEDS`, e.g.
  `{"risk_free_rates": ["https://…/tbill.csv"], "fund_facts": ["https://…/facts.json"]}`.
* Units: `*_pct` = percent (1.25 means 1.25 %), `*_cr` = INR crore, `*_yrs` = years.
  Dates: `YYYY-MM-DD`, `DD-MM-YYYY`, `DD-Mon-YYYY` or `DD/MM/YYYY`.
* A file with more than 5 % invalid rows is rejected as a whole.

| Dataset | Key columns | Feeds |
|---|---|---|
| `benchmark_tri` | `code, name, date, value` (+ `asset_class`, `kind` TRI/PRICE) | NAV vs benchmark, capture, alpha/beta, rolling risk, excess heatmap |
| `benchmark_constituents` | `code, as_of_date, isin, weight_pct` (+ `security_name, sector`) | sector vs benchmark, attribution, benchmark P/E-P/B |
| `security_master` | `isin` (+ `sector, industry, market_cap_class, instrument_type, issuer, credit_rating, maturity_date, coupon_pct`) | sector, market-cap split, credit/maturity, issuer exposure |
| `security_valuations` | `isin, date` (+ `close_price, market_cap_cr, pe, pb`) | style box, P/E-P/B, attribution |
| `fund_facts` | `scheme_code, as_of_date` (+ `aum_cr, ter_pct, net_flow_cr, gross_inflow_cr, gross_outflow_cr, turnover_pct, ytm_pct, modified_duration_yrs, macaulay_duration_yrs, avg_maturity_yrs, portfolio_pe, portfolio_pb`) | AUM, flows, TER, turnover, duration/YTM trends |
| `fund_managers` | `scheme_code` or `parent_fund_id`, `manager_name, start_date` (+ `end_date, role`) | manager tenure / changes |
| `fund_profile` | `scheme_code` (+ `launch_date, exit_load_*, min_sip_amount, min_lumpsum_amount, lock_in_years, official_benchmark, sid_url, kim_url, riskometer, tax_treatment, merged_into_scheme_code`) | regulatory, cost, investor-fit fields; official benchmark mapping |
| `risk_free_rates` | `date, rate_pct` | Sharpe, Sortino, alpha, Treynor |
| `factor_returns` | `factor_code, date, return_pct` (+ `frequency` D/M) | factor exposure |
| `yield_curve` | `date, maturity_yrs, yield_pct` | government bond yield curve |

## Benchmark codes used by the mapping rules

Load official series with these codes so the SEBI-category rules (`domain/benchmarks.py`) pick them up:
`NIFTY50_TRI`, `NIFTY100_TRI`, `NIFTY500_TRI`, `NIFTY_NEXT50_TRI`, `NIFTY_LARGEMIDCAP250_TRI`,
`NIFTY_MIDCAP150_TRI`, `NIFTY_SMALLCAP250_TRI`, `NIFTY500_MULTICAP_502525_TRI`, `SENSEX_TRI`,
`CRISIL_HYBRID_35_65_AGGRESSIVE_TRI`, `CRISIL_HYBRID_50_50_MODERATE_TRI`,
`CRISIL_HYBRID_85_15_CONSERVATIVE_TRI`, `NIFTY_EQUITY_SAVINGS_TRI`, `NIFTY50_ARBITRAGE_TRI`,
`CRISIL_LIQUID_OVERNIGHT_TRI`, `CRISIL_LIQUID_DEBT_TRI`, `CRISIL_MONEY_MARKET_TRI`,
`CRISIL_ULTRA_SHORT_DURATION_TRI`, `CRISIL_LOW_DURATION_TRI`, `CRISIL_SHORT_DURATION_TRI`,
`CRISIL_MEDIUM_DURATION_TRI`, `CRISIL_MEDIUM_TO_LONG_DURATION_TRI`, `CRISIL_LONG_DURATION_TRI`,
`CRISIL_DYNAMIC_BOND_TRI`, `CRISIL_CORPORATE_BOND_TRI`, `CRISIL_CREDIT_RISK_TRI`,
`CRISIL_BANKING_PSU_TRI`, `CRISIL_DYNAMIC_GILT_TRI`, `CRISIL_10Y_GILT_TRI`.

Loading an official series for `NIFTY50_TRI`, `NIFTY_MIDCAP150_TRI` or `NIFTY_SMALLCAP250_TRI`
replaces the index-fund proxy currently stored under that code.
