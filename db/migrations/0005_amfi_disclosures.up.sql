-- 0005: AMFI statutory disclosures (additive).
--   * fund_aum_quarterly: scheme-wise quarterly average AUM (AAUM), one row per plan/option
--   * amfi_disclosure_loads: ledger of loaded AMFI periods (makes the sync resumable)
--   * provenance of the fund-level AUM / TER snapshot kept on `funds`
--   * per-column provenance of TER inside fund_facts_monthly

CREATE TABLE IF NOT EXISTS fund_aum_quarterly (
    scheme_code INTEGER NOT NULL REFERENCES funds(scheme_code) ON DELETE CASCADE,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    aaum_cr NUMERIC(16, 2) NOT NULL,             -- total average AUM for the quarter, INR crore
    fof_domestic_cr NUMERIC(16, 2),              -- part held by domestic fund-of-funds, INR crore
    source VARCHAR(60) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scheme_code, period_end)
);

CREATE INDEX IF NOT EXISTS idx_fund_aum_quarterly_period ON fund_aum_quarterly(period_end);

CREATE TABLE IF NOT EXISTS amfi_disclosure_loads (
    dataset VARCHAR(20) NOT NULL,                -- AAUM / TER
    period_end DATE NOT NULL,
    period_label VARCHAR(60),
    rows_loaded INTEGER NOT NULL,
    rows_unmatched INTEGER NOT NULL DEFAULT 0,   -- source rows with no matching scheme
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (dataset, period_end)
);

ALTER TABLE funds
    ADD COLUMN IF NOT EXISTS aum_as_of_date DATE,
    ADD COLUMN IF NOT EXISTS aum_source VARCHAR(60),
    ADD COLUMN IF NOT EXISTS ter_as_of_date DATE;

ALTER TABLE fund_facts_monthly ADD COLUMN IF NOT EXISTS ter_source VARCHAR(60);
