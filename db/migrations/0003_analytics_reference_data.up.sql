-- 0003: Analytics & reference-data layer (additive only; no existing column or row is removed)
--
-- Units used throughout:
--   *_pct        -> percent (0-100 scale, e.g. 1.25 = 1.25 %)
--   *_cr         -> Indian Rupees in crore
--   *_yrs        -> years
-- ---------------------------------------------------------------------------

-- 1. Fund master: normalized SEBI taxonomy, lifecycle tracking, Bonus option support
ALTER TABLE funds
    ADD COLUMN IF NOT EXISTS sebi_category VARCHAR(100),          -- canonical SEBI category, e.g. 'Large Cap Fund'
    ADD COLUMN IF NOT EXISTS category_group VARCHAR(30),          -- EQUITY / DEBT / HYBRID / SOLUTION / INDEX / ETF / FOF / OTHER
    ADD COLUMN IF NOT EXISTS amfi_last_seen DATE,                 -- last NAVAll.txt date that listed the scheme
    ADD COLUMN IF NOT EXISTS history_backfilled_at TIMESTAMPTZ,   -- set once the full MFapi history was loaded
    ADD COLUMN IF NOT EXISTS benchmark_source VARCHAR(20);        -- OFFICIAL / PASSIVE_RULE / CATEGORY_RULE

ALTER TABLE funds DROP CONSTRAINT IF EXISTS funds_option_type_check;
ALTER TABLE funds ADD CONSTRAINT funds_option_type_check
    CHECK (option_type IN ('GROWTH', 'IDCW', 'BONUS'));

CREATE INDEX IF NOT EXISTS idx_funds_sebi_category ON funds(sebi_category);
CREATE INDEX IF NOT EXISTS idx_funds_benchmark ON funds(benchmark_id);

-- 2. Benchmarks: explicit provenance (proxy index-fund NAV vs official TRI)
ALTER TABLE benchmarks
    ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'INDEX_TRI'
        CHECK (source IN ('INDEX_TRI', 'INDEX_PRICE', 'PROXY_FUND')),
    ADD COLUMN IF NOT EXISTS proxy_scheme_code INTEGER,
    ADD COLUMN IF NOT EXISTS asset_class VARCHAR(20);

UPDATE benchmarks
SET source = 'PROXY_FUND', is_tri = FALSE
WHERE name ILIKE '%(proxy)%';

UPDATE benchmarks SET proxy_scheme_code = 120716 WHERE code = 'NIFTY50_TRI' AND source = 'PROXY_FUND';
UPDATE benchmarks SET proxy_scheme_code = 147622 WHERE code = 'NIFTY_MIDCAP150_TRI' AND source = 'PROXY_FUND';
UPDATE benchmarks SET proxy_scheme_code = 147623 WHERE code = 'NIFTY_SMALLCAP250_TRI' AND source = 'PROXY_FUND';
UPDATE benchmarks SET asset_class = 'EQUITY' WHERE asset_class IS NULL AND code LIKE 'NIFTY%';

-- 3. Benchmark constituents (sector allocation vs benchmark, attribution, valuation)
CREATE TABLE IF NOT EXISTS benchmark_constituents (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    isin VARCHAR(20) NOT NULL,
    security_name VARCHAR(255),
    sector VARCHAR(100),
    weight_pct NUMERIC(7, 4) NOT NULL,
    PRIMARY KEY (benchmark_id, as_of_date, isin)
);

-- 3b. Pre-computed benchmark chart series (rolling / calendar / monthly), shared by all funds
CREATE TABLE IF NOT EXISTS benchmark_chart_series (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    series_type VARCHAR(40) NOT NULL,
    data JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (benchmark_id, series_type)
);

