-- CHRONOS migration 001 — core schema for Tiger Cloud / TimescaleDB
-- Apply with: psql "$DATABASE_URL" -f 001_init.sql   (or `tiger db connect <service>`)
-- Hypertable/continuous-aggregate creation is guarded so the same file also
-- runs on plain PostgreSQL (e.g. a Tiger service without the time-series addon).

CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;
DO $$ BEGIN
  CREATE EXTENSION IF NOT EXISTS postgis;          -- optional: schema works without it
EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'postgis unavailable, skipping: %', SQLERRM;
END $$;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------- neighborhoods
CREATE TABLE IF NOT EXISTS neighborhoods (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    population      INT  NOT NULL DEFAULT 0,
    area_sq_km      NUMERIC NOT NULL DEFAULT 0,
    center_latitude DOUBLE PRECISION NOT NULL,
    center_longitude DOUBLE PRECISION NOT NULL,
    risk_profile    JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- roads
CREATE TABLE IF NOT EXISTS city_roads (
    id               TEXT PRIMARY KEY,
    road_name        TEXT NOT NULL,
    road_type        TEXT NOT NULL DEFAULT 'arterial',
    start_latitude   DOUBLE PRECISION NOT NULL,
    start_longitude  DOUBLE PRECISION NOT NULL,
    end_latitude     DOUBLE PRECISION NOT NULL,
    end_longitude    DOUBLE PRECISION NOT NULL,
    lanes            INT NOT NULL DEFAULT 2,
    speed_limit      INT NOT NULL DEFAULT 50,
    capacity         INT NOT NULL DEFAULT 1200,      -- vehicles/hour
    neighborhood_id  TEXT REFERENCES neighborhoods(id),
    status           TEXT NOT NULL DEFAULT 'open',
    geometry         JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [[lat,lng],...] polyline
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_roads_neighborhood ON city_roads(neighborhood_id);

-- ---------------------------------------------------------------- sensors
CREATE TABLE IF NOT EXISTS city_sensors (
    id               TEXT PRIMARY KEY,
    sensor_name      TEXT NOT NULL,
    sensor_type      TEXT NOT NULL CHECK (sensor_type IN
                       ('traffic','air_quality','weather','electricity','public_transport','water_level')),
    latitude         DOUBLE PRECISION NOT NULL,
    longitude        DOUBLE PRECISION NOT NULL,
    neighborhood_id  TEXT REFERENCES neighborhoods(id),
    road_id          TEXT REFERENCES city_roads(id),
    status           TEXT NOT NULL DEFAULT 'active',
    installation_date DATE,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_sensors_type_status ON city_sensors(sensor_type, status);
CREATE INDEX IF NOT EXISTS idx_sensors_geo ON city_sensors(latitude, longitude);

-- ---------------------------------------------------------------- traffic (hypertable)
CREATE TABLE IF NOT EXISTS traffic_metrics (
    time                TIMESTAMPTZ NOT NULL,
    sensor_id           TEXT REFERENCES city_sensors(id),
    road_id             TEXT NOT NULL REFERENCES city_roads(id),
    neighborhood_id     TEXT REFERENCES neighborhoods(id),
    latitude            DOUBLE PRECISION NOT NULL,
    longitude           DOUBLE PRECISION NOT NULL,
    vehicle_count       INT,
    average_speed       NUMERIC,
    congestion_index    NUMERIC,          -- 0..1 derived
    occupancy_percentage NUMERIC,
    vehicle_type        TEXT DEFAULT 'mixed',
    direction           TEXT DEFAULT 'both',
    PRIMARY KEY (time, road_id)
);
CREATE INDEX IF NOT EXISTS idx_traffic_road_time ON traffic_metrics(road_id, time DESC);

-- ---------------------------------------------------------------- air quality
CREATE TABLE IF NOT EXISTS air_quality_metrics (
    time        TIMESTAMPTZ NOT NULL,
    sensor_id   TEXT REFERENCES city_sensors(id),
    neighborhood_id TEXT REFERENCES neighborhoods(id),
    latitude    DOUBLE PRECISION NOT NULL,
    longitude   DOUBLE PRECISION NOT NULL,
    pm25 NUMERIC, pm10 NUMERIC, no2 NUMERIC, co NUMERIC, o3 NUMERIC,
    aqi  NUMERIC, temperature NUMERIC, humidity NUMERIC,
    PRIMARY KEY (time, sensor_id)
);
CREATE INDEX IF NOT EXISTS idx_air_neighborhood_time ON air_quality_metrics(neighborhood_id, time DESC);

-- ---------------------------------------------------------------- weather
CREATE TABLE IF NOT EXISTS weather_metrics (
    time            TIMESTAMPTZ NOT NULL,
    sensor_id       TEXT REFERENCES city_sensors(id),
    neighborhood_id TEXT REFERENCES neighborhoods(id),
    latitude        DOUBLE PRECISION NOT NULL,
    longitude       DOUBLE PRECISION NOT NULL,
    temperature NUMERIC, humidity NUMERIC, rainfall_mm NUMERIC,
    wind_speed NUMERIC, wind_direction NUMERIC, pressure NUMERIC, visibility NUMERIC,
    PRIMARY KEY (time, sensor_id)
);

-- ---------------------------------------------------------------- water level
CREATE TABLE IF NOT EXISTS water_level_metrics (
    time      TIMESTAMPTZ NOT NULL,
    sensor_id TEXT REFERENCES city_sensors(id),
    neighborhood_id TEXT REFERENCES neighborhoods(id),
    latitude  DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    level_m   NUMERIC, flood_risk NUMERIC,   -- flood_risk 0..1 indicator (not a hydraulic model)
    PRIMARY KEY (time, sensor_id)
);

-- ---------------------------------------------------------------- electricity
CREATE TABLE IF NOT EXISTS energy_metrics (
    time    TIMESTAMPTZ NOT NULL,
    sensor_id TEXT REFERENCES city_sensors(id),
    neighborhood_id TEXT NOT NULL REFERENCES neighborhoods(id),
    latitude  DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    consumption_kwh NUMERIC,
    renewable_generation_kwh NUMERIC,
    grid_load_percentage NUMERIC,
    voltage NUMERIC,
    PRIMARY KEY (time, neighborhood_id)
);

-- ---------------------------------------------------------------- public transport
CREATE TABLE IF NOT EXISTS transit_metrics (
    time TIMESTAMPTZ NOT NULL,
    vehicle_id TEXT NOT NULL,
    route_id   TEXT NOT NULL,
    latitude   DOUBLE PRECISION NOT NULL,
    longitude  DOUBLE PRECISION NOT NULL,
    passenger_count INT,
    delay_minutes NUMERIC,
    occupancy_percentage NUMERIC,
    speed_kmh NUMERIC,
    PRIMARY KEY (time, vehicle_id)
);
CREATE INDEX IF NOT EXISTS idx_transit_route_time ON transit_metrics(route_id, time DESC);

-- ---------------------------------------------------------------- scenarios
CREATE TABLE IF NOT EXISTS simulation_scenarios (
    id               TEXT PRIMARY KEY,
    scenario_name    TEXT NOT NULL,
    scenario_type    TEXT NOT NULL,
    description      TEXT DEFAULT '',
    parameters       JSONB NOT NULL DEFAULT '{}'::jsonb,
    baseline_start   TIMESTAMPTZ,
    baseline_end     TIMESTAMPTZ,
    simulation_start TIMESTAMPTZ,
    simulation_end   TIMESTAMPTZ,
    status           TEXT NOT NULL DEFAULT 'completed',
    model_version    TEXT NOT NULL DEFAULT 'chronos-sim-v1',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at     TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS simulation_results (
    id                  BIGSERIAL PRIMARY KEY,
    scenario_id         TEXT NOT NULL REFERENCES simulation_scenarios(id) ON DELETE CASCADE,
    time                TIMESTAMPTZ NOT NULL,
    neighborhood_id     TEXT REFERENCES neighborhoods(id),
    road_id             TEXT REFERENCES city_roads(id),
    predicted_traffic   NUMERIC,
    predicted_congestion NUMERIC,
    predicted_aqi       NUMERIC,
    predicted_energy_demand NUMERIC,
    predicted_flood_risk NUMERIC,
    confidence_lower    NUMERIC,
    confidence_upper    NUMERIC,
    model_version       TEXT NOT NULL DEFAULT 'chronos-sim-v1'
);
CREATE INDEX IF NOT EXISTS idx_simresults_scenario_time ON simulation_results(scenario_id, time);

-- ---------------------------------------------------------------- AI investigations + anomalies
CREATE TABLE IF NOT EXISTS ai_investigations (
    id               TEXT PRIMARY KEY,
    user_question    TEXT NOT NULL,
    investigation_type TEXT NOT NULL DEFAULT 'analytical',
    generated_sql    TEXT,
    result_summary   TEXT,
    evidence         JSONB NOT NULL DEFAULT '{}'::jsonb,
    recommendations  JSONB NOT NULL DEFAULT '[]'::jsonb,
    status           TEXT NOT NULL DEFAULT 'completed',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS anomaly_events (
    id              TEXT PRIMARY KEY,
    sensor_id       TEXT,
    neighborhood_id TEXT,
    metric_type     TEXT NOT NULL,
    observed_value  NUMERIC NOT NULL,
    expected_low    NUMERIC,
    expected_high   NUMERIC,
    z_score         NUMERIC,
    severity        TEXT NOT NULL DEFAULT 'low',   -- low|medium|high|critical
    detected_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    status          TEXT NOT NULL DEFAULT 'open',
    details         JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_anomalies_detected ON anomaly_events(detected_at DESC);

-- Provenance: 'simulation' (engine) vs 'open-meteo-live' (real-city ingest).
-- Also applied idempotently by 003_metric_source.sql on existing databases.
ALTER TABLE traffic_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE air_quality_metrics  ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE weather_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE water_level_metrics  ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE energy_metrics       ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';
ALTER TABLE transit_metrics      ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'simulation';

-- NOTE: hypertables are created by the backend (PostgresStore) in a separate
-- transaction AFTER this file commits. TimescaleDB 2.32/PG18 rejects
-- create_hypertable() in the same transaction that creates the table.
-- simulation_results intentionally stays a regular table (PK is a surrogate id).
