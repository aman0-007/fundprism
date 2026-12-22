DROP INDEX IF EXISTS idx_benchmark_constituents_isin;
ALTER TABLE benchmark_constituents DROP COLUMN IF EXISTS source;
