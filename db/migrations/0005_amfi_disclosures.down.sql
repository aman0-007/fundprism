-- Reverts 0005 (drops only objects created by 0005)
ALTER TABLE fund_facts_monthly DROP COLUMN IF EXISTS ter_source;

ALTER TABLE funds
    DROP COLUMN IF EXISTS ter_as_of_date,
    DROP COLUMN IF EXISTS aum_source,
    DROP COLUMN IF EXISTS aum_as_of_date;

DROP TABLE IF EXISTS amfi_disclosure_loads;
DROP INDEX IF EXISTS idx_fund_aum_quarterly_period;
DROP TABLE IF EXISTS fund_aum_quarterly;
