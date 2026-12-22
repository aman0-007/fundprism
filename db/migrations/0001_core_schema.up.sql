-- 0001: core schema. Fund and benchmark masters, daily NAV / index history (TimescaleDB
-- hypertables), pre-computed metrics and chart series, holdings, NAV anomalies, job runs.
--
-- Units used in every migration:
--   *_pct -> percent (1.25 = 1.25 %), *_cr -> INR crore, *_yrs -> years.

CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Benchmarks: official index series or index-fund NAV proxies.
CREATE TABLE benchmarks (
    benchmark_id SERIAL PRIMARY KEY,
    code VARCHAR(64) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    is_tri BOOLEAN NOT NULL DEFAULT TRUE,
    source VARCHAR(20) NOT NULL DEFAULT 'INDEX_TRI'
        CHECK (source IN ('INDEX_TRI', 'INDEX_PRICE', 'PROXY_FUND')),
    proxy_scheme_code INTEGER,                     -- index fund whose NAV stands in (PROXY_FUND)
    asset_class VARCHAR(20),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Fund master: one row per plan / option (AMFI scheme code).
CREATE TABLE funds (
    scheme_code INTEGER PRIMARY KEY,
    parent_fund_id VARCHAR(64) NOT NULL,           -- groups Direct/Regular and Growth/IDCW
    isin_growth VARCHAR(20),
    isin_reinvestment VARCHAR(20),
    scheme_name VARCHAR(255) NOT NULL,
    amc_name VARCHAR(150) NOT NULL,
    category VARCHAR(100) NOT NULL,                -- AMFI section header as published
    sebi_category VARCHAR(100),                    -- normalized SEBI category, e.g. 'Large Cap Fund'
    category_group VARCHAR(30),                    -- EQUITY / DEBT / HYBRID / SOLUTION / INDEX / ETF / FOF / OTHER
    plan_type VARCHAR(20) NOT NULL CHECK (plan_type IN ('DIRECT', 'REGULAR')),
    option_type VARCHAR(20) NOT NULL CHECK (option_type IN ('GROWTH', 'IDCW', 'BONUS')),
    is_passive BOOLEAN NOT NULL DEFAULT FALSE,
    benchmark_id INTEGER REFERENCES benchmarks(benchmark_id),
    benchmark_source VARCHAR(20),                  -- OFFICIAL / PASSIVE_RULE / CATEGORY_RULE
    aum_cr NUMERIC(14, 2),
    aum_as_of_date DATE,
    aum_source VARCHAR(60),
    ber_pct NUMERIC(6, 4),                         -- base expense ratio
    total_cost_pct NUMERIC(6, 4),                  -- TER (AMFI)
    ter_as_of_date DATE,
    tax_treatment VARCHAR(30) CHECK (tax_treatment IN ('EQUITY', 'DEBT_SLAB', 'HYBRID_NON_EQUITY',
                                                      'OVERSEAS_FOF', 'LISTED_NON_EQUITY')),
    riskometer VARCHAR(30),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    merged_into_scheme_code INTEGER REFERENCES funds(scheme_code),
    amfi_last_seen DATE,                           -- last NAVAll.txt date that listed the scheme
    history_backfilled_at TIMESTAMPTZ,             -- full MFapi history loaded
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_funds_parent_id ON funds(parent_fund_id);
CREATE INDEX idx_funds_category ON funds(category);
CREATE INDEX idx_funds_sebi_category ON funds(sebi_category);
CREATE INDEX idx_funds_amc ON funds(amc_name);
CREATE INDEX idx_funds_benchmark ON funds(benchmark_id);

-- Daily NAVs and index levels: hypertables (1-year chunks), compressed after 30 days.
CREATE TABLE nav_history (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    nav_date DATE NOT NULL,
    nav NUMERIC(12, 4) NOT NULL,
    PRIMARY KEY (scheme_code, nav_date)
);

CREATE TABLE benchmark_history (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    price_date DATE NOT NULL,
    close_value NUMERIC(14, 4) NOT NULL,
    PRIMARY KEY (benchmark_id, price_date)
);

SELECT create_hypertable('nav_history', by_range('nav_date', INTERVAL '1 year'));
SELECT create_hypertable('benchmark_history', by_range('price_date', INTERVAL '1 year'));

ALTER TABLE nav_history SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'scheme_code',
    timescaledb.compress_orderby = 'nav_date DESC'
);
ALTER TABLE benchmark_history SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'benchmark_id',
    timescaledb.compress_orderby = 'price_date DESC'
);

SELECT add_compression_policy('nav_history', INTERVAL '30 days');
SELECT add_compression_policy('benchmark_history', INTERVAL '30 days');

