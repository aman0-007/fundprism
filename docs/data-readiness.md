# FundPrism: Data Readiness for `CHARTS.md`

_Updated 2026-12-22 (third pass). Baseline commit `374d705`. Scope: `db/`, `worker/`, `api/`. Frontend, `CHARTS.md` and `BACKEND_GUIDE.md` were not changed, so the operational notes (jobs, env vars, imports) are recorded here in section 6._

**What this pass did**
1. **Re-graded every item against the data actually in the database**, not only against code paths. The derived-reference layer (migration `0004`), added after the previous update of this file, moved several items from "Ready (import)" to "Ready (derived)".
2. **Fixed the Partial items**: #39 AUM Growth, #40 Net Inflow/Outflow, S13 AUM, S14 Inflow/outflow, S23 AMC reputation.
3. **Added the missing source**: the previous version listed #41 Expense Ratio Trend and S10 as Ready, but **no expense-ratio data existed**. The holdings API returns `expense_ratio: null` for every scheme, and `fund_facts_monthly` had 0 rows. TER now comes from AMFI's monthly disclosure (migration `0005`).

_Verification ran against the **local development** stack only (`mf_db`, `mf_redis`, `mf_api`; `APP_ENV=development`):_
- _Migration `0005` was applied; its down and up scripts were also run inside a rolled-back transaction._
- _`jobs.amfi_disclosures --full` was run against amfiindia.com: 66 AAUM quarters (354,753 rows) and 37 TER months (191,883 plan rows), with 0 failures._
- _A full `jobs.nightly_pipeline` run was repeated afterwards: SUCCESS, 4,061 funds, 0 errors. The AMFI step was an incremental no-op._
- _Worker: `ruff` clean, 45 tests pass. API: `ruff` clean, 21 tests pass._
- _A sweep of all 34 GET paths returned 200. No field or path was removed, and the new fields are optional._

_No production system was touched._