-- 4. Security master (ISIN -> sector, market-cap class, debt attributes)
CREATE TABLE IF NOT EXISTS security_master (
    isin VARCHAR(20) PRIMARY KEY,
    security_name VARCHAR(255),
    sector VARCHAR(100),
    industry VARCHAR(150),
    market_cap_class VARCHAR(10) CHECK (market_cap_class IN ('LARGE', 'MID', 'SMALL')),
    instrument_type VARCHAR(30),                 -- EQUITY / GSEC / SDL / TBILL / NCD / CP / CD / ...
    issuer VARCHAR(255),
    credit_rating VARCHAR(20),                   -- e.g. 'AAA', 'AA+', 'A1+', 'SOV'
    maturity_date DATE,
    coupon_pct NUMERIC(8, 4),
    source VARCHAR(60),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_security_master_issuer ON security_master(issuer);

-- 5. Security valuations & prices (style box, P/E-P/B, attribution)
CREATE TABLE IF NOT EXISTS security_valuations (
    isin VARCHAR(20) NOT NULL,
    as_of_date DATE NOT NULL,
    close_price NUMERIC(14, 4),
    market_cap_cr NUMERIC(16, 2),
    pe NUMERIC(10, 4),
    pb NUMERIC(10, 4),
    PRIMARY KEY (isin, as_of_date)
);

CREATE INDEX IF NOT EXISTS idx_security_valuations_date ON security_valuations(as_of_date);

-- 6. Richer holdings rows (all nullable; existing rows untouched)
ALTER TABLE fund_holdings
    ADD COLUMN IF NOT EXISTS industry VARCHAR(150),
    ADD COLUMN IF NOT EXISTS issuer VARCHAR(255),
    ADD COLUMN IF NOT EXISTS credit_rating VARCHAR(20),
    ADD COLUMN IF NOT EXISTS maturity_date DATE,
    ADD COLUMN IF NOT EXISTS ytm_pct NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS market_value_cr NUMERIC(16, 4),
    ADD COLUMN IF NOT EXISTS quantity NUMERIC(20, 4);

-- 7. Monthly fund facts (factsheet / AMFI data): AUM, TER, flows, turnover, debt stats, valuation
CREATE TABLE IF NOT EXISTS fund_facts_monthly (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    aum_cr NUMERIC(14, 2),
    ter_pct NUMERIC(6, 4),
    net_flow_cr NUMERIC(14, 2),
    gross_inflow_cr NUMERIC(14, 2),
    gross_outflow_cr NUMERIC(14, 2),
    turnover_pct NUMERIC(8, 2),
    ytm_pct NUMERIC(8, 4),
    modified_duration_yrs NUMERIC(8, 4),
    macaulay_duration_yrs NUMERIC(8, 4),
    avg_maturity_yrs NUMERIC(8, 4),
    portfolio_pe NUMERIC(10, 4),
    portfolio_pb NUMERIC(10, 4),
    source VARCHAR(60) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, as_of_date)
);

-- 8. Monthly portfolio statistics computed from holdings (+ security master / valuations)
CREATE TABLE IF NOT EXISTS fund_portfolio_stats (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    n_holdings INTEGER NOT NULL,
    n_equity_holdings INTEGER NOT NULL,
    weight_sum_pct NUMERIC(8, 4) NOT NULL,
    equity_pct NUMERIC(8, 4),
    debt_pct NUMERIC(8, 4),
    cash_pct NUMERIC(8, 4),
    other_pct NUMERIC(8, 4),
    top10_pct NUMERIC(8, 4),
    large_cap_pct NUMERIC(8, 4),
    mid_cap_pct NUMERIC(8, 4),
    small_cap_pct NUMERIC(8, 4),
    sector_coverage_pct NUMERIC(8, 4),           -- share of equity weight with a known sector
    ytm_pct NUMERIC(8, 4),
    avg_maturity_yrs NUMERIC(8, 4),
    portfolio_pe NUMERIC(10, 4),
    portfolio_pb NUMERIC(10, 4),
    style_size VARCHAR(10),                      -- LARGE / MID / SMALL
    style_value VARCHAR(10),                     -- VALUE / BLEND / GROWTH
    turnover_est_pct NUMERIC(8, 2),              -- one-way turnover estimated from holdings changes
    is_complete BOOLEAN NOT NULL,                -- weights sum to 95-105 %
    breakdowns JSONB NOT NULL DEFAULT '{}'::jsonb,  -- sector / market_cap / rating / maturity / issuer weights
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, as_of_date)
);

