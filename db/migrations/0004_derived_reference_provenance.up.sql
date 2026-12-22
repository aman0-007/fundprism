-- 0004: provenance for benchmark constituents.
-- Constituents can now be derived from index-fund portfolio disclosures (source
-- 'DERIVED_PROXY_HOLDINGS'); official imports always take precedence over derived rows.
ALTER TABLE benchmark_constituents ADD COLUMN IF NOT EXISTS source VARCHAR(60);

CREATE INDEX IF NOT EXISTS idx_benchmark_constituents_isin ON benchmark_constituents(isin);
