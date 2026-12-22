# FundPrism — Charts, Data Points & API Output Reference

Maps every chart and data point used to evaluate a mutual fund to the API endpoint and the
exact response fields that feed it, plus the DB table and worker job that produce them.

- **Verified against:** API v2.0.0 (`api/app/main.py`), migrations `0001`–`0006`, worker jobs
  in `worker/jobs/`. On **2026-12-22** the DB was rebuilt by following `BACKEND_GUIDE.md`
  (limited bootstrap: 5 AMCs, Direct Growth, 23 holdings funds) and migrated to `0006`; every
  endpoint below returned `200` with the response shape of its Pydantic schema.
- **v2.0.0 breaking changes** (field names are the same in every endpoint now):
  `nav_date` / `price_date` → `date` and `close_value` → `value` in NAV, backtest and
  benchmark points; chart arrays are typed `{date, value}` (drawdown, rolling returns, rolling
  volatility); `stock_isin` / `stock_name` → `isin` / `security_name`; holdings
  `market_cap` → `market_cap_class`; `/funds/{c}` `total_cost_pct` → `ter_pct`; `/profile`
  `costs.base_expense_ratio_pct` → `ber_pct`; `/portfolio` `style_box.size/value` →
  `style_size/style_value`. Removed: `investor_fit.suggested_min_horizon_years` and
  `/facts/history` `net_flow_est_cr` (use `/aum-history`). Cache keys use `fundprism:v2:`.
- **Interactive spec:** `http://<host>:8000/docs` (Swagger) and `/openapi.json`. Offline copies:
  `docs/openapi.json`, `docs/openapi.yaml` and `docs/swagger.html` (open in a browser);
  regenerate with `make openapi`.

---

## 1. Conventions (apply to every endpoint)

| Topic | Rule |
| :--- | :--- |
| Base path | `/api/v1` (except `GET /health`). All endpoints are `GET` and read-only. |
| Units | `*_pct` = percent (`12.5` = 12.5 %), `*_cr` = INR crore, `*_yrs` = years. Returns are CAGR when the window is > 1 year. |
| Dates | ISO-8601 strings. Every data response carries `as_of_date` = date of its latest data point. |
| Freshness | `GET /api/v1/data-status` (uncached) lists every dataset's `as_of_date`, row count and the last run of each worker job — use it for "data as of" badges. |
| Caching | Redis read-through, 12 h TTL, flushed after every worker job. Empty results are not cached. `/search` and `/data-status` are never cached. |
| Errors | `404` = unknown scheme/benchmark or no data yet; `400` = invalid range (`start_date > end_date`) or bad comma list; `422` = query param fails validation. |
| Periods | `period` = `1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, MAX` (`/nav`, `/benchmarks/{b}/series`, `/tools/backtest`), `1Y, 2Y, 3Y, 5Y, 7Y, 10Y, MAX` (`/benchmark-comparison`) or `1Y, 3Y, 5Y, MAX` (`/analytics`, `/tools/correlation`), measured back from the latest data point. `start_date` / `end_date` override `period`. |
| Returns | Up to 1 year: plain return. Longer: CAGR. |
| Months | Monthly series (peer ranks, category stats, factors) use completed months only; the running month is left out until it ends. |
| Plans | Analytics are computed for **Growth** options. Peer ranks/medians compare within the same `plan_type` (DIRECT vs REGULAR). |
| Shared portfolios | All plans of a fund share one portfolio: portfolio endpoints fall back to a sibling plan's disclosure — see `portfolio_scheme_code`. |
| Benchmark ids | Assigned in insert order and differ between installs (fresh install: NIFTY50_TRI = 1). Resolve ids by `code` from `GET /benchmarks`. |
| Provenance | `benchmark.is_proxy=true` / `source` tells you the benchmark is an index-fund NAV, not the official TRI. Many blocks carry a `source` / `*_source` field. |

`{c}` below = AMFI `scheme_code`, `{b}` = `benchmark_id`, `{cat}` = normalized SEBI category
(URL-encoded, e.g. `Flexi%20Cap%20Fund`).

---

## 2. Endpoint Index

