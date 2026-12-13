-- CHRONOS migration 003 — provenance column on metric hypertables.
-- 'simulation' = deterministic engine rows (default, backfills existing rows);
-- 'open-meteo-live' = real-city snapshots ingested via /api/real/ingest.
-- Idempotent: safe to re-run on every backend startup.

ALTER TABLE traffic_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE air_quality_metrics  ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE weather_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE water_level_metrics  ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE energy_metrics       ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE transit_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';

CREATE INDEX IF NOT EXISTS idx_traffic_source_time  ON traffic_metrics(source, time DESC);
CREATE INDEX IF NOT EXISTS idx_air_source_time      ON air_quality_metrics(source, time DESC);
CREATE INDEX IF NOT EXISTS idx_weather_source_time  ON weather_metrics(source, time DESC);
CREATE INDEX IF NOT EXISTS idx_water_source_time    ON water_level_metrics(source, time DESC);
CREATE INDEX IF NOT EXISTS idx_energy_source_time   ON energy_metrics(source, time DESC);
CREATE INDEX IF NOT EXISTS idx_transit_source_time  ON transit_metrics(source, time DESC);
