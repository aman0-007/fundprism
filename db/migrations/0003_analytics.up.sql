-- 0003: analytics computed by the worker. Portfolio statistics, peer ranks and category
-- statistics, the category returns table, industry AUM, factor exposures and attribution.

-- Statistics of one holdings snapshot.
CREATE TABLE fund_portfolio_stats (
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
    sector_coverage_pct NUMERIC(8, 4),             -- share of equity weight with a known sector
    ytm_pct NUMERIC(8, 4),
    avg_maturity_yrs NUMERIC(8, 4),
    portfolio_pe NUMERIC(10, 4),
    portfolio_pb NUMERIC(10, 4),
    style_size VARCHAR(10),                        -- LARGE / MID / SMALL
    style_value VARCHAR(10),                       -- VALUE / BLEND / GROWTH
    turnover_est_pct NUMERIC(8, 2),                -- one-way, net of price moves
    is_complete BOOLEAN NOT NULL,                  -- weights sum to 95-105 %
    breakdowns JSONB NOT NULL DEFAULT '{}'::jsonb, -- sector / cap / rating / maturity / issuer / style weights
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, as_of_date)
);

-- Ranks within SEBI category and plan type at every month end.
CREATE TABLE fund_peer_ranks (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    metric VARCHAR(20) NOT NULL,                   -- CAL_YEAR / TRAILING_1Y / TRAILING_3Y / TRAILING_5Y
    period_end DATE NOT NULL,
    sebi_category VARCHAR(100) NOT NULL,
    plan_type VARCHAR(20) NOT NULL,
    return_pct NUMERIC(10, 4) NOT NULL,
    rank INTEGER NOT NULL,                         -- 1 = best
    peer_count INTEGER NOT NULL,
    quartile SMALLINT NOT NULL CHECK (quartile BETWEEN 1 AND 4),
    percentile NUMERIC(6, 2) NOT NULL,             -- 100 = best
    PRIMARY KEY (scheme_code, metric, period_end)
);

CREATE INDEX idx_peer_ranks_category
    ON fund_peer_ranks(sebi_category, plan_type, metric, period_end);

CREATE TABLE category_return_stats (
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

-- Category returns table: one common end date for every fund, refreshed nightly.
CREATE TABLE fund_period_ranks (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period VARCHAR(4) NOT NULL,                    -- 1M / 3M / 6M / 1Y / 2Y / 3Y / 5Y / 7Y / 10Y
    sebi_category VARCHAR(100) NOT NULL,
    plan_type VARCHAR(20) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    start_nav NUMERIC(12, 4) NOT NULL,
    end_nav NUMERIC(12, 4) NOT NULL,
    return_pct NUMERIC(10, 4) NOT NULL,            -- plain up to 1Y, CAGR beyond
    rank INTEGER NOT NULL,                         -- 1 = best
    peer_count INTEGER NOT NULL,
    quartile SMALLINT NOT NULL CHECK (quartile BETWEEN 1 AND 4),
    previous_rank INTEGER,                         -- same period ending at the last month end
    previous_quartile SMALLINT,
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period)
);

CREATE INDEX idx_fund_period_ranks_category
    ON fund_period_ranks(sebi_category, plan_type, period);

-- Industry AUM: plan-level AAUM and flow estimates summed per quarter, category and AMC.
CREATE TABLE industry_aum_quarterly (
    period_end DATE NOT NULL,
    sebi_category VARCHAR(100) NOT NULL,           -- 'Unclassified' when the scheme has none
    amc_name VARCHAR(150) NOT NULL,
    aaum_cr NUMERIC(18, 2) NOT NULL,
    net_flow_est_cr NUMERIC(18, 2),                -- sum over plans with a flow estimate
    market_change_cr NUMERIC(18, 2),
    flow_covered_aaum_cr NUMERIC(18, 2) NOT NULL DEFAULT 0,  -- AAUM of those plans
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (period_end, sebi_category, amc_name)
);

-- Factor regressions per fund (history kept for drift).
CREATE TABLE fund_factor_exposures (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    window_months INTEGER NOT NULL,
    n_observations INTEGER NOT NULL,
    alpha_annual_pct NUMERIC(10, 4),
    r_squared NUMERIC(8, 4),                       -- 0 to 100
    exposures JSONB NOT NULL,                      -- {factor_code: {"beta": x, "t_stat": y}}
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, as_of_date)
);

-- Monthly Brinson-Fachler sector attribution and per-holding contributions.
CREATE TABLE fund_attribution (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    benchmark_id INTEGER NOT NULL REFERENCES benchmarks(benchmark_id) ON DELETE CASCADE,
    fund_return_pct NUMERIC(10, 4),
    benchmark_return_pct NUMERIC(10, 4),
    allocation_pct NUMERIC(10, 4),
    selection_pct NUMERIC(10, 4),
    interaction_pct NUMERIC(10, 4),
    coverage_pct NUMERIC(8, 4),                    -- share of fund weight priced and sector-mapped
    by_sector JSONB NOT NULL DEFAULT '[]'::jsonb,
    by_security JSONB NOT NULL DEFAULT '[]'::jsonb, -- weight x price return per priced holding
    calculated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period_end)
);