| Endpoint | Key params | Response model | Source tables |
| :--- | :--- | :--- | :--- |
| `GET /health` | — | `{status, database, redis}` | — |
| `GET /funds/{c}` | — | `FundDetail` | `funds`, `fund_metrics_latest`, `nav_history`, `benchmarks` |
| `GET /funds/{c}/nav` | `period=5Y`, `start_date`, `end_date` | `FundNavResponse` | `nav_history` |
| `GET /funds/{c}/charts` | — | `FundChartsResponse` | `fund_chart_series` |
| `GET /funds/{c}/analytics` | `period=MAX` | `FundAnalyticsResponse` | `nav_history`, `benchmark_history` (computed on request) |
| `GET /funds/{c}/holdings` | `as_of` | `list[HoldingItem]` | `fund_holdings`, `security_master`, `benchmark_constituents` |
| `GET /funds/{c}/benchmark-comparison` | `period=MAX` (1Y–MAX), `start_date`, `end_date` | `BenchmarkComparisonResponse` | `nav_history`, `benchmark_history`, `benchmark_chart_series`, `category_return_stats`, `fund_chart_series` |
| `GET /funds/{c}/rolling-risk` | — | `RollingRiskResponse` | `fund_chart_series` (`rolling_sharpe_3y`, …), `benchmark_chart_series` |
| `GET /funds/{c}/peers` | `limit=50` (1–500; medians and `peer_count` always use the whole category) | `PeerComparisonResponse` | `funds`, `fund_metrics_latest` |
| `GET /funds/{c}/peer-ranks` | `metric=TRAILING_1Y\|3Y\|5Y` | `PeerRankHistoryResponse` | `fund_peer_ranks`, `category_return_stats` |
| `GET /funds/{c}/portfolio` | `as_of` | `PortfolioResponse` | `fund_portfolio_stats`, `fund_holdings`, `security_master`, `security_valuations`, `benchmark_constituents`, `fund_facts_monthly` |
| `GET /funds/{c}/portfolio/history` | — | `PortfolioHistoryResponse` | `fund_portfolio_stats`, `fund_facts_monthly` |
| `GET /funds/{c}/holdings/dates` | — | `HoldingDatesResponse` | `fund_holdings` |
| `GET /funds/{c}/attribution` | `months=12` (1–120) | `AttributionResponse` | `fund_attribution`, `nav_history` |
| `GET /funds/{c}/factor-exposure` | `months=36` (1–240) | `FactorExposureResponse` | `fund_factor_exposures`, `factor_returns` |
| `GET /funds/{c}/facts/history` | — | `FactsHistoryResponse` | `fund_facts_monthly` |
| `GET /funds/{c}/aum-history` | — | `AumHistoryResponse` | `fund_aum_quarterly`, `nav_history` |
| `GET /funds/{c}/managers` | — | `ManagersResponse` | `fund_managers`, `fund_metrics_latest`, `nav_history`, `benchmark_history` |
| `GET /funds/{c}/profile` | — | `FundProfileResponse` | `funds`, `fund_profile`, `fund_facts_monthly`, `fund_aum_quarterly`, `fund_peer_ranks` |
| `GET /categories` | — | `list[CategoryItem]` | `funds`, `fund_metrics_latest` |
| `GET /categories/{cat}/stats` | `plan_type=DIRECT`, `metric=CAL_YEAR\|TRAILING_1Y\|3Y\|5Y` | `CategoryStatsResponse` | `category_return_stats` |
| `GET /categories/{cat}/quartile-heatmap` | `plan_type=DIRECT`, `years=10` (1–25) | `QuartileHeatmapResponse` | `fund_peer_ranks` (`CAL_YEAR`, full years only) |
| `GET /categories/{cat}/returns` **(new)** | `plan_type=DIRECT` | `CategoryReturnsResponse` | `fund_period_ranks` (nightly), `benchmark_history` |
| `GET /categories/{cat}/stress` **(new)** | `plan_type=DIRECT` | `CategoryStressResponse` | `nav_history`, `benchmark_history` |
| `GET /industry/aum-history` **(new)** | `group_by=category\|amc`, `sebi_category`, `amc_name`, `quarters=40` (1–80) | `IndustryAumResponse` | `industry_aum_quarterly` (built after each AMFI load) |
| `GET /market/yield-curve` **(new)** | `as_of` | `YieldCurveResponse` | `yield_curve` (reference import) |
| `GET /benchmarks` | — | `list[BenchmarkListItem]` | `benchmarks`, `benchmark_history` |
| `GET /benchmarks/{b}/series` | `period=5Y`, `start_date`, `end_date` | `BenchmarkSeriesResponse` | `benchmark_history` |
| `GET /benchmarks/{b}/charts` | — | `BenchmarkChartsResponse` | `benchmark_chart_series` |
| `GET /benchmarks/{b}/constituents` | `as_of` | `BenchmarkConstituentsResponse` | `benchmark_constituents`, `security_master`, `security_valuations` |
| `GET /screener` | `sebi_category`, `category`, `amc_name`, `plan_type=DIRECT`, `option_type=GROWTH`, `only_with_metrics=true`, `sort_by=ret_3y`, `sort_dir=desc`, `limit=25` (≤250), `offset` | `ScreenerResponse` | `funds`, `fund_metrics_latest` |
| `GET /screener/filters` | — | `ScreenerFiltersResponse` | `funds` |
| `GET /search` | `q` (2–100 chars), `limit=15` (≤50) | `list[SearchResultItem]` | `funds` |
| `GET /tools/overlap` | `scheme_a`, `scheme_b`, `include_non_equity=false` | `OverlapResponse` | `fund_holdings`, `security_master` |
| `GET /tools/overlap-matrix` | `scheme_codes` (2–10, comma list; reply keeps the requested order) | `OverlapMatrixResponse` | `fund_holdings` |
| `GET /tools/backtest` | `scheme_code`, `mode=SIP\|LUMPSUM`, `amount=10000`, `start_date`, `end_date` | `BacktestResponse` | `nav_history` (computed on request, not cached) |
| `GET /tools/correlation` | `scheme_codes` (2–10), `period=3Y`, `benchmark_ids` (≤5), `start_date`, `end_date` | `CorrelationResponse` | `nav_history`, `benchmark_history` |
| `GET /data-status` | — | `DataStatusResponse` | all tables + `job_runs` |