**Local-data caveats**
- Holdings were synced for only **13 schemes** locally. The portfolio items (#12–#15, #28–#38) are verified on those 13. A full `jobs.monthly_holdings` run covers every Direct Growth scheme the source returns.
- Benchmarks are mapped for **995 of 4,116** active Growth plans. The rest are mostly debt, hybrid and FoF categories, which need a `benchmark_tri` import (section 6).

## Status key

Each chart and supporting item has exactly one status:

- **Ready**: stored or computed, refreshed by a job from an automated source, and served by an endpoint in a chart-ready shape (with `as_of_date` and `source`).
- **Ready (derived)**: refreshed automatically, but computed inside the worker from data the pipeline already has, as an approximation of the official series. Examples: index-fund proxies, a liquid-fund risk-free rate, factor spreads from index proxies, and cap classes from index membership. Rows are labelled `DERIVED_*`. An import of the official data replaces them automatically and is never overwritten.
- **Ready (import)**: the pipeline, storage and endpoint are complete, but values appear only after the named reference dataset is loaded. There is no free automated feed for these vendor or official files. Section 6 describes how to load them: a drop folder, a CLI, or `REFERENCE_FEEDS` URLs.
- **Partial**: a usable chart exists, but with a remaining limitation stated in the notes.
- **Missing**: no path at all.

`*` = computed against index-fund **proxies** (`is_proxy=true` in the API) where no official TRI is loaded.
`†` = an **estimate**, labelled as such in the API (no official scheme-level figure is published).

**Shorthand**

| Short | Meaning |
|---|---|
| `0003` / `0004` / `0005` | `db/migrations/000N_*.up.sql` (all additive; each `.down.sql` reverses it) |
| `nightly` | `worker/jobs/nightly_pipeline.py`. Steps: fund master → reference sync → **AMFI disclosures (incremental)** → index proxies → benchmark mapping → NAV ingest → gap repair → benchmarks + derived risk-free rate → fund analytics |
| `amfi` | `worker/jobs/amfi_disclosures.py` (service `worker/services/amfi_disclosures.py`, client `worker/ingest/amfi_disclosures.py`) |
| `monthly analytics` | `worker/jobs/monthly_analytics.py`. Steps: peers, portfolio (+ derived constituents and cap classes), factors (+ derived factor returns), attribution |
| `holdings job` | `worker/jobs/monthly_holdings.py` |
| `backfill` | `worker/jobs/backfill_history.py` |
| `import` | `worker/jobs/import_reference_data.py` + `worker/services/reference_import.py` (datasets in `worker/ingest/reference_data.py`) |
| `derived` | `worker/services/derived_reference.py` + `worker/calculators/derived_reference.py` |
| `/funds/{c}/…` | `api/app/routes/funds.py`, `fund_performance.py`, `fund_portfolio.py`, `fund_facts.py` |

---

## 1. Summary

| | 12-21 audit | Previous update | **Now** |
|---|---|---|---|
| **Ready** | 9 | 22 | **25**: #1, #3, #4, #5, #6, #7, #8, #10, #11, #12, #16, #17, #18, #20, #23, #26, #32, #33, #35, #39, #40†, #41, #2\*, #9\*, #19\* |
| **Ready (derived)** | n/a | n/a | **5**: #14, #21\*, #22\*, #27\*, #31 |
| **Ready (import)** | n/a | 17 | **11**: #13, #15, #24, #25, #28, #29, #30, #34, #36, #37, #38 |
| **Partial** | 20 | 2 | **0** |
| **Missing** | 12 | 0 (but #41 had no data source) | **0** |

**Priority shortlist (`CHARTS.md` Part 5):**
- Rolling Returns: **Ready**, with benchmark and category-median overlays.
- Drawdown: **Ready**.
- Risk-Return Scatter: **Ready**.
- Up/Down Capture: **Ready\*** on proxies; a `benchmark_tri` import upgrades it to TRI.
- Expense Ratio: **Ready**. AMFI monthly TER covers Direct and Regular plans: 3,950 of 4,116 active Growth plans locally, with 37 months of history (Dec 2023 – Dec 2026).
- Fund Manager Tenure: **Ready (import)** with `fund_managers`. No free automated source exists.

### What changed in this pass

| Item | Before | Now |
|---|---|---|
| #39 AUM Growth, S13 | **Partial**. The only automated AUM was the holdings API's `snapshot.aum_crores`, kept off behind `HOLDINGS_AUM_UNIT` because its unit was unverified. | **Ready.** AMFI scheme-wise **average AUM** is loaded per plan, every calendar quarter since Apr–Jun 2010 (`fund_aum_quarterly`). Values are published in ₹ lakh and stored in ₹ crore. `GET /funds/{c}/aum-history` returns the plan's and the whole fund's AAUM. `funds.aum_cr` now carries the latest figure with `aum_as_of_date` and `aum_source`, so the existing screener `aum_cr` sort and fund-detail field are populated for the first time. |
| #40 Net Inflow/Outflow, S14 | **Partial**. Reported flows existed only via import, and the estimate needed AUM. | **Ready†.** `/aum-history` returns `net_flow_est_cr = AAUM_q − AAUM_q-1 × (avg NAV_q / avg NAV_q-1)` and the matching `market_change_cr`, per plan and summed per fund. Averages are used on both sides because AMFI publishes quarterly averages. AMFI does not publish scheme-level gross flows; a `fund_facts` import still fills `net_flow_cr` and `gross_*` in `/facts/history`. |
| #41 Expense Ratio Trend, S10 | **Listed Ready, but no data.** The holdings API sends `expense_ratio: null`, so `fund_facts_monthly` had 0 rows and Regular TER needed an import. | **Ready.** The AMFI TER disclosure (monthly; Regular and Direct side by side) is reduced to the last published value of each month. It is stored in `fund_facts_monthly.ter_pct` with `ter_source='AMFI_TER'`, for every plan and option of the scheme. `funds.ber_pct` now holds the base expense ratio and `total_cost_pct` the total TER, with `ter_as_of_date`. `/profile.costs` gives Direct vs Regular, `ter_as_of_date`, `ter_source` and `base_expense_ratio_pct`. |
| S23 AMC reputation | **Partial**: fund count, summed AUM, oldest NAV. | **Ready** as an **objective scorecard** (no composite score). `/profile.amc` adds the AMC's latest AAUM, rank among AMCs, industry share, 1-year AAUM growth, the share of its Direct plans in the top half and top quartile of their category on trailing 3Y returns, and average Direct/Regular TER. |
| #14, #21, #22, #27, #31 | Ready (import) | **Ready (derived)**, from the `0004` derived layer (section 4). |
| #19 Excess Return Heatmap | Ready (import) | **Ready\***: the same proxy basis as #2. |

---

## 2. Chart table

| # | Chart | Endpoint(s) | Stored in / computed by | Status | Notes / remaining limits |
|---|---|---|---|---|---|
| 1 | NAV vs Median / Moving Average | `/funds/{c}/nav?period=…` or `start_date&end_date` | `nav_history`; `nightly` + `backfill` | **Ready** | Periods are measured back from the latest NAV. MA is computed client-side. |
| 2 | NAV vs Benchmark (Growth of ₹10,000) | `/funds/{c}/benchmark-comparison.growth_of_10000` | `benchmark_history` + mapping in `nightly` | **Ready\*** | Rebased server-side. 13 indices have proxies (Nifty 50/100/500, Next 50, Midcap 150, Smallcap 250 and factor indices). 995 of 4,116 active Growth plans are mapped; debt and hybrid need a `benchmark_tri` import. |
| 3 | Rolling Returns 1Y/3Y/5Y | `/charts`; `/benchmark-comparison.rolling` | `fund_chart_series`, `benchmark_chart_series`, `category_return_stats` | **Ready** | Category median is the quarter-end median within the same plan type. |
| 4 | Calendar-Year Returns | `/benchmark-comparison.calendar_returns` | `nightly` + `monthly analytics` | **Ready** | No category median for a YTD bar. |
| 5 | SIP Returns / XIRR | `/tools/backtest` | on request | **Ready** | IDCW and Bonus options are rejected. |
| 6 | Drawdown | `/charts.drawdown` | `nightly` | **Ready** | Weekly points carry the week's actual last trading date. |
| 7 | Rolling Volatility | `/analytics.rolling_volatility_1y` | on request | **Ready** | |
| 8 | Return Distribution | `/analytics.return_distribution` | on request | **Ready** | Monthly returns in 20 bins. |
| 9 | Up/Down Capture | `/funds/{c}.metrics`, `/peers`, `/screener` | `nightly` (`risk.py`) | **Ready\*** | Requires a full 3Y window. Same benchmark basis as #2. |
| 10 | Risk-Return Scatter | `/funds/{c}/peers` or `/screener?sebi_category=` | `fund_metrics_latest` | **Ready** | |
| 11 | Quartile Rank Over Time | `/funds/{c}/peer-ranks?metric=TRAILING_1Y|3Y|5Y` | `fund_peer_ranks` (`monthly analytics`) | **Ready** | Populated: 102,692 rows locally after the backfill. Groups need ≥ `MIN_PEER_GROUP_SIZE` (5). |
| 12 | Asset Allocation | `/portfolio.asset_allocation`, `is_complete`, `weight_sum_pct` | `fund_portfolio_stats` | **Ready** | Incomplete disclosures are flagged, not hidden. |
| 13 | Sector Allocation vs Benchmark | `/portfolio.sectors`, `sector_coverage_pct` | holdings + `security_master` + `benchmark_constituents` | **Ready (import)** | Benchmark constituents are now derived from proxy index funds. **Sector labels** are still missing: the holdings source sends none (`sector_coverage_pct` = 0) and AMFI does not publish them. Needs `security_master.sector` (see section 6, next data). |
| 14 | Market-Cap Split | `/portfolio.market_cap` | `security_master.market_cap_class` (`DERIVED_INDEX_MEMBERSHIP`) | **Ready (derived)** | Large = Nifty 100, Mid = Midcap 150 (from derived constituents), other `INE…` equities = Small (SEBI rank > 250). 516 ISINs locally; for example 122639 has 4.18% unclassified (foreign stocks). An import of AMFI's semi-annual list overrides it. |
| 15 | Credit Rating & Maturity Profile | `/portfolio.credit_ratings`, `maturity_profile` | holdings fields or `security_master` | **Ready (import)** | Sovereign paper is `SOV` automatically. Other ratings and maturities need the holdings source or `security_master`. |
| 16 | Monthly Returns Heatmap | `/charts.monthly_heatmap` | `nightly` | **Ready** | |
| 17 | Quartile Rank Heatmap | `/categories/{c}/quartile-heatmap?plan_type&years` | `fund_peer_ranks` (CAL_YEAR) | **Ready** | Populated locally. |
| 18 | Correlation Heatmap | `/tools/correlation?scheme_codes&benchmark_ids&period` | on request | **Ready** | Benchmarks can be included as "assets". |
| 19 | Excess Return Heatmap | `/benchmark-comparison.monthly_excess` | `fund_chart_series` + `benchmark_chart_series` | **Ready\*** | Same basis as #2. |
| 20 | Holdings Overlap Heatmap | `/tools/overlap-matrix?scheme_codes=` (2–10); `/tools/overlap` | on request | **Ready** | Equity ISINs only by default. |
| 21 | Rolling Sharpe / Alpha | `/funds/{c}/rolling-risk` | `nightly` (`calculators/rolling_risk.py`) | **Ready (derived)\*** | Risk-free rate is derived month by month from a liquid fund's 91-day yield (`DERIVED_LIQUID_FUND`, 2006 to today). The value used is in the response. Alpha uses the proxy benchmark. |
| 22 | Rolling Beta | `/rolling-risk.rolling_beta_3y` | `nightly` | **Ready (derived)\*** | Same as #21. |
| 23 | VaR / CVaR | `/analytics.var_metrics` | on request | **Ready** | |
| 24 | Tracking Error | `/rolling-risk.rolling_tracking_error_1y`; `metrics.tracking_error_1y/3y` | `nightly` | **Ready (import)** | Meaningful only against the **exact** index TRI. Against a proxy it measures fund-vs-fund difference. |
| 25 | Stress Test | `/analytics.stress_scenarios` | on request | **Ready (import)** | The 2020 and 2022 windows work today on proxies. The 2008 window needs a TRI imported back to 2007, because proxies start in 2013. |
| 26 | Recovery Time | `/analytics.drawdown_episodes` | on request | **Ready** | |
| 27 | Up vs Down Capture Scatter | `/funds/{c}/peers` | `fund_metrics_latest` | **Ready (derived)\*** | Same basis as #9. |
| 28 | Style Box | `/portfolio.style_box{size,value}` | `fund_portfolio_stats` | **Ready (import)** | The **size** axis is automatic (derived cap classes). The **value/growth** axis needs P/E-P/B from `security_valuations`. |
| 29 | Style Drift | `/portfolio/history[style_size,style_value]` | same | **Ready (import)** | As #28. Size drift accrues from the monthly holdings runs. |
| 30 | Performance Attribution | `/funds/{c}/attribution?months=` | `fund_attribution` (Brinson-Fachler) | **Ready (import)** | 0 rows locally. Needs sectors (#13) and prices (`security_valuations`); constituents are now derived. No timing effect, because disclosures are monthly. |
| 31 | Factor Exposure | `/funds/{c}/factor-exposure` | `fund_factor_exposures` (OLS, 36-month window, t-stats) | **Ready (derived)** | Six factors (MKT_RF, SMB, HML, WML, QMJ, BAB) are derived as index-proxy spreads (`factor_sources` in the response). History starts 2013 for MKT_RF and 2019–2023 for the others. 1,328 exposure rows locally. Imported factor series (for example IIM-A) replace them per factor. |
| 32 | Top-10 Concentration Trend | `/portfolio/history[top10_pct,n_equity_holdings]` | `fund_portfolio_stats` | **Ready** | History starts with the first holdings run. |
| 33 | Turnover Trend | `/portfolio/history[turnover_est_monthly_pct,turnover_reported_pct]` | stats + `fund_facts_monthly` | **Ready** | The estimate (½·Σ\|Δw\|) needs two consecutive disclosures (one exists locally). The reported ratio comes from a `fund_facts` import. |
| 34 | P/E & P/B vs Benchmark | `/portfolio.valuation` | stats / facts + constituents | **Ready (import)** | Needs `security_valuations` or factsheet P/E-P/B. |
| 35 | Cash Holding Trend | `/portfolio/history[cash_pct]` | `fund_portfolio_stats` | **Ready** | |
| 36 | Yield Curve Positioning | `/portfolio.maturity_profile`, `debt_metrics` | holdings / `security_master` / facts | **Ready (import)** | |
| 37 | Duration Trend | `/portfolio/history[modified_duration_yrs,…]` | `fund_facts_monthly` | **Ready (import)** | Durations can't be derived from monthly holdings; they need the factsheet import. |
| 38 | Credit Exposure by Issuer | `/portfolio.issuers` (top 15) | holdings `issuer`, `security_master` | **Ready (import)** | Government of India and State Government issuers are derived from ISINs. |
| 39 | AUM Growth | **`/funds/{c}/aum-history[aaum_cr, fund_aaum_cr, fund_aaum_change_pct]`**; `/funds/{c}.aum_cr` | `fund_aum_quarterly` (`amfi`; `nightly` incremental) | **Ready** | Quarterly **average** AUM since Apr–Jun 2010, per plan and for the whole fund. 354,753 rows over 66 quarters locally. Granularity is quarterly; a month-end series still needs a `fund_facts` import and is served by `/facts/history`. |
| 40 | Net Inflow / Outflow | **`/aum-history[net_flow_est_cr, market_change_cr, fund_net_flow_est_cr]`**; `/facts/history[net_flow_cr,…]` | derived on request from `fund_aum_quarterly` + `nav_history` | **Ready†** | AUM change split into flow and market move. Holes in the NAV history or a missing quarter leave a point empty rather than guessed. Reported flows come only from an import. |
| 41 | Expense Ratio Trend | `/funds/{c}/facts/history[ter_pct, ter_source]`; `/profile.costs` | `fund_facts_monthly` (`amfi`, `ter_source='AMFI_TER'`) | **Ready** | Monthly, Direct and Regular, every plan and option. 37 months loaded locally (running month + 36 closed months by default via `AMFI_TER_HISTORY_MONTHS`; AMFI has data from 2018). Scheme names are matched to plans; the match rate and ambiguity handling are in section 5. |

---

## 3. Supporting data (`CHARTS.md` Part 4)

| # | Item | Where | Status | Notes |
|---|---|---|---|---|
| S1 | Sharpe | `metrics.sharpe_3y`, `/rolling-risk` | **Ready (derived)** | Risk-free rate from the derived liquid-fund series (an import replaces it), exposed as `metrics.risk_free_rate_pct`. |
| S2 | Sortino | `metrics.sortino_3y` | **Ready (derived)** | As S1. |
| S3 | Treynor | `metrics.treynor_3y` | **Ready\*** | Needs beta, so a benchmark. |
| S4 | Alpha | `metrics.alpha_3y`, `/rolling-risk` | **Ready\*** | |
| S5 | Beta | `metrics.beta_3y` | **Ready\*** | |
| S6 | R-squared | `metrics.r_squared_3y` | **Ready\*** | |
| S7 | Information ratio | `metrics.information_ratio_3y` | **Ready\*** | |
| S8 | Standard deviation | `metrics.std_dev_3y` | **Ready** | |
| S9 | Max drawdown | `metrics.max_drawdown` | **Ready** | |
| S10 | Expense ratio Direct vs Regular | `/profile.costs{ter_pct, ter_direct_pct, ter_regular_pct, ter_as_of_date, ter_source, base_expense_ratio_pct}` | **Ready** | AMFI TER (was: Direct from holdings, which turned out to be empty; Regular by import). |
| S11 | Exit load | `/profile.costs.exit_load_*` | **Ready (import)** | `fund_profile` |
| S12 | Turnover ratio | `/profile.costs.turnover_pct`, `/portfolio` | **Ready** | Estimate automatic; reported value from import. |
| S13 | AUM | `/funds/{c}.aum_cr`, `aum_as_of_date`, `aum_source`; `/aum-history` | **Ready** | `aum_source=AMFI_AAUM` means a quarterly average as of the quarter end. A newer month-end import wins automatically. 3,968 of 4,116 active Growth plans have AUM locally. |
| S14 | Inflow/outflow | `/aum-history` | **Ready†** | See #40. |
| S15 | Top-10 % | `/portfolio.top10_pct` | **Ready** | Excludes cash. |
| S16 | Number of stocks | `/portfolio.n_equity_holdings` | **Ready** | |
| S17–S20 | YTM, modified/Macaulay duration, average maturity | `/portfolio.debt_metrics`, `/portfolio/history` | **Ready (import)** | `source` says FACTSHEET or HOLDINGS. |
| S21 | Credit quality | `/portfolio.credit_ratings` | **Ready (import)** | Buckets: SOV, AAA (incl. A1+), AA, A, BELOW_A, UNRATED. |
| S22 | Manager tenure / track record / changes | `/funds/{c}/managers` | **Ready (import)** | `fund_managers`. No free structured source exists; AMFI and SEBI publish managers only inside SID/factsheet PDFs. |
| S23 | AMC reputation | `/profile.amc{aaum_cr, aaum_rank, amc_count, industry_share_pct, aaum_growth_1y_pct, top_half_3y_pct, top_quartile_3y_pct, ranked_funds_3y, avg_ter_direct_pct, avg_ter_regular_pct, fund_count, oldest_nav_date}` | **Ready** | Objective scorecard: size, growth, breadth of peer-relative performance, and cost. A subjective "reputation" score is deliberately not computed (section 7). |
| S24 | SEBI riskometer | `/funds/{c}.riskometer`, `/profile` | **Ready (import)** | `fund_profile.riskometer` updates `funds`. |
| S25 | SEBI category | `/funds/{c}.sebi_category`, `/categories` | **Ready** | |
| S26 | Benchmark | `/funds/{c}.benchmark`, `benchmark_source`, `/profile.official_benchmark` | **Ready (import)** | The official SID benchmark comes from `fund_profile`; otherwise category or passive rules apply. |
| S27 | SID & KIM | `/profile.sid_url/kim_url` | **Ready (import)** | |
| S28 | Tax treatment | `/funds/{c}.tax_treatment`, `/profile.tax.treatment` | **Ready** | Derived where the category is unambiguous; Hybrid/FoF need an import. |
| S29 | LTCG/STCG holding periods | `/profile.tax` | **Ready** | Static rules table (`api/app/services/tax_rules.py`, effective 2024-07-23). |
| S30 | Investor horizon | `/profile.investor_fit.suggested_min_horizon_years` | **Ready** | Category heuristic, labelled as such. |
| S31 | Min SIP / lump sum | `/profile.investor_fit` | **Ready (import)** | |
| S32 | Lock-in | `/profile.investor_fit.lock_in_years` | **Ready** | Derived for ELSS (3 years), Retirement and Children's funds (5 years). |
| — | Launch date | `/profile.launch_date`, `launch_date_source` | **Ready** | Falls back to the first stored NAV. |
| — | Data freshness | `/api/v1/data-status` | **Ready** | Now also lists `fund_aum_quarterly` and `fund_ter`, and the `amfi_disclosures` job. Not cached. |

---

## 4. Data inputs and refresh

| Input | Table(s) | Filled by | Frequency | Source |
|---|---|---|---|---|
| Daily NAV, all plans | `nav_history` | `nightly` (ingest + gap repair); `backfill` | Daily | AMFI `NAVAll.txt`; MFapi.in |
| Quarantined NAV jumps | `nav_anomalies` | `nightly` | Daily | — |
| Scheme master, plan/option, SEBI category, active flag | `funds` | `nightly` → `sync_fund_master` | Daily | AMFI + `domain/taxonomy.py` |
| **Scheme average AUM** | **`fund_aum_quarterly`** → `funds.aum_cr/aum_as_of_date/aum_source` | **`amfi`** (full history); `nightly` (latest `AMFI_AAUM_RECENT_YEARS` FYs, only quarters not yet loaded) | Quarterly (published ~1 month after quarter end) | AMFI `api/average-aum-schemewise` (₹ lakh, keyed by AMFI code) |
| **Expense ratios (TER)** | **`fund_facts_monthly.ter_pct`, `ter_source`** → `funds.ber_pct/total_cost_pct/ter_as_of_date` | **`amfi`** (`AMFI_TER_HISTORY_MONTHS`); `nightly` (running month every `AMFI_TER_REFRESH_DAYS`, plus `AMFI_TER_RECENT_MONTHS` closed months until final) | Monthly (published daily) | AMFI `api/populate-te-rdata-revised` (Excel; scheme names matched to AMFI codes) |
| AMFI load ledger | **`amfi_disclosure_loads`** | `amfi` | — | — |
| Benchmarks | `benchmarks`, `benchmark_history`, `benchmark_chart_series` | `seed`, `derived` (`ensure_index_proxies`: 13 proxy indices), `nightly`, `import benchmark_tri` | Daily / on import | MFapi.in proxies; NSE/CRISIL/BSE TRI files |
| Scheme → benchmark | `funds.benchmark_id`, `benchmark_source` | `services/benchmark_mapping.py` | Daily + after imports | Rules + `fund_profile.official_benchmark` |
| Index constituents | `benchmark_constituents` (`source`) | `derived` from proxy index funds' latest disclosure (`DERIVED_PROXY_HOLDINGS`; 9 indices locally); `import` wins | Monthly / on import | Holdings; index provider |
| Risk-free rate | `risk_free_rates` | `derived` (`DERIVED_LIQUID_FUND`, month-end 91-day yield of the longest-running liquid fund); `import` wins | Daily | Liquid-fund NAV; e.g. 91-day T-bill |
| Holdings | `fund_holdings` | `holdings job` (Direct Growth) | Monthly | Holdings API |
| Security reference | `security_master` (cap class `DERIVED_INDEX_MEMBERSHIP`), `security_valuations` | `derived` (cap class), `import` (sector, rating, prices) | Monthly / on import | Index membership; AMFI cap list, vendor, exchange |
| Portfolio statistics | `fund_portfolio_stats` | `monthly analytics` | Monthly | Derived |
| Fund facts (month-end) | `fund_facts_monthly` | `amfi` (TER), `holdings job`, `import fund_facts` (COALESCE merge) | Monthly | AMFI, holdings API, factsheets |
| Managers, profile | `fund_managers`, `fund_profile` | `import`; `nightly` derives lock-ins | On import | AMC/SID data |
| Factor returns | `factor_returns` → `fund_factor_exposures` | `derived` (`DERIVED_INDEX_PROXY`) or `import` → `monthly analytics` | Monthly | Index proxies; e.g. IIM-A |
| Peer ranks, category stats | `fund_peer_ranks`, `category_return_stats` | `monthly analytics` | Monthly | Derived |
| Attribution | `fund_attribution` | `monthly analytics` | Monthly | Derived |
| Metric history | `fund_metrics_history` | `nightly` | Daily (one row per month) | Stored, not yet exposed |
| Job bookkeeping | `job_runs`, `reference_imports`, `amfi_disclosure_loads` | every job / import | — | — |

---

## 5. Issues and findings

**From the 2026-12-21 audit.** I-1 to I-9 and I-11 to I-21 stay as recorded in the previous update (fixed or flagged; I-17 unchanged by design). Changes in this pass:

| ID | Issue | Resolution |
|---|---|---|
| I-10 | AUM disabled; TER overwritten; as-of guessed | **Closed.** AUM and TER now come from AMFI. The holdings API's `snapshot.aum_crores` was checked against AMFI: for 122639 (Parag Parikh Flexi Cap, Nov 2026) the source sends 23,931,408.93. Read as ₹ lakh that is ₹2.39 lakh crore, about 1.7× the fund's AMFI AAUM (₹1.41 lakh crore for both plans in Apr–Jun 2026). No constant unit makes it correct, so **keep `HOLDINGS_AUM_UNIT=none`**. The source's `expense_ratio` is `null`. |

**Found during this pass**
- **Expense-ratio data was missing although marked Ready (#41, S10).** Fixed with the AMFI TER feed.
- **The screener's `aum_cr` and `ber_pct` sort and filter options ran on all-NULL columns.** They are now populated (AUM from AMFI AAUM; `ber_pct` = AMFI base expense ratio). The existing behaviour is otherwise unchanged.
- **TER name matching.** AMFI's TER file names schemes, not AMFI codes. Names are matched on a normalized key that strips plan/option words, including "cumulative" (`worker/domain/scheme_names.py`). The key is separate from `parent_fund_id`, so stored identifiers do not change. A key shared by two AMCs is treated as ambiguous and skipped, never guessed. In November 2026, 2,191 of the 2,221 scheme names in the file matched (98.6%); in December 2026, 2,208 of 2,213. **Older months match less** (December 2023: 1,057 of 1,589). Schemes renamed since then (for example "DSP Top 100 Equity" → DSP Large Cap, "Axis Growth Opportunities" → Axis Large & Mid Cap) no longer match the current name in the fund master, so a renamed scheme's TER history starts at the rename. The files from that period carry no NSDL scheme code that could link them, and fuzzy matching was rejected because it could attach a TER to the wrong fund. The remainder is mostly closed-ended FMPs and unclaimed-redemption lines, which are not in the fund master. Unmatched counts per month are kept in `amfi_disclosure_loads.rows_unmatched`.
- **AMFI format change.** Since SEBI's 2026 regulations, the TER file reports "Base Expense Ratio (BER)" instead of "Base TER". The parser reads both; total TER, the comparable series, is stable.
- **`Makefile` `flush-cache` still runs `FLUSHDB`.** The workers already use the prefix-safe `clear_api_cache` (I-20). The Makefile target was left untouched because it is outside this pass's scope (`api/`, `worker/`, `db/`).

**Behaviour changes** (all additive; no field or path removed):
- `funds.aum_cr`, `ber_pct` and `total_cost_pct` now hold AMFI values where they were NULL, so `/funds/{c}`, `/screener` and `/peers` show them.
- `/profile.amc` and `/profile.costs` gained fields; `/facts/history` points gained `ter_source`.
- The nightly job has one more step. It is incremental, isolated by `try/except` (an AMFI outage is recorded in `job_runs.details.amfi_disclosures_error` and never fails the pipeline), and can be switched off with `AMFI_SYNC_IN_NIGHTLY=false`.

---

## 6. Operations (not in `BACKEND_GUIDE.md`)

**Migration** (`0005` is additive and reversible with `down 1`):
```bash
make migrate-up
```

**Worker image.** `openpyxl` was added (the AMFI TER disclosure is `.xlsx`). Rebuild once:
```bash
docker compose --profile tools build worker
```

**Jobs and suggested schedule (IST):**

| Job | Command | When |
|---|---|---|
| Nightly pipeline | `python -m jobs.nightly_pipeline` | Daily 23:30 (unchanged). Includes the incremental AMFI sync. |
| **AMFI disclosures** | `python -m jobs.amfi_disclosures [--full] [--reload] [--ter-months N]` | **Once after deploy with `--full`** (all AAUM quarters since 2010 plus 36 months of TER; ~25 min, resumable). Afterwards nightly keeps it current; no extra cron entry is needed. |
| History backfill | `python -m jobs.backfill_history [--direct-only] [codes…]` | Once after deploy, then daily 01:00 |
| Holdings | `python -m jobs.monthly_holdings` | 12th, 02:00 |
| Monthly analytics | `python -m jobs.monthly_analytics [--full] [--steps …]` | 12th, 04:00 |
| Reference import | `python -m jobs.import_reference_data --list | <dataset> <path-or-url> | --sync` | On demand |
| Seed proxies | `python -m jobs.seed_benchmarks [--map-only]` | One-off |

**New env vars** (all optional, with defaults):

| Var | Default | Purpose |
|---|---|---|
| `AMFI_API_BASE_URL` | `https://www.amfiindia.com` | |
| `AMFI_API_TIMEOUT_SEC` | `180` | One TER month is a ~4 MB workbook. |
| `AMFI_SYNC_IN_NIGHTLY` | `true` | |
| `AMFI_AAUM_RECENT_YEARS` | `2` | Financial years the nightly sync checks for new quarters. |
| `AMFI_TER_RECENT_MONTHS` | `2` | Closed months the nightly sync keeps checking until final. |
| `AMFI_TER_REFRESH_DAYS` | `7` | Re-read interval for the running month's TER. |
| `AMFI_TER_HISTORY_MONTHS` | `36` | TER depth for `--full` (AMFI has data from 2018). |

The earlier variables (`HOLDINGS_AUM_UNIT`, `BACKFILL_INCLUDE_REGULAR`, `GAP_REPAIR_MAX_SCHEMES`, `STALE_SCHEME_DAYS`, `REFERENCE_DATA_DIR`, `REFERENCE_FEEDS`, `MIN_PEER_GROUP_SIZE`, `FACTOR_WINDOW_MONTHS`, `RISK_FREE_RATE_PCT` as fallback) are unchanged.

**Redis:**
- Every endpoint except `/search` and `/data-status` is read-through cached (`api/app/core/cache.py`: 12 h TTL, fail-open, corrupt entries discarded). The new `/aum-history` uses the same `cached_model` helper under `fundprism:aum-history:{code}`.
- Empty results are not cached.
- Every job, including `amfi_disclosures`, invalidates `fundprism:*` by prefix (`SCAN` + `UNLINK`).
- Verified locally: `/aum-history` miss 122 ms → hit 3 ms, and the job run cleared the keys.

**Swagger:** `/docs` and `/openapi.json`, **v1.2.0**. 10 tags with descriptions; all **34** paths have summaries. Every new field has a description with its unit and provenance. The OpenAPI test also checks the new path.

**Data to obtain next, by charts unlocked:**
1. `benchmark_tri` (NSE/CRISIL TRI history back to 2007 for the 29 codes): #2, #9, #19, #21, #22, #24, #25, #27, S3–S7, the 2008 stress window, and benchmark coverage for debt and hybrid categories.
2. `security_master` **sector** (and rating), plus `security_valuations`: #13, #15, #28, #29, #30, #34, #36, #38. A candidate automated feed: NSE's public index constituent CSVs (`ind_nifty500list.csv` etc.) carry an industry per ISIN for the top 500 stocks. Not implemented yet.
3. `fund_facts` (factsheet month-end AUM, turnover, YTM, duration, reported flows): #37, S12 reported value, S17–S20, and month-end granularity for #39/#40.
4. `fund_profile` and `fund_managers`: S11, S22, S24, S26, S27, S31.
5. `risk_free_rates` (91-day T-bill) and `factor_returns` (e.g. IIM-A) replace the derived series where an official one is preferred.

**Known limits**
- There is still no scheduler in the repo; the crontab lives outside it.
- AMFI AAUM is a **quarterly average**, not a month-end figure. The API says so (`basis`, `aum_source`).
- TER history of schemes renamed before 2026 starts at the rename (section 5). The running month's TER is dated by its last publication day and moves forward on each refresh.
- `/aum-history` fund totals: a plan without its own NAV history borrows a sibling plan's NAV growth for the flow estimate. `nav_proxy_plans` counts those plans; locally only 2,015 of 8,736 active schemes have NAV history until `backfill` completes.
- Holdings cover the Direct Growth schemes the source returns; other plans reuse the sibling disclosure.
- `fund_metrics_history` is stored but has no endpoint; no chart needs it.
- API tests depend on the local dev data.

---

## 7. `CHARTS.md` comments (unchanged file; notes only)

- **Header counts.** "core 15 · advanced 26" vs Part 3 "Advanced Charts (21)" + 5 heatmaps: 41 in total is consistent.
- **#25 (2008).** Needs a benchmark TRI imported back to 2007.
- **#1.** A rolling-return-vs-median band is more informative than NAV vs a moving average.
- **#18 "or assets".** Served via `benchmark_ids`. Gold or other assets need a benchmark-style series import.
- **#24.** Should apply only to index funds/ETFs against their exact index.
- **#30.** Monthly disclosures allow allocation/selection only, not timing.
- **#33, #40.** Label estimates (`turnover_est_monthly_pct`, `net_flow_est_cr`) differently from reported values.
- **#39.** Label the series "Average AUM (quarterly, AMFI)". Use `fund_aaum_cr` for the fund and `aaum_cr` for the selected plan.
- **"AMC reputation".** Served as an objective scorecard (size, rank, growth, peer-rank breadth, cost). Any subjective score or weighting is a product decision, not a data gap.
- **"Investor horizon".** A labelled category heuristic.
- **Proxy disclosure.** Show `benchmark.is_proxy` and `source` wherever a benchmark is drawn, and the `as_of_date` every response carries.
