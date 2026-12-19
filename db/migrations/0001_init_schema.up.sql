-- 1. Benchmarks Master (e.g., Nifty 50 TRI, Nifty Midcap 150 TRI)
CREATE TABLE benchmarks (
    benchmark_id SERIAL PRIMARY KEY,
    code VARCHAR(64) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    is_tri BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Mutual Funds Master Metadata
CREATE TABLE funds (
    scheme_code INTEGER PRIMARY KEY,
    parent_fund_id VARCHAR(64) NOT NULL,           -- Groups Direct/Regular & Growth/IDCW
    isin_growth VARCHAR(20),
    isin_reinvestment VARCHAR(20),
    scheme_name VARCHAR(255) NOT NULL,
    amc_name VARCHAR(150) NOT NULL,
    category VARCHAR(100) NOT NULL,                -- e.g., Flexi Cap, Small Cap, SIF, Life Cycle
    plan_type VARCHAR(20) NOT NULL CHECK (plan_type IN ('DIRECT', 'REGULAR')),
    option_type VARCHAR(20) NOT NULL CHECK (option_type IN ('GROWTH', 'IDCW')),
    is_passive BOOLEAN NOT NULL DEFAULT FALSE,     -- Switches UI to Tracking Error / Difference
    benchmark_id INTEGER REFERENCES benchmarks(benchmark_id),
    aum_cr NUMERIC(14, 2),
    ber_pct NUMERIC(6, 4),                         -- Base Expense Ratio (SEBI 2026)
    total_cost_pct NUMERIC(6, 4),                  -- BER + brokerage + statutory levies
    tax_treatment VARCHAR(30) CHECK (tax_treatment IN ('EQUITY', 'DEBT_SLAB', 'HYBRID_NON_EQUITY')),
    riskometer VARCHAR(30),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    merged_into_scheme_code INTEGER REFERENCES funds(scheme_code),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_funds_parent_id ON funds(parent_fund_id);
CREATE INDEX idx_funds_category ON funds(category);
CREATE INDEX idx_funds_amc ON funds(amc_name);

-- 3. Daily NAV History (Converted to TimescaleDB Hypertable in 000002)
CREATE TABLE nav_history (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    nav_date DATE NOT NULL,
    nav NUMERIC(12, 4) NOT NULL,
    PRIMARY KEY (scheme_code, nav_date)
);

-- 4. Daily Benchmark TRI History (Converted to TimescaleDB Hypertable in 000002)
CREATE TABLE benchmark_history (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    price_date DATE NOT NULL,
    close_value NUMERIC(14, 4) NOT NULL,
    PRIMARY KEY (benchmark_id, price_date)
);

-- 5. Pre-Computed Latest Metrics (Overwritten Nightly via UPSERT)
CREATE TABLE fund_metrics_latest (
    scheme_code INTEGER PRIMARY KEY REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    -- Trailing Returns (%)
    ret_1w NUMERIC(8, 4),
    ret_1m NUMERIC(8, 4),
    ret_3m NUMERIC(8, 4),
    ret_6m NUMERIC(8, 4),
    ret_1y NUMERIC(8, 4),
    ret_3y NUMERIC(8, 4),
    ret_5y NUMERIC(8, 4),
    ret_inception NUMERIC(8, 4),
    -- 3Y Risk Ratios
    std_dev_3y NUMERIC(8, 4),
    beta_3y NUMERIC(8, 4),
    alpha_3y NUMERIC(8, 4),
    sharpe_3y NUMERIC(8, 4),
    sortino_3y NUMERIC(8, 4),
    r_squared_3y NUMERIC(8, 4),
    -- Passive Metrics
    tracking_error_1y NUMERIC(8, 4),
    tracking_diff_1y NUMERIC(8, 4),
    -- Downside & Rolling Summary
    max_drawdown NUMERIC(8, 4),
    avg_rolling_3y NUMERIC(8, 4),
    min_rolling_3y NUMERIC(8, 4),
    max_rolling_3y NUMERIC(8, 4),
    upside_capture_3y NUMERIC(8, 4),
    downside_capture_3y NUMERIC(8, 4),
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Pre-Computed Chart Blobs (Rolling Curves, Drawdowns, Monthly Heatmaps)
CREATE TABLE fund_chart_series (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    series_type VARCHAR(40) NOT NULL,              -- 'rolling_3y', 'drawdown', 'monthly_heatmap'
    data JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, series_type)
);

-- 7. Monthly Portfolio Holdings (Bucket B)
CREATE TABLE fund_holdings (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    stock_isin VARCHAR(20) NOT NULL,
    stock_name VARCHAR(255) NOT NULL,
    asset_class VARCHAR(20) NOT NULL,              -- 'EQUITY', 'DEBT', 'CASH'
    sector VARCHAR(100),
    market_cap VARCHAR(20),                        -- 'LARGE', 'MID', 'SMALL'
    weight_pct NUMERIC(7, 4) NOT NULL,
    PRIMARY KEY (scheme_code, as_of_date, stock_isin)
);

CREATE INDEX idx_holdings_overlap ON fund_holdings(scheme_code, stock_isin);
CREATE INDEX idx_holdings_as_of ON fund_holdings(as_of_date DESC);

-- 8. Circuit Breaker Quarantine Table (Flags ±15% Single-Day NAV Spikes)
CREATE TABLE nav_anomalies (
    id BIGSERIAL PRIMARY KEY,
    scheme_code INTEGER NOT NULL,
    nav_date DATE NOT NULL,
    prev_nav NUMERIC(12, 4),
    incoming_nav NUMERIC(12, 4) NOT NULL,
    pct_change NUMERIC(8, 4),
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);