`/screener` `sort_by` accepts: `ret_1m, ret_3m, ret_6m, ret_1y, ret_2y, ret_3y, ret_5y,
ret_7y, ret_10y, std_dev_3y, alpha_3y, sharpe_3y, sortino_3y, max_drawdown, max_drawdown_3y,
upside_capture_3y, downside_capture_3y, aum_cr, ber_pct, ter_pct, treynor_3y,
information_ratio_3y, tracking_error_3y, beta_3y, r_squared_3y`.

Portfolio endpoints (`/holdings`, `/portfolio`, `/tools/overlap*`) use a sibling plan's
disclosure when the requested plan has none.

---

## 3. Chart Catalogue → API Fields

**Status** (live data on 2026-12-22): ✅ populated · ⚠️ endpoint works but the response is
empty/partial until a dataset is loaded (see §5) · 🧮 the client derives the chart from the
fields listed.

### A. Performance

| # | Chart | Endpoint | Fields (x → y) | Status |
| :-- | :--- | :--- | :--- | :-- |
| 1 | NAV vs median / moving average | `/funds/{c}/nav?period=MAX` | `points[].date` → `points[].nav`; compute 50/200-day MA and median client-side | ✅ 🧮 |
| 2 | Growth of ₹10,000 vs benchmark | `/funds/{c}/benchmark-comparison` | `growth_of_10000[].date` → `fund_value`, `benchmark_value` | ✅ |
| 3 | Rolling returns 1Y/3Y/5Y | `/funds/{c}/benchmark-comparison` | `rolling["1Y"\|"3Y"\|"5Y"].fund[]`, `.benchmark[]`, `.category_median[]` (`{date, value}`, CAGR %; category median at month ends) | ✅ |
|   | – fund only (lighter) | `/funds/{c}/charts` | `rolling_1y[]`, `rolling_3y[]`, `rolling_5y[]` (`{date, value}`); summary in `/funds/{c}` `metrics.avg/min/max_rolling_3y` | ✅ |
|   | Trailing returns table vs category | `/categories/{cat}/returns` | `periods[]` (`period, start_date, end_date, median_pct, benchmark_return_pct`); `funds[].cells[]` (`period, return_pct, rank, peer_count, quartile, start_nav, end_nav, previous_rank, previous_quartile`) for 1M–10Y | ✅ |
| 4 | Calendar-year returns | `/funds/{c}/benchmark-comparison` | `calendar_returns[].year` → `fund_pct`, `benchmark_pct`, `category_median_pct`; `is_ytd` marks the current year | ✅ |
| 5 | SIP returns / XIRR | `/tools/backtest?mode=SIP` | `series[].date` → `invested`, `value` (the last point is the last NAV date and equals `current_value`); KPIs `total_invested`, `current_value`, `absolute_return_pct`, `xirr_pct` | ✅ |

### B. Risk

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 6 | Drawdown (underwater) | `/funds/{c}/charts` | `drawdown[].date` → `value` (≤ 0; weekly plus the lowest day, so the low equals `max_drawdown`); KPIs `/funds/{c}` `metrics.max_drawdown`, `max_drawdown_3y`. Benchmark: `/benchmarks/{b}/charts` `drawdown[]` | ✅ |
| 7 | Rolling volatility | `/funds/{c}/analytics` | `rolling_volatility_1y[].date` → `value` (weekly points, annualized); 3Y and benchmark lines: `/funds/{c}/rolling-risk` `rolling_volatility_3y[]`, `benchmark_rolling_volatility_1y[]`, `benchmark_rolling_volatility_3y[]`; KPI `metrics.std_dev_3y` | ✅ |
| 8 | Return distribution histogram | `/funds/{c}/analytics` | `return_distribution.bins[]` (`lower_pct, upper_pct, count`, 20 bins, monthly returns); stats `mean_pct, std_dev_pct, skewness, excess_kurtosis, positive_pct, best_pct, worst_pct, observations` | ✅ |
| 9 | Up / down capture | `/funds/{c}` | `metrics.upside_capture_3y`, `downside_capture_3y`; full history `upside_capture_max`, `downside_capture_max` | ✅ |

