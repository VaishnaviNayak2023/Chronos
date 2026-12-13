-- CHRONOS migration 002 — continuous aggregates (TimescaleDB)
-- Apply after 001_init.sql on a Tiger Cloud service with the time-series addon.
-- On plain PostgreSQL these statements are skipped by the guard.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN

    CREATE MATERIALIZED VIEW IF NOT EXISTS traffic_5min
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('5 minutes', time) AS bucket, road_id, neighborhood_id,
             AVG(vehicle_count) AS avg_vehicle_count,
             AVG(average_speed) AS avg_speed,
             AVG(congestion_index) AS avg_congestion,
             AVG(occupancy_percentage) AS avg_occupancy
      FROM traffic_metrics GROUP BY 1,2,3 WITH NO DATA;

    CREATE MATERIALIZED VIEW IF NOT EXISTS traffic_hourly
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('1 hour', time) AS bucket, road_id, neighborhood_id,
             AVG(vehicle_count) AS avg_vehicle_count,
             AVG(average_speed) AS avg_speed,
             AVG(congestion_index) AS avg_congestion
      FROM traffic_metrics GROUP BY 1,2,3 WITH NO DATA;

    CREATE MATERIALIZED VIEW IF NOT EXISTS air_hourly
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('1 hour', time) AS bucket, neighborhood_id,
             AVG(pm25) AS avg_pm25, AVG(pm10) AS avg_pm10, AVG(no2) AS avg_no2,
             AVG(co) AS avg_co, AVG(o3) AS avg_o3, AVG(aqi) AS avg_aqi,
             AVG(temperature) AS avg_temperature, AVG(humidity) AS avg_humidity
      FROM air_quality_metrics GROUP BY 1,2 WITH NO DATA;

    CREATE MATERIALIZED VIEW IF NOT EXISTS weather_hourly
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('1 hour', time) AS bucket, neighborhood_id,
             AVG(temperature) AS avg_temperature, AVG(humidity) AS avg_humidity,
             SUM(rainfall_mm) AS total_rainfall_mm,
             AVG(wind_speed) AS avg_wind_speed, AVG(pressure) AS avg_pressure
      FROM weather_metrics GROUP BY 1,2 WITH NO DATA;

    CREATE MATERIALIZED VIEW IF NOT EXISTS energy_hourly
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('1 hour', time) AS bucket, neighborhood_id,
             AVG(consumption_kwh) AS avg_consumption_kwh,
             AVG(renewable_generation_kwh) AS avg_renewable_kwh,
             AVG(grid_load_percentage) AS avg_grid_load
      FROM energy_metrics GROUP BY 1,2 WITH NO DATA;

    CREATE MATERIALIZED VIEW IF NOT EXISTS transit_hourly
    WITH (timescaledb.continuous) AS
      SELECT time_bucket('1 hour', time) AS bucket, route_id,
             AVG(passenger_count) AS avg_passengers,
             AVG(delay_minutes) AS avg_delay_minutes,
             AVG(occupancy_percentage) AS avg_occupancy,
             AVG(speed_kmh) AS avg_speed_kmh
      FROM transit_metrics GROUP BY 1,2 WITH NO DATA;

    -- Refresh policies (best-effort; older Timescale versions accept these)
    BEGIN PERFORM add_continuous_aggregate_policy('traffic_5min',
      start_offset => INTERVAL '3 hours', end_offset => INTERVAL '5 minutes', schedule_interval => INTERVAL '5 minutes');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy traffic_5min: %', SQLERRM; END;

    BEGIN PERFORM add_continuous_aggregate_policy('traffic_hourly',
      start_offset => INTERVAL '2 days', end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '1 hour');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy traffic_hourly: %', SQLERRM; END;

    BEGIN PERFORM add_continuous_aggregate_policy('air_hourly',
      start_offset => INTERVAL '2 days', end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '1 hour');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy air_hourly: %', SQLERRM; END;

    BEGIN PERFORM add_continuous_aggregate_policy('weather_hourly',
      start_offset => INTERVAL '2 days', end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '1 hour');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy weather_hourly: %', SQLERRM; END;

    BEGIN PERFORM add_continuous_aggregate_policy('energy_hourly',
      start_offset => INTERVAL '2 days', end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '1 hour');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy energy_hourly: %', SQLERRM; END;

    BEGIN PERFORM add_continuous_aggregate_policy('transit_hourly',
      start_offset => INTERVAL '2 days', end_offset => INTERVAL '1 hour', schedule_interval => INTERVAL '1 hour');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'policy transit_hourly: %', SQLERRM; END;

    -- Retention: keep raw 5-min data 90 days, hourly aggregates 2 years (adjust to plan)
    BEGIN PERFORM add_retention_policy('traffic_metrics', INTERVAL '90 days');
    EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'retention traffic: %', SQLERRM; END;
  END IF;
END $$;