-- 9. Fund managers (tracked at parent-fund level: same team across Direct/Regular/Growth/IDCW)
CREATE TABLE IF NOT EXISTS fund_managers (
    id BIGSERIAL PRIMARY KEY,
    parent_fund_id VARCHAR(64) NOT NULL,
    manager_name VARCHAR(150) NOT NULL,
    role VARCHAR(60),
    start_date DATE NOT NULL,
    end_date DATE,
    source VARCHAR(60) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (parent_fund_id, manager_name, start_date)
);

CREATE INDEX IF NOT EXISTS idx_fund_managers_parent ON fund_managers(parent_fund_id);

-- 10. Static scheme profile (investor-fit, cost, regulatory documents)
CREATE TABLE IF NOT EXISTS fund_profile (
    scheme_code INTEGER PRIMARY KEY REFERENCES funds(scheme_code) ON DELETE CASCADE,
    launch_date DATE,
    exit_load_text VARCHAR(500),
    exit_load_pct NUMERIC(6, 4),
    exit_load_days INTEGER,
    min_sip_amount NUMERIC(14, 2),
    min_lumpsum_amount NUMERIC(14, 2),
    lock_in_years NUMERIC(4, 1),
    official_benchmark VARCHAR(150),
    sid_url VARCHAR(500),
    kim_url VARCHAR(500),
    source VARCHAR(60) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 11. Risk-free rate series (e.g. 91-day T-bill yield)
CREATE TABLE IF NOT EXISTS risk_free_rates (
    rate_date DATE PRIMARY KEY,
    rate_pct NUMERIC(6, 4) NOT NULL,
    source VARCHAR(60) NOT NULL
);

-- 12. Factor return series (MKT_RF, SMB, HML, WML, QMJ, LOWVOL, ...)
CREATE TABLE IF NOT EXISTS factor_returns (
    factor_code VARCHAR(30) NOT NULL,
    return_date DATE NOT NULL,
    return_pct NUMERIC(12, 6) NOT NULL,          -- period return in percent
    frequency CHAR(1) NOT NULL DEFAULT 'M' CHECK (frequency IN ('D', 'M')),
    source VARCHAR(60) NOT NULL,
    PRIMARY KEY (factor_code, return_date, frequency)
);

-- 13. Factor exposures per fund (history kept for drift)
CREATE TABLE IF NOT EXISTS fund_factor_exposures (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    window_months INTEGER NOT NULL,
    n_observations INTEGER NOT NULL,
    alpha_annual_pct NUMERIC(10, 4),
    r_squared NUMERIC(8, 4),
    exposures JSONB NOT NULL,                    -- {factor_code: {"beta": x, "t_stat": y}}
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, as_of_date)
);

-- 14. Brinson-Fachler sector attribution per month
CREATE TABLE IF NOT EXISTS fund_attribution (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    fund_return_pct NUMERIC(10, 4),
    benchmark_return_pct NUMERIC(10, 4),
    allocation_pct NUMERIC(10, 4),
    selection_pct NUMERIC(10, 4),
    interaction_pct NUMERIC(10, 4),
    coverage_pct NUMERIC(8, 4),                  -- share of fund weight with priced, sector-mapped holdings
    by_sector JSONB NOT NULL DEFAULT '[]'::jsonb,
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period_end)
);