### C. Risk-adjusted / peer comparison

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 10 | Risk–return scatter | `/funds/{c}/peers` | `peers[].std_dev_3y` (x) → `peers[].ret_3y` (y); `is_self` highlights the fund; `category_median` (whole category) for crosshairs; also `ter_pct`, `max_drawdown_3y`. Category-wide: `/screener?sebi_category=…` | ✅ |
| 11 | Quartile rank over time | `/funds/{c}/peer-ranks?metric=TRAILING_1Y` | `points[].period_end` (month ends) → `quartile`, `rank`, `peer_count`, `percentile`, `return_pct`, `category_median_pct` | ✅ |

### D. Portfolio

Portfolio data exists only for schemes with a holdings disclosure (and their sibling plans).

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 12 | Asset allocation | `/funds/{c}/portfolio` | `asset_allocation.equity_pct, debt_pct, cash_pct, other_pct` (CP/CD classified as debt by ISIN; REIT/InvIT as other) | ✅ |
| 13 | Sector allocation vs benchmark | `/funds/{c}/portfolio` | `sectors[]` (`sector, fund_weight_pct, benchmark_weight_pct, active_weight_pct`); check `sector_coverage_pct`, `benchmark_sector_as_of`. Per stock: `/holdings` `benchmark_weight_pct`, `active_weight_pct`; KPI `active_share_pct` | ⚠️ no sector tags loaded — returns a single `UNCLASSIFIED` row; active share ✅ |
| 14 | Market-cap split | `/funds/{c}/portfolio` | `market_cap.large_cap_pct, mid_cap_pct, small_cap_pct, unclassified_pct` (cap classes derived from Nifty 100 / Midcap 150 / Smallcap 250 membership); same shape for the index in `benchmark_market_cap` | ✅ |
| 15 | Credit rating & maturity profile | `/funds/{c}/portfolio` | `credit_ratings[]`, `maturity_profile[]` (`{label, weight_pct}`), same for the index in `benchmark_credit_ratings[]`, `benchmark_maturity_profile[]`; `debt_metrics.*`; per bond `/holdings` `modified_duration_yrs` (from coupon, maturity and yield; T-bills, CP and CD count as zero-coupon) | ⚠️ needs debt attributes on holdings / `security_master` |

### E. Heatmaps

| # | Chart | Endpoint | Layout | Status |
| :-- | :--- | :--- | :--- | :-- |
| 16 | Monthly returns heatmap | `/funds/{c}/charts` | `monthly_heatmap[]` = `{year, month, return_pct}` → rows = `year`, cols = `month`; full-year column from `calendar_returns[]` (`{year, return_pct, is_ytd}`) (typed `MonthlyReturn`, `CalendarReturn`) | ✅ |
| 17 | Quartile rank heatmap | `/categories/{cat}/quartile-heatmap` | cols = `years[]`; rows = `rows[]` (`scheme_code, scheme_name, amc_name`); cell = `rows[].cells[]` (`year, quartile, rank, peer_count, percentile, return_pct`). Single-fund version: `/funds/{c}/peer-ranks` `calendar_years[]` | ✅ |
| 18 | Correlation heatmap | `/tools/correlation` | `labels[]` (scheme codes, then benchmark codes) × `labels[]`; cell = `matrix[i][j]` (Pearson, daily returns), `observations[i][j]`; `null` when < 60 common days | ✅ |
| 19 | Excess return vs benchmark heatmap | `/funds/{c}/benchmark-comparison` | `monthly_excess[]` = `{year, month, fund_pct, benchmark_pct, excess_pct}` | ✅ |
| 20 | Holdings overlap heatmap | `/tools/overlap-matrix` | `scheme_codes[]` × `scheme_codes[]`; cell = `matrix[i][j]` (Σ min weight over common equity ISINs, % NAV), `common_counts[i][j]`; diagonal = own equity weight; `null` = no holdings. Pair drill-down: `/tools/overlap` `common_stocks[]` (`isin, security_name, sector, weight_a_pct, weight_b_pct`), `holdings_count_a`, `holdings_count_b` | ✅ (funds with holdings and their sibling plans) |

