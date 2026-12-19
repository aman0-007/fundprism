CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Convert NAV and Benchmark tables into TimescaleDB Hypertables (1-year chunks)
SELECT create_hypertable(
    'nav_history',
    by_range('nav_date', INTERVAL '1 year'),
    if_not_exists => TRUE
);

SELECT create_hypertable(
    'benchmark_history',
    by_range('price_date', INTERVAL '1 year'),
    if_not_exists => TRUE
);

-- Enable native columnar compression segmented by fund/benchmark
ALTER TABLE nav_history SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'scheme_code',
    timescaledb.compress_orderby = 'nav_date DESC'
);

ALTER TABLE benchmark_history SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'benchmark_id',
    timescaledb.compress_orderby = 'price_date DESC'
);

-- Automatically compress chunks older than 30 days
SELECT add_compression_policy('nav_history', INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_compression_policy('benchmark_history', INTERVAL '30 days', if_not_exists => TRUE);