-- Reverts 0006 (drops only objects created by 0006)
UPDATE funds SET tax_treatment = NULL
WHERE tax_treatment IN ('OVERSEAS_FOF', 'LISTED_NON_EQUITY');
ALTER TABLE funds DROP CONSTRAINT IF EXISTS funds_tax_treatment_check;
ALTER TABLE funds ADD CONSTRAINT funds_tax_treatment_check
    CHECK (tax_treatment IN ('EQUITY', 'DEBT_SLAB', 'HYBRID_NON_EQUITY'));