### F. Advanced performance & risk

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 21 | Rolling Sharpe / alpha | `/funds/{c}/rolling-risk` | `rolling_sharpe_3y[]`, `rolling_alpha_3y[]` (`{date, value}`, weekly, alpha in % p.a.), `benchmark_rolling_sharpe_3y[]`; `risk_free_rate_pct` | ✅ (alpha needs a mapped benchmark) |
| 22 | Rolling beta | `/funds/{c}/rolling-risk` | `rolling_beta_3y[]` | ✅ |
| 23 | VaR / CVaR | `/funds/{c}/analytics` | `var_metrics.var_95_daily_pct, cvar_95_daily_pct, var_99_daily_pct, cvar_99_daily_pct` and `*_monthly_pct` (historical method) | ✅ |
| 24 | Tracking error | `/funds/{c}/rolling-risk` + `/funds/{c}` | `rolling_tracking_error_1y[]`; KPIs `metrics.tracking_error_3y`, and for passive funds `metrics.tracking_error_1y`, `tracking_diff_1y` | ✅ |
| 25 | Stress test / scenarios | `/funds/{c}/analytics` | `stress_scenarios[]` = `{name, start_date, end_date, available, return_pct, max_drawdown_pct, recovery_date, benchmark_return_pct, excess_return_pct, category_median_return_pct}`. Scenarios: 2008 GFC, 2018 IL&FS/midcap, COVID-19 2020, 2022 rate hikes. Always from the full NAV history (`period` does not cut them). `available=false` when history doesn't cover the window. Whole category: `/categories/{cat}/stress` (`scenarios[]` = `{name, start_date, end_date, median_pct, benchmark_return_pct, funds[{scheme_code, scheme_name, return_pct}]}`) | ✅ |
| 26 | Recovery time | `/funds/{c}/analytics` | `drawdown_episodes[]` = `{peak_date, trough_date, recovery_date, max_drawdown_pct, days_to_trough, days_to_recovery, total_days, recovered}` (top 10, full history) | ✅ |
| 27 | Upside vs downside capture scatter | `/funds/{c}/peers` | `peers[].downside_capture_3y` (x) → `peers[].upside_capture_3y` (y) | ✅ |

### G. Style & attribution

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 28 | Style box (3×3) | `/funds/{c}/portfolio` | `style_box.style_size` (LARGE/MID/SMALL) × `style_box.style_value` (VALUE/BLEND/GROWTH); `null` when < 10 % of NAV is classified equity (debt funds). Cells: `style_box.weights[]` = 9 × `{style_size, style_value, fund_weight_pct, benchmark_weight_pct}` (% of equity; each stock classed by its own P/E and P/B) | ⚠️ `style_size` ✅; `style_value` and `weights` need `security_valuations` |
| 29 | Style drift | `/funds/{c}/portfolio/history` + `/funds/{c}/factor-exposure` | `points[].style_size, style_value, value_pct, blend_pct, growth_pct, large/mid/small_cap_pct`; `history[].exposures` | ⚠️ needs months of holdings history and valuations; factor drift ✅ |
| 30 | Performance attribution | `/funds/{c}/attribution` | `periods[]` = `{period_start, period_end, fund_return_pct, benchmark_return_pct, allocation_pct, selection_pct, interaction_pct, coverage_pct, by_sector[]}`; `cumulative` = `{fund_nav_return_pct, benchmark_return_pct, allocation_pct, selection_pct, interaction_pct, other_pct}` (Carino-linked, adds up to the gap; `benchmark_return_pct` from the index series over the same dates; `null` if a month or a NAV/index value is missing); `contributors.top[]` / `.bottom[]` = `{isin, security_name, sector, contribution_pct, average_weight_pct, months_held}` | ⚠️ needs sectors + `security_valuations` prices (0 periods today) |
| 31 | Factor exposure | `/funds/{c}/factor-exposure` | `latest.exposures{MKT_RF, SMB, HML, WML, QMJ, BAB}` → `{beta, t_stat}`; `latest.alpha_annual_pct, r_squared` (0–100), `n_observations, window_months`; `factor_sources` | ✅ (derived index-spread factors) |

### H. Portfolio deep-dive

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 32 | Top-10 concentration trend | `/funds/{c}/portfolio/history` | `points[].as_of_date` → `top10_pct`, `n_equity_holdings` | ✅ (one point per disclosure month) |
| 33 | Portfolio turnover trend | `/funds/{c}/portfolio/history` | `turnover_est_monthly_pct` (weight changes after moving the old weights by price; `null` when < 80 % of the old weight is priced or either disclosure is incomplete), `turnover_reported_pct` (factsheet) | ⚠️ needs ≥ 2 disclosures + `security_valuations` prices / factsheet import |
| 34 | P/E & P/B vs benchmark | `/funds/{c}/portfolio` (+ `/history`) | `valuation.portfolio_pe, portfolio_pb, benchmark_pe, benchmark_pb, category_median_pe, category_median_pb, coverage_pct`; trend `points[].portfolio_pe, portfolio_pb` | ⚠️ needs `security_valuations` |
| 35 | Cash holding trend | `/funds/{c}/portfolio/history` | `points[].cash_pct` (also `equity_pct`, `debt_pct`) | ✅ |

