-- Reverts 0003 (drops only objects created by 0003)

DROP TABLE IF EXISTS reference_imports;
DROP TABLE IF EXISTS job_runs;

DROP INDEX IF EXISTS idx_nav_anomalies_pending;
ALTER TABLE nav_anomalies
    DROP COLUMN IF EXISTS resolution,
    DROP COLUMN IF EXISTS resolved_at;

DROP TABLE IF EXISTS fund_metrics_history;

ALTER TABLE fund_metrics_latest
    DROP COLUMN IF EXISTS risk_free_rate_pct,
    DROP COLUMN IF EXISTS benchmark_id,
    DROP COLUMN IF EXISTS history_start_date,
    DROP COLUMN IF EXISTS tracking_error_3y,
    DROP COLUMN IF EXISTS information_ratio_3y,
    DROP COLUMN IF EXISTS treynor_3y;

DROP TABLE IF EXISTS category_return_stats;
DROP TABLE IF EXISTS fund_peer_ranks;
DROP TABLE IF EXISTS fund_attribution;
DROP TABLE IF EXISTS fund_factor_exposures;
DROP TABLE IF EXISTS factor_returns;
DROP TABLE IF EXISTS risk_free_rates;
DROP TABLE IF EXISTS fund_profile;
DROP TABLE IF EXISTS fund_managers;
DROP TABLE IF EXISTS fund_portfolio_stats;
DROP TABLE IF EXISTS fund_facts_monthly;

ALTER TABLE fund_holdings
    DROP COLUMN IF EXISTS quantity,
    DROP COLUMN IF EXISTS market_value_cr,
    DROP COLUMN IF EXISTS ytm_pct,
    DROP COLUMN IF EXISTS maturity_date,
    DROP COLUMN IF EXISTS credit_rating,
    DROP COLUMN IF EXISTS issuer,
    DROP COLUMN IF EXISTS industry;

DROP TABLE IF EXISTS security_valuations;
DROP TABLE IF EXISTS security_master;
DROP TABLE IF EXISTS benchmark_constituents;
DROP TABLE IF EXISTS benchmark_chart_series;

UPDATE benchmarks SET is_tri = TRUE WHERE source = 'PROXY_FUND';
ALTER TABLE benchmarks
    DROP COLUMN IF EXISTS asset_class,
    DROP COLUMN IF EXISTS proxy_scheme_code,
    DROP COLUMN IF EXISTS source;

DROP INDEX IF EXISTS idx_funds_benchmark;
DROP INDEX IF EXISTS idx_funds_sebi_category;

UPDATE funds SET option_type = 'GROWTH' WHERE option_type = 'BONUS';
ALTER TABLE funds DROP CONSTRAINT IF EXISTS funds_option_type_check;
ALTER TABLE funds ADD CONSTRAINT funds_option_type_check
    CHECK (option_type IN ('GROWTH', 'IDCW'));

ALTER TABLE funds
    DROP COLUMN IF EXISTS benchmark_source,
    DROP COLUMN IF EXISTS history_backfilled_at,
    DROP COLUMN IF EXISTS amfi_last_seen,
    DROP COLUMN IF EXISTS category_group,
    DROP COLUMN IF EXISTS sebi_category;
