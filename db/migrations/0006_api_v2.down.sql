-- Reverts 0006 (drops only objects created by 0006)
DROP TABLE IF EXISTS yield_curve;
ALTER TABLE fund_attribution DROP COLUMN IF EXISTS by_security;
ALTER TABLE fund_metrics_history
    DROP COLUMN IF EXISTS downside_capture_max,
    DROP COLUMN IF EXISTS upside_capture_max,
    DROP COLUMN IF EXISTS max_drawdown_3y,
    DROP COLUMN IF EXISTS ret_10y,
    DROP COLUMN IF EXISTS ret_7y,
    DROP COLUMN IF EXISTS ret_2y;
ALTER TABLE fund_metrics_latest
    DROP COLUMN IF EXISTS downside_capture_max,
    DROP COLUMN IF EXISTS upside_capture_max,
    DROP COLUMN IF EXISTS max_drawdown_3y,
    DROP COLUMN IF EXISTS ret_10y,
    DROP COLUMN IF EXISTS ret_7y,
    DROP COLUMN IF EXISTS ret_2y;

DROP TABLE IF EXISTS industry_aum_quarterly;
DROP INDEX IF EXISTS idx_fund_period_ranks_category;
DROP TABLE IF EXISTS fund_period_ranks;

UPDATE funds SET tax_treatment = NULL
WHERE tax_treatment IN ('OVERSEAS_FOF', 'LISTED_NON_EQUITY');
ALTER TABLE funds DROP CONSTRAINT IF EXISTS funds_tax_treatment_check;
ALTER TABLE funds ADD CONSTRAINT funds_tax_treatment_check
    CHECK (tax_treatment IN ('EQUITY', 'DEBT_SLAB', 'HYBRID_NON_EQUITY'));