### I. Debt-fund specific

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 36 | Yield-curve positioning | `/funds/{c}/portfolio` + `/market/yield-curve` | `maturity_profile[]` buckets + `debt_metrics.avg_maturity_yrs, modified_duration_yrs, ytm_pct` (`benchmark_modified_duration_yrs`, `benchmark_ytm_pct` stay `null` until bond index constituents with yields exist); government curve `points[]` = `{maturity_yrs, yield_pct}` with `as_of_date`, `source` | ⚠️ needs debt attributes and a `yield_curve` import |
| 37 | Duration trend | `/funds/{c}/portfolio/history` | `points[].modified_duration_yrs, macaulay_duration_yrs, avg_maturity_yrs, ytm_pct` | ⚠️ needs factsheet `fund_facts` import or debt holdings |
| 38 | Credit exposure by issuer | `/funds/{c}/portfolio` | `issuers[]` (`{label, weight_pct}`) | ⚠️ needs `issuer` on holdings / `security_master` |

### J. Flows & size

| # | Chart | Endpoint | Fields | Status |
| :-- | :--- | :--- | :--- | :-- |
| 39 | AUM growth | `/funds/{c}/aum-history` | `points[].period_end` → `aaum_cr` (this plan), `fund_aaum_cr` (all plans), `fund_aaum_change_pct`. Quarterly since Apr–Jun 2010 (AMFI) | ✅ |
| 40 | Net inflow / outflow | `/funds/{c}/aum-history` | `net_flow_est_cr`, `market_change_cr`, `fund_net_flow_est_cr` (estimates: AMFI publishes no scheme-level flows). Reported monthly flows: `/facts/history` `net_flow_cr` (factsheet import) | ✅ (estimated) |
| 41 | Expense ratio trend | `/funds/{c}/facts/history` | `points[].as_of_date` → `ter_pct`, `category_median_ter_pct` (`ter_source` = `AMFI_TER`); Direct vs Regular: `/profile` `costs.ter_direct_pct`, `ter_regular_pct` | ✅ |
| 42 | Industry AUM & flows | `/industry/aum-history?group_by=category\|amc` | `groups[].name`, `groups[].points[]` = `{period_end, aaum_cr, share_pct, net_flow_est_cr, market_change_cr, flow_coverage_pct}`; schemes without a category under `Unclassified` | ✅ |

---

## 4. Supporting Data Points (non-chart)

| Group | Endpoint | Fields | Status |
| :--- | :--- | :--- | :-- |
| Trailing returns | `/funds/{c}` | `metrics.ret_1w, ret_1m, ret_3m, ret_6m, ret_1y` (plain), `ret_2y, ret_3y, ret_5y, ret_7y, ret_10y` (CAGR), `ret_inception` | ✅ |
| Risk ratios | `/funds/{c}` | `metrics.sharpe_3y, sortino_3y, treynor_3y, alpha_3y, beta_3y, r_squared_3y, information_ratio_3y, std_dev_3y, max_drawdown, max_drawdown_3y, risk_free_rate_pct` | ✅ |
| Latest NAV | `/funds/{c}` | `latest_nav, latest_nav_date`; `variants[]` (other plans/options) | ✅ |
| Cost | `/funds/{c}/profile` | `costs.ter_pct` (AMFI TER only, `null` if missing), `ter_as_of_date, ter_source, ber_pct, ter_direct_pct, ter_regular_pct, turnover_pct, exit_load_text, exit_load_pct, exit_load_days`; also `/funds/{c}` `ber_pct, ter_pct` | ✅ TER · ⚠️ exit load (needs `fund_profile` import) |
| Size | `/funds/{c}` | `aum_cr, aum_as_of_date, aum_source` (`AMFI_AAUM`) | ✅ |
| Concentration | `/funds/{c}/portfolio` | `top10_pct, n_holdings, n_equity_holdings, is_complete, weight_sum_pct` | ✅ (funds with holdings) |
| Debt metrics | `/funds/{c}/portfolio` | `debt_metrics.ytm_pct, modified_duration_yrs, macaulay_duration_yrs, avg_maturity_yrs, source, benchmark_modified_duration_yrs, benchmark_ytm_pct` | ⚠️ |
| Manager | `/funds/{c}/managers` | `managers[]` (`manager_name, role, start_date, end_date, tenure_years, is_current, fund_return_since_start_pct, benchmark_return_since_start_pct` — CAGR when over 1 year), `current_avg_tenure_years`, `longest_current_tenure_years`, `changes_last_3y`, `other_funds_managed{name: [ManagedFund]}` | ⚠️ needs `fund_managers` import (0 rows) |
| AMC | `/funds/{c}/profile` | `amc.fund_count, aaum_cr, aaum_rank, amc_count, industry_share_pct, aaum_growth_1y_pct, top_half_3y_pct, top_quartile_3y_pct, avg_ter_direct_pct, avg_ter_regular_pct` (objective facts, no "reputation" score) | ✅ |
| Regulatory | `/funds/{c}/profile` + `/funds/{c}` | `sebi_category, category_group, riskometer, official_benchmark, benchmark, benchmark_source, sid_url, kim_url` | ✅ category/benchmark · ⚠️ riskometer, SID/KIM (need `fund_profile` import) |
| Tax | `/funds/{c}/profile` | `tax.treatment` (`EQUITY`, `DEBT_SLAB`, `HYBRID_NON_EQUITY`, `OVERSEAS_FOF`, `LISTED_NON_EQUITY`), `long_term_after_months, ltcg_rate_pct, stcg_rate_pct (null = slab), ltcg_exemption_inr, notes, rules_effective_from` (rules in `api/app/services/tax_rules.py`; unknown categories: `null` rates, "Depends on what the fund holds") | ✅ |
| Investor fit | `/funds/{c}/profile` | `investor_fit.lock_in_years, min_sip_amount, min_lumpsum_amount`; `launch_date, launch_date_source` (`PROFILE` or `FIRST_NAV`) | ✅ lock-in/launch · ⚠️ minimums |
| Category context | `/categories`, `/categories/{cat}/stats` | `scheme_count, direct_growth_count, with_metrics_count`; `points[]` = `{period_end, peer_count, mean_pct, median_pct, p25_pct, p75_pct}` (month ends) | ✅ |
| Benchmarks | `/benchmarks`, `/benchmarks/{b}/charts`, `/benchmarks/{b}/constituents` | `start_date, end_date, points_count`; `drawdown, monthly_returns, calendar_returns, rolling_1y/3y/5y` (same shapes as fund charts); `constituents[]` (`isin, security_name, sector, market_cap_class, weight_pct, pe, pb`), `constituents_source` | ✅ (sector/pe/pb ⚠️) |

