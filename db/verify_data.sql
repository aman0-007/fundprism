-- Data completeness and sanity report. Read-only: run with `make verify-data`.
-- Each section prints counts; rows under a "should be 0 / empty" heading point at problems.
\pset footer off
\pset null '-'

\echo
\echo '=== 1. Last run of every job (status should be SUCCESS) ==='
SELECT DISTINCT ON (job_name) job_name, status,
       to_char(started_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD HH24:MI') AS started_ist,
       round(extract(epoch FROM finished_at - started_at) / 60) AS minutes
FROM job_runs ORDER BY job_name, started_at DESC;

\echo '=== 1b. Failed or stuck job runs in the last 3 days (should be empty) ==='
SELECT job_name, status, started_at, left(details::text, 120) AS details
FROM job_runs
WHERE started_at > now() - interval '3 days'
  AND (status = 'FAILED' OR (status = 'RUNNING' AND started_at < now() - interval '6 hours'))
ORDER BY started_at DESC;

\echo '=== 2. Fund master ==='
SELECT count(*) FILTER (WHERE is_active)                                  AS active_schemes,
       count(*) FILTER (WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH')
                                                                           AS active_direct_growth,
       count(*) FILTER (WHERE is_active AND category_group IS NULL)        AS no_category_group,
       count(*) FILTER (WHERE is_active AND sebi_category IS NULL)         AS no_sebi_category,
       count(*) FILTER (WHERE is_active AND benchmark_id IS NULL)          AS no_benchmark
FROM funds;

\echo '=== 3. NAV history (active Direct Growth) ==='
WITH dg AS (
  SELECT scheme_code, history_backfilled_at FROM funds
  WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH'
), nav AS (
  SELECT dg.scheme_code, dg.history_backfilled_at,
         min(n.nav_date) AS first_nav, max(n.nav_date) AS last_nav, count(n.nav_date) AS n_navs
  FROM dg LEFT JOIN nav_history n USING (scheme_code)
  GROUP BY dg.scheme_code, dg.history_backfilled_at
)
SELECT count(*)                                                          AS schemes,
       count(*) FILTER (WHERE n_navs = 0)                                AS no_nav_at_all,
       count(*) FILTER (WHERE history_backfilled_at IS NULL)             AS backfill_not_done,
       count(*) FILTER (WHERE last_nav < current_date - 7)               AS last_nav_over_7d_old,
       count(*) FILTER (WHERE first_nav <= current_date - interval '10 years') AS with_10y_history,
       max(last_nav)                                                     AS newest_nav_date
FROM nav;

\echo '=== 3b. Impossible NAVs and unresolved NAV anomalies (should be 0) ==='
SELECT (SELECT count(*) FROM nav_history WHERE nav <= 0)                AS non_positive_navs,
       (SELECT count(*) FROM nav_anomalies WHERE status = 'PENDING')    AS pending_anomalies;

\echo '=== 4. Benchmarks (last_date should be recent, rows in the thousands) ==='
SELECT b.code, b.source, count(h.price_date) AS rows, min(h.price_date) AS first_date,
       max(h.price_date) AS last_date,
       (SELECT count(*) FROM funds f WHERE f.benchmark_id = b.benchmark_id AND f.is_active)
         AS funds_using
FROM benchmarks b LEFT JOIN benchmark_history h USING (benchmark_id)
GROUP BY b.benchmark_id ORDER BY rows, b.code;

\echo '=== 5. Metrics and chart series (active Direct Growth) ==='
WITH dg AS (
  SELECT scheme_code FROM funds
  WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH'
)
SELECT (SELECT count(*) FROM dg)                                         AS schemes,
       (SELECT count(*) FROM dg WHERE NOT EXISTS
          (SELECT 1 FROM fund_metrics_latest m WHERE m.scheme_code = dg.scheme_code))
                                                                          AS no_metrics,
       (SELECT count(*) FROM fund_metrics_latest m JOIN dg USING (scheme_code)
          WHERE m.as_of_date < current_date - 7)                          AS metrics_over_7d_old,
       (SELECT count(*) FROM dg WHERE NOT EXISTS
          (SELECT 1 FROM fund_chart_series c WHERE c.scheme_code = dg.scheme_code))
                                                                          AS no_chart_series,
       (SELECT max(as_of_date) FROM fund_metrics_latest)                  AS metrics_as_of;

\echo '=== 5b. Implausible metrics (should be empty; investigate any rows) ==='
SELECT m.scheme_code, left(f.scheme_name, 55) AS scheme, m.ret_1y, m.ret_3y, m.std_dev_3y,
       m.sharpe_3y, m.max_drawdown
FROM fund_metrics_latest m JOIN funds f USING (scheme_code)
WHERE abs(m.ret_1y) > 200 OR abs(m.ret_3y) > 150 OR m.std_dev_3y > 100
   OR abs(m.sharpe_3y) > 10 OR m.max_drawdown < -100
ORDER BY abs(coalesce(m.ret_1y, 0)) DESC LIMIT 20;

\echo '=== 6. Holdings (active Direct Growth) ==='
WITH dg AS (
  SELECT scheme_code FROM funds
  WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH'
), latest AS (
  SELECT DISTINCT ON (p.scheme_code) p.* FROM fund_portfolio_stats p JOIN dg USING (scheme_code)
  ORDER BY p.scheme_code, p.as_of_date DESC
)
SELECT (SELECT count(*) FROM dg)                                         AS schemes,
       (SELECT count(DISTINCT h.scheme_code) FROM fund_holdings h JOIN dg USING (scheme_code))
                                                                          AS with_holdings,
       (SELECT count(*) FROM latest)                                      AS with_portfolio_stats,
       (SELECT count(*) FROM latest WHERE is_complete)                    AS latest_complete,
       (SELECT count(*) FROM latest WHERE weight_sum_pct < 50)            AS latest_under_50pct,
       (SELECT max(as_of_date) FROM fund_holdings)                        AS newest_disclosure;

\echo '=== 6b. Holdings with impossible weights (should be 0) ==='
SELECT count(*) AS bad_weight_rows FROM fund_holdings WHERE abs(weight_pct) > 100;

\echo '=== 7. AUM and expense ratio (active Direct Growth) ==='
SELECT count(*)                                                AS schemes,
       count(*) FILTER (WHERE aum_cr IS NULL)                  AS no_aum,
       count(*) FILTER (WHERE total_cost_pct IS NULL)          AS no_ter,
       count(*) FILTER (WHERE total_cost_pct > 2.5)            AS ter_over_2_5pct,
       max(aum_as_of_date)                                     AS newest_aum_date,
       max(ter_as_of_date)                                     AS newest_ter_date
FROM funds WHERE is_active AND plan_type = 'DIRECT' AND option_type = 'GROWTH';

\echo '=== 7b. Industry AAUM, last 4 quarters (compare with AMFI published industry AAUM) ==='
SELECT period_end, round(sum(aaum_cr) / 100000, 2) AS aaum_lakh_crore,
       count(DISTINCT amc_name) AS amcs, count(DISTINCT sebi_category) AS categories
FROM industry_aum_quarterly
GROUP BY period_end ORDER BY period_end DESC LIMIT 4;

\echo '=== 8. Monthly analytics ==='
SELECT (SELECT max(period_end) FROM fund_peer_ranks)                    AS peer_ranks_latest,
       (SELECT count(DISTINCT scheme_code) FROM fund_peer_ranks)        AS schemes_ranked,
       (SELECT count(DISTINCT scheme_code) FROM fund_factor_exposures)  AS with_factor_exposures,
       (SELECT max(as_of_date) FROM fund_factor_exposures)              AS factors_as_of,
       (SELECT count(*) FROM fund_attribution)                          AS attribution_periods;
