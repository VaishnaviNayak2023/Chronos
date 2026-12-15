-- Real traffic accrual: measured TomTom flow samples recorded over time.
-- (traffic_metrics.road_id FKs to the simulated city_roads, so real-city
-- flow samples live in their own table and can never pollute the twin.)
CREATE TABLE IF NOT EXISTS real_traffic_samples (
    time                TIMESTAMPTZ NOT NULL,
    city_id             TEXT NOT NULL,
    point_id            TEXT NOT NULL,
    point_name          TEXT,
    latitude            DOUBLE PRECISION,
    longitude           DOUBLE PRECISION,
    current_speed_kmh   NUMERIC,
    free_flow_speed_kmh NUMERIC,
    travel_time_ratio   NUMERIC,
    road_closure        BOOLEAN NOT NULL DEFAULT FALSE,
    source              TEXT NOT NULL DEFAULT 'tomtom-flow-recorder',
    PRIMARY KEY (time, city_id, point_id)
);
CREATE INDEX IF NOT EXISTS idx_real_traffic_city_time
    ON real_traffic_samples(city_id, time DESC);