### Priority shortlist (6 checks)

| Check | Call |
| :--- | :--- |
| Rolling returns | `/funds/{c}/benchmark-comparison` → `rolling` |
| Drawdown | `/funds/{c}/charts` → `drawdown` |
| Risk–return scatter | `/funds/{c}/peers` → `peers[].std_dev_3y / ret_3y` |
| Up/down capture | `/funds/{c}` → `metrics.upside_capture_3y / downside_capture_3y` |
| Expense ratio | `/funds/{c}/profile` → `costs.ter_pct` |
| Manager tenure | `/funds/{c}/managers` → `current_avg_tenure_years` (⚠️ needs import) |

A fund page needs about seven calls: `/funds/{c}`, `/charts`, `/benchmark-comparison`,
`/analytics`, `/peers`, `/portfolio`, `/profile`.

---

## 5. Data Dependencies & Live Coverage

Snapshot from `GET /api/v1/data-status` after the clean rebuild on **2026-12-22** (`rows` as
that endpoint counts them). This is the **limited bootstrap** from `BACKEND_GUIDE.md` §4:
ICICI Prudential, HDFC, SBI, Nippon India and Kotak (Direct Growth) plus every Direct Growth
index fund and one liquid fund; holdings for 20 funds + 3 index proxy funds. A full bootstrap
fills the same tables for every scheme.

| Dataset | Rows | As of | Produced by | Feeds |
| :--- | --: | :--- | :--- | :--- |
| `nav_history` | 9,039 schemes (736 with full history) | 2026-12-21 | `nightly_pipeline`, `backfill_history` | NAV, charts, analytics, backtest, correlation |
| `benchmark_history` | 23,940 (13 benchmarks) | 2026-12-21 | `seed_benchmarks` (3), `nightly_pipeline` (10 index proxies) | benchmark comparison, alpha/beta/capture |
| `fund_metrics` (latest) | 734 | 2026-12-21 | `nightly_pipeline` | fund detail, screener, peers |
| `fund_holdings` | **23 schemes** | 2026-11-30 | `monthly_holdings` (RapidAPI) | portfolio, overlap |
| `fund_portfolio_stats` | 23 | 2026-11-30 | `monthly_holdings`, `monthly_analytics --steps portfolio` | portfolio, portfolio history |
| `fund_facts_monthly` | 191,753 | 2026-12-21 | `amfi_disclosures` (TER), `monthly_holdings`, `fund_facts` import | TER trend, facts history |
| `fund_ter` (latest month) | 5,527 plans | 2026-12-21 | `amfi_disclosures` | costs, TER trend |
| `fund_aum_quarterly` | 8,542 (latest qtr; 66 quarters since 2010) | 2026-09-30 | `amfi_disclosures` | AUM history, flows, AMC scorecard |
| `fund_peer_ranks` | 90,111 (month ends) | 2026-11-30 | `monthly_analytics --steps peers` | peer ranks, quartile heatmap, category medians |
| `fund_period_ranks` | 4,325 | 2026-12-21 | `nightly_pipeline` | category returns table |
| `industry_aum_quarterly` | 41,544 | 2026-09-30 | `amfi_disclosures` (after each load) | industry AUM & flows |
| `benchmark_constituents` | 498 (3 indices) | 2026-11-30 | derived from index proxy fund holdings | sector vs benchmark, attribution |
| `security_master` | 720 | — | derived (index membership → cap class only) | market-cap split, style size |
| `security_valuations` | **0** | — | `import_reference_data security_valuations` | style value, P/E-P/B, attribution |
| `fund_managers` | **0** | — | `import_reference_data fund_managers` | managers |
| `fund_profile` | 455 | — | derived (category → lock-in only) | profile |
| `risk_free_rates` | 246 | 2026-12-21 | derived from liquid fund 103734 | Sharpe, Sortino, alpha, Treynor |
| `factor_returns` | 472 | 2026-11-30 | derived index-spread factors (completed months only) | factor exposure |
| `fund_factor_exposures` | 538 | 2026-11-30 | `monthly_analytics --steps factors` | factor exposure |
| `fund_attribution` | **0** | — | `monthly_analytics --steps attribution` | attribution, contributors |
| `yield_curve` | **0** | — | `import_reference_data yield_curve` | yield curve |

