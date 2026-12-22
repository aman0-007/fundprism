-- 0006: API v2 (additive).
--   * tax treatments for overseas fund-of-funds and listed gold / silver / overseas ETFs
--   * fund_period_ranks: category returns table (1M ... 10Y), refreshed nightly
--   * industry_aum_quarterly: AMFI AAUM and estimated flows per category and AMC
--   * new trailing metrics (2Y / 7Y / 10Y returns, 3Y max drawdown, full-history capture)
--   * fund_attribution.by_security: monthly contribution of each priced holding
--   * yield_curve: government bond yields by maturity (reference import)

-- Tax: OVERSEAS_FOF (long term after 24 months) and LISTED_NON_EQUITY (gold, silver and
-- overseas ETFs: long term after 12 months). Both at 12.5 % long term, slab rate otherwise.
ALTER TABLE funds DROP CONSTRAINT IF EXISTS funds_tax_treatment_check;
ALTER TABLE funds ADD CONSTRAINT funds_tax_treatment_check
    CHECK (tax_treatment IN ('EQUITY', 'DEBT_SLAB', 'HYBRID_NON_EQUITY', 'OVERSEAS_FOF',
                             'LISTED_NON_EQUITY'));

UPDATE funds SET tax_treatment = 'OVERSEAS_FOF'
WHERE tax_treatment IS NULL AND sebi_category = 'FoF Overseas';
UPDATE funds SET tax_treatment = 'LISTED_NON_EQUITY'
WHERE tax_treatment IS NULL AND sebi_category IN ('Gold ETF', 'Silver ETF', 'Overseas ETF');

-- Category returns table: one common end date for every fund, refreshed nightly.
CREATE TABLE IF NOT EXISTS fund_period_ranks (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period VARCHAR(4) NOT NULL,                  -- 1M / 3M / 6M / 1Y / 2Y / 3Y / 5Y / 7Y / 10Y
    sebi_category VARCHAR(100) NOT NULL,
    plan_type VARCHAR(20) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    start_nav NUMERIC(12, 4) NOT NULL,
    end_nav NUMERIC(12, 4) NOT NULL,
    return_pct NUMERIC(10, 4) NOT NULL,          -- plain up to 1Y, CAGR beyond
    rank INTEGER NOT NULL,                       -- 1 = best
    peer_count INTEGER NOT NULL,
    quartile SMALLINT NOT NULL CHECK (quartile BETWEEN 1 AND 4),
    previous_rank INTEGER,                       -- same period ending at the last month end
    previous_quartile SMALLINT,
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period)
);

CREATE INDEX IF NOT EXISTS idx_fund_period_ranks_category
    ON fund_period_ranks(sebi_category, plan_type, period);

-- Industry AUM: plan-level AAUM and flow estimates summed per quarter, category and AMC.
CREATE TABLE IF NOT EXISTS industry_aum_quarterly (
    period_end DATE NOT NULL,
    sebi_category VARCHAR(100) NOT NULL,         -- 'Unclassified' when the scheme has none
    amc_name VARCHAR(150) NOT NULL,
    aaum_cr NUMERIC(18, 2) NOT NULL,
    net_flow_est_cr NUMERIC(18, 2),              -- sum over plans with a flow estimate
    market_change_cr NUMERIC(18, 2),
    flow_covered_aaum_cr NUMERIC(18, 2) NOT NULL DEFAULT 0,  -- AAUM of those plans
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (period_end, sebi_category, amc_name)
);

-- New trailing metrics (latest row and month-end snapshots).
ALTER TABLE fund_metrics_latest
    ADD COLUMN IF NOT EXISTS ret_2y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS ret_7y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS ret_10y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS max_drawdown_3y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS upside_capture_max NUMERIC(10, 4),
    ADD COLUMN IF NOT EXISTS downside_capture_max NUMERIC(10, 4);
ALTER TABLE fund_metrics_history
    ADD COLUMN IF NOT EXISTS ret_2y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS ret_7y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS ret_10y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS max_drawdown_3y NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS upside_capture_max NUMERIC(10, 4),
    ADD COLUMN IF NOT EXISTS downside_capture_max NUMERIC(10, 4);

-- Monthly contribution of each priced holding (weight x price return), for /attribution.
ALTER TABLE fund_attribution
    ADD COLUMN IF NOT EXISTS by_security JSONB NOT NULL DEFAULT '[]'::jsonb;

-- Government bond yield curve (reference dataset `yield_curve`).
CREATE TABLE IF NOT EXISTS yield_curve (
    curve_date DATE NOT NULL,
    maturity_yrs NUMERIC(6, 3) NOT NULL,
    yield_pct NUMERIC(8, 4) NOT NULL,
    source VARCHAR(100),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (curve_date, maturity_yrs)
);