-- 15. Peer ranks within normalized SEBI category
CREATE TABLE IF NOT EXISTS fund_peer_ranks (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    metric VARCHAR(20) NOT NULL,                 -- CAL_YEAR / TRAILING_1Y / TRAILING_3Y / TRAILING_5Y
    period_end DATE NOT NULL,
    sebi_category VARCHAR(100) NOT NULL,
    plan_type VARCHAR(20) NOT NULL,
    return_pct NUMERIC(10, 4) NOT NULL,
    rank INTEGER NOT NULL,                       -- 1 = best
    peer_count INTEGER NOT NULL,
    quartile SMALLINT NOT NULL CHECK (quartile BETWEEN 1 AND 4),
    percentile NUMERIC(6, 2) NOT NULL,           -- 100 = best
    PRIMARY KEY (scheme_code, metric, period_end)
);

CREATE INDEX IF NOT EXISTS idx_peer_ranks_category
    ON fund_peer_ranks(sebi_category, plan_type, metric, period_end);

CREATE TABLE IF NOT EXISTS category_return_stats (
    sebi_category VARCHAR(100) NOT NULL,
    plan_type VARCHAR(20) NOT NULL,
    metric VARCHAR(20) NOT NULL,
    period_end DATE NOT NULL,
    peer_count INTEGER NOT NULL,
    mean_pct NUMERIC(10, 4),
    median_pct NUMERIC(10, 4),
    p25_pct NUMERIC(10, 4),
    p75_pct NUMERIC(10, 4),
    PRIMARY KEY (sebi_category, plan_type, metric, period_end)
);

-- 16. Extra risk ratios & provenance on the latest-metrics table
ALTER TABLE fund_metrics_latest
    ADD COLUMN IF NOT EXISTS treynor_3y NUMERIC(10, 4),
    ADD COLUMN IF NOT EXISTS information_ratio_3y NUMERIC(10, 4),
    ADD COLUMN IF NOT EXISTS tracking_error_3y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS history_start_date DATE,
    ADD COLUMN IF NOT EXISTS benchmark_id INTEGER,
    ADD COLUMN IF NOT EXISTS risk_free_rate_pct NUMERIC(6, 4);

-- 17. Month-end snapshots of the metrics (history for trends / ranks)
CREATE TABLE IF NOT EXISTS fund_metrics_history (
    LIKE fund_metrics_latest INCLUDING DEFAULTS
);
ALTER TABLE fund_metrics_history ADD COLUMN IF NOT EXISTS snapshot_month DATE;
UPDATE fund_metrics_history SET snapshot_month = date_trunc('month', as_of_date)::date
    WHERE snapshot_month IS NULL;
ALTER TABLE fund_metrics_history ALTER COLUMN snapshot_month SET NOT NULL;
ALTER TABLE fund_metrics_history DROP CONSTRAINT IF EXISTS fund_metrics_history_pkey;
ALTER TABLE fund_metrics_history ADD PRIMARY KEY (scheme_code, snapshot_month);

-- 18. NAV anomaly resolution workflow
ALTER TABLE nav_anomalies
    ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS resolution VARCHAR(60);

-- Zero / negative NAVs are publication placeholders, never genuine prices: close them.
UPDATE nav_anomalies
SET status = 'REJECTED', resolution = 'NON_POSITIVE_NAV', resolved_at = NOW()
WHERE status = 'PENDING' AND incoming_nav <= 0;

CREATE INDEX IF NOT EXISTS idx_nav_anomalies_pending
    ON nav_anomalies(scheme_code, nav_date) WHERE status = 'PENDING';

-- 19. Job bookkeeping (dataset freshness exposed by the API)
CREATE TABLE IF NOT EXISTS job_runs (
    id BIGSERIAL PRIMARY KEY,
    job_name VARCHAR(60) NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status VARCHAR(10) NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    details JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_job_runs_name ON job_runs(job_name, started_at DESC);

-- 20. Reference-data import ledger (idempotent file imports)
CREATE TABLE IF NOT EXISTS reference_imports (
    id BIGSERIAL PRIMARY KEY,
    dataset VARCHAR(40) NOT NULL,
    source_uri VARCHAR(1000) NOT NULL,
    content_sha256 CHAR(64) NOT NULL,
    rows_loaded INTEGER NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (dataset, content_sha256)
);