Good test schemes in this dataset: **118989** HDFC Mid Cap (equity, holdings), **119800** SBI
Liquid (debt, holdings), **118778** Nippon India Small Cap, **120684** ICICI Nifty Next 50
(index, no holdings → `/portfolio` 404).

**Gaps to close (endpoint code is complete; only data is missing):**

1. **Sector tags.** No holding, `security_master` row or benchmark constituent has a `sector`,
   so `/portfolio.sectors` returns one `UNCLASSIFIED` row and attribution can't run. Import
   `security_master` with `sector` (or get sectors from the holdings feed).
2. **Security valuations / prices** (`security_valuations`): needed for style-box value axis
   and cells, P/E-P/B (and the category medians), attribution, contributors and turnover.
3. **Holdings coverage**: only 23 schemes have disclosures (by choice, to save RapidAPI calls),
   so portfolio and overlap charts cover only those funds and their sibling plans. Some
   disclosures from the provider are partial (`is_complete=false`, e.g. HDFC ≈ 53–64 %).
4. **Fund managers** (`fund_managers`): `/managers` is empty.
5. **Scheme profile fields** (`fund_profile`): riskometer (null for every fund), exit load,
   minimum SIP/lump sum, SID/KIM links and official benchmark need a `fund_profile` import.
6. **Debt attributes** (rating, maturity, issuer, coupon; YTM on holdings): credit/maturity/
   issuer/duration charts and holding `modified_duration_yrs` need richer holdings,
   `security_master` (with `coupon_pct`) or a `fund_facts` factsheet import.
7. **Official index series** (`benchmark_tri`): benchmarks are index-fund NAV proxies today.
8. **Government yield curve** (`yield_curve`): `/market/yield-curve` is empty.

Import formats for every dataset: `worker/data/reference/README.md`.

---

## 6. Shapes of Chart Arrays

Every chart array is typed in the OpenAPI schema. The common element shapes:

| Field | Element |
| :--- | :--- |
| `charts.drawdown`, `benchmark charts.drawdown` | `DatedValue` `{"date": "2026-12-21", "value": -1.97}` |
| `charts.rolling_1y/3y/5y`, `benchmark charts.rolling_*` | `DatedValue` `{"date": "…", "value": 14.2}` |
| `charts.monthly_heatmap`, `benchmark charts.monthly_returns` | `MonthlyReturn` `{"year": 2026, "month": 12, "return_pct": -0.66}` |
| `charts.calendar_returns`, `benchmark charts.calendar_returns` | `CalendarReturn` `{"year": 2026, "return_pct": 3.65, "is_ytd": true}` |
| `analytics.rolling_volatility_1y` | `DatedValue` `{"date": "…", "value": 12.4}` (weekly) |
| `rolling-risk.*` | `DatedValue` `{"date": "…", "value": 0.85}` (weekly) |
| `nav.points`, `benchmarks/{b}/series.points`, `backtest.series` | `{"date": "…", "nav": 182.4}` / `{"date": "…", "value": 26150.3}` / `{"date": "…", "invested": 10000, "value": 10432.1}` |
| `attribution.periods[].by_sector` | `SectorAttribution` `{"sector", "fund_weight_pct", "benchmark_weight_pct", "fund_return_pct", "benchmark_return_pct", "allocation_pct", "selection_pct", "interaction_pct"}` |
| `factor-exposure.*.exposures` | `{"MKT_RF": {"beta": 0.93, "t_stat": 21.4}, …}` (`FactorBeta`) |
