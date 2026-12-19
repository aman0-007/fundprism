SELECT remove_compression_policy('benchmark_history', if_exists => TRUE);

SELECT remove_compression_policy('nav_history', if_exists => TRUE);

ALTER TABLE benchmark_history SET (timescaledb.compress = false);

ALTER TABLE nav_history SET (timescaledb.compress = false);

SELECT hypertable_to_table('benchmark_history');
SELECT hypertable_to_table('nav_history');

DROP EXTENSION IF EXISTS timescaledb;