-- Latest metrics per scheme (overwritten nightly).
CREATE TABLE fund_metrics_latest (
    scheme_code INTEGER PRIMARY KEY REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    history_start_date DATE,
    benchmark_id INTEGER,
    risk_free_rate_pct NUMERIC(6, 4),
    -- trailing returns: plain up to 1Y, CAGR beyond
    ret_1w NUMERIC(8, 4),
    ret_1m NUMERIC(8, 4),
    ret_3m NUMERIC(8, 4),
    ret_6m NUMERIC(8, 4),
    ret_1y NUMERIC(8, 4),
    ret_2y NUMERIC(8, 4),
    ret_3y NUMERIC(8, 4),
    ret_5y NUMERIC(8, 4),
    ret_7y NUMERIC(8, 4),
    ret_10y NUMERIC(8, 4),
    ret_inception NUMERIC(8, 4),
    -- 3Y risk ratios
    std_dev_3y NUMERIC(8, 4),
    beta_3y NUMERIC(8, 4),
    alpha_3y NUMERIC(8, 4),
    sharpe_3y NUMERIC(8, 4),
    sortino_3y NUMERIC(8, 4),
    r_squared_3y NUMERIC(8, 4),
    treynor_3y NUMERIC(10, 4),
    information_ratio_3y NUMERIC(10, 4),
    tracking_error_3y NUMERIC(8, 4),
    -- passive funds
    tracking_error_1y NUMERIC(8, 4),
    tracking_diff_1y NUMERIC(8, 4),
    -- drawdown, rolling and capture
    max_drawdown NUMERIC(8, 4),
    max_drawdown_3y NUMERIC(8, 4),
    avg_rolling_3y NUMERIC(8, 4),
    min_rolling_3y NUMERIC(8, 4),
    max_rolling_3y NUMERIC(8, 4),
    upside_capture_3y NUMERIC(8, 4),
    downside_capture_3y NUMERIC(8, 4),
    upside_capture_max NUMERIC(10, 4),
    downside_capture_max NUMERIC(10, 4),
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Month-end snapshots of the same metrics (one row per scheme and month).
CREATE TABLE fund_metrics_history (
    scheme_code INTEGER NOT NULL,
    snapshot_month DATE NOT NULL,
    as_of_date DATE NOT NULL,
    history_start_date DATE,
    benchmark_id INTEGER,
    risk_free_rate_pct NUMERIC(6, 4),
    ret_1w NUMERIC(8, 4),
    ret_1m NUMERIC(8, 4),
    ret_3m NUMERIC(8, 4),
    ret_6m NUMERIC(8, 4),
    ret_1y NUMERIC(8, 4),
    ret_2y NUMERIC(8, 4),
    ret_3y NUMERIC(8, 4),
    ret_5y NUMERIC(8, 4),
    ret_7y NUMERIC(8, 4),
    ret_10y NUMERIC(8, 4),
    ret_inception NUMERIC(8, 4),
    std_dev_3y NUMERIC(8, 4),
    beta_3y NUMERIC(8, 4),
    alpha_3y NUMERIC(8, 4),
    sharpe_3y NUMERIC(8, 4),
    sortino_3y NUMERIC(8, 4),
    r_squared_3y NUMERIC(8, 4),
    treynor_3y NUMERIC(10, 4),
    information_ratio_3y NUMERIC(10, 4),
    tracking_error_3y NUMERIC(8, 4),
    tracking_error_1y NUMERIC(8, 4),
    tracking_diff_1y NUMERIC(8, 4),
    max_drawdown NUMERIC(8, 4),
    max_drawdown_3y NUMERIC(8, 4),
    avg_rolling_3y NUMERIC(8, 4),
    min_rolling_3y NUMERIC(8, 4),
    max_rolling_3y NUMERIC(8, 4),
    upside_capture_3y NUMERIC(8, 4),
    downside_capture_3y NUMERIC(8, 4),
    upside_capture_max NUMERIC(10, 4),
    downside_capture_max NUMERIC(10, 4),
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, snapshot_month)
);

-- Pre-computed chart series (rolling returns, drawdown, heatmaps, rolling risk).
CREATE TABLE fund_chart_series (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    series_type VARCHAR(40) NOT NULL,
    data JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, series_type)
);

CREATE TABLE benchmark_chart_series (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    series_type VARCHAR(40) NOT NULL,
    data JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (benchmark_id, series_type)
);

-- Monthly portfolio disclosures.
CREATE TABLE fund_holdings (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    stock_isin VARCHAR(20) NOT NULL,
    stock_name VARCHAR(255) NOT NULL,
    asset_class VARCHAR(20) NOT NULL,              -- EQUITY / DEBT / CASH / OTHER
    sector VARCHAR(100),
    industry VARCHAR(150),
    market_cap VARCHAR(20),                        -- LARGE / MID / SMALL
    issuer VARCHAR(255),
    credit_rating VARCHAR(20),
    maturity_date DATE,
    ytm_pct NUMERIC(8, 4),
    weight_pct NUMERIC(7, 4) NOT NULL,
    market_value_cr NUMERIC(16, 4),
    quantity NUMERIC(20, 4),
    PRIMARY KEY (scheme_code, as_of_date, stock_isin)
);

CREATE INDEX idx_holdings_overlap ON fund_holdings(scheme_code, stock_isin);
CREATE INDEX idx_holdings_as_of ON fund_holdings(as_of_date DESC);

-- NAV moves held back by the circuit breaker until confirmed or rejected.
CREATE TABLE nav_anomalies (
    id BIGSERIAL PRIMARY KEY,
    scheme_code INTEGER NOT NULL,
    nav_date DATE NOT NULL,
    prev_nav NUMERIC(12, 4),
    incoming_nav NUMERIC(12, 4) NOT NULL,
    pct_change NUMERIC(8, 4),
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    resolution VARCHAR(60)
);

CREATE INDEX idx_nav_anomalies_pending
    ON nav_anomalies(scheme_code, nav_date) WHERE status = 'PENDING';

-- Worker job runs (dataset freshness shown by /data-status).
CREATE TABLE job_runs (
    id BIGSERIAL PRIMARY KEY,
    job_name VARCHAR(60) NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status VARCHAR(10) NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'SUCCESS', 'FAILED')),
    details JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX idx_job_runs_name ON job_runs(job_name, started_at DESC);
