-- 0006: API v2 (additive).
--   * tax treatments for overseas fund-of-funds and listed gold / silver / overseas ETFs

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
