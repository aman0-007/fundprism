-- 0002: reference and disclosure data. Imported files, AMFI disclosures and values the worker
-- derives from stored data: securities, index constituents, fund facts, AUM, managers,
-- profiles, risk-free rates, factor returns and the government yield curve.

-- ISIN attributes: sector, market-cap class, debt terms.
CREATE TABLE security_master (
    isin VARCHAR(20) PRIMARY KEY,
    security_name VARCHAR(255),
    sector VARCHAR(100),
    industry VARCHAR(150),
    market_cap_class VARCHAR(10) CHECK (market_cap_class IN ('LARGE', 'MID', 'SMALL')),
    instrument_type VARCHAR(30),                   -- EQUITY / GSEC / SDL / TBILL / NCD / CP / CD / ...
    issuer VARCHAR(255),
    credit_rating VARCHAR(20),                     -- e.g. 'AAA', 'AA+', 'A1+', 'SOV'
    maturity_date DATE,
    coupon_pct NUMERIC(8, 4),
    source VARCHAR(60),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_security_master_issuer ON security_master(issuer);

-- Prices and valuations (style box, P/E-P/B, attribution, turnover).
CREATE TABLE security_valuations (
    isin VARCHAR(20) NOT NULL,
    as_of_date DATE NOT NULL,
    close_price NUMERIC(14, 4),
    market_cap_cr NUMERIC(16, 2),
    pe NUMERIC(10, 4),
    pb NUMERIC(10, 4),
    PRIMARY KEY (isin, as_of_date)
);

CREATE INDEX idx_security_valuations_date ON security_valuations(as_of_date);

-- Index constituents. Official imports win over rows derived from index-fund holdings
-- (source 'DERIVED_PROXY_HOLDINGS').
CREATE TABLE benchmark_constituents (
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    isin VARCHAR(20) NOT NULL,
    security_name VARCHAR(255),
    sector VARCHAR(100),
    weight_pct NUMERIC(7, 4) NOT NULL,
    source VARCHAR(60),
    PRIMARY KEY (benchmark_id, as_of_date, isin)
);

CREATE INDEX idx_benchmark_constituents_isin ON benchmark_constituents(isin);

-- Monthly fund facts (factsheet imports, AMFI TER): AUM, TER, flows, turnover, debt stats.
CREATE TABLE fund_facts_monthly (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    aum_cr NUMERIC(14, 2),
    ter_pct NUMERIC(6, 4),
    ter_source VARCHAR(60),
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

-- AMFI scheme-wise quarterly average AUM, one row per plan / option.
CREATE TABLE fund_aum_quarterly (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    aaum_cr NUMERIC(16, 2) NOT NULL,
    fof_domestic_cr NUMERIC(16, 2),                -- part held by domestic fund-of-funds
    source VARCHAR(60) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period_end)
);

CREATE INDEX idx_fund_aum_quarterly_period ON fund_aum_quarterly(period_end);

-- AMFI periods already loaded (makes the sync resumable).
CREATE TABLE amfi_disclosure_loads (
    dataset VARCHAR(20) NOT NULL,                  -- AAUM / TER
    period_end DATE NOT NULL,
    period_label VARCHAR(60),
    rows_loaded INTEGER NOT NULL,
    rows_unmatched INTEGER NOT NULL DEFAULT 0,     -- source rows with no matching scheme
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (dataset, period_end)
);

-- Fund managers, tracked per parent fund (same team for every plan and option).
CREATE TABLE fund_managers (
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

CREATE INDEX idx_fund_managers_parent ON fund_managers(parent_fund_id);

-- Static scheme profile: exit load, minimums, lock-in, documents.
CREATE TABLE fund_profile (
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

-- Risk-free rate (e.g. 91-day T-bill yield).
CREATE TABLE risk_free_rates (
    rate_date DATE PRIMARY KEY,
    rate_pct NUMERIC(6, 4) NOT NULL,
    source VARCHAR(60) NOT NULL
);

-- Factor returns (MKT_RF, SMB, HML, WML, QMJ, ...), period return in percent.
CREATE TABLE factor_returns (
    factor_code VARCHAR(30) NOT NULL,
    return_date DATE NOT NULL,
    return_pct NUMERIC(12, 6) NOT NULL,
    frequency CHAR(1) NOT NULL DEFAULT 'M' CHECK (frequency IN ('D', 'M')),
    source VARCHAR(60) NOT NULL,
    PRIMARY KEY (factor_code, return_date, frequency)
);

-- Government bond yield curve.
CREATE TABLE yield_curve (
    curve_date DATE NOT NULL,
    maturity_yrs NUMERIC(6, 3) NOT NULL,
    yield_pct NUMERIC(8, 4) NOT NULL,
    source VARCHAR(100),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (curve_date, maturity_yrs)
);

-- Reference files already imported (each distinct content once).
CREATE TABLE reference_imports (
    id BIGSERIAL PRIMARY KEY,
    dataset VARCHAR(40) NOT NULL,
    source_uri VARCHAR(1000) NOT NULL,
    content_sha256 CHAR(64) NOT NULL,
    rows_loaded INTEGER NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (dataset, content_sha256)
);
