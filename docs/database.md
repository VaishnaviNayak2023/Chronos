# CHRONOS Database — Tiger Cloud / TimescaleDB

## Migrations

| File | Contents |
|---|---|
| `database/migrations/001_init.sql` | Extensions, all tables (below), FKs/indexes, hypertable creation (guarded) |
| `database/continuous_aggregates/002_continuous_aggregates.sql` | `traffic_5min`, `traffic_hourly`, `air_hourly`, `weather_hourly`, `energy_hourly`, `transit_hourly` + refresh policies + 90-day raw retention on `traffic_metrics` (guarded) |

Apply manually: `psql "$DATABASE_URL" -f 001_init.sql` then `…002…sql`, or let the backend apply them on first connect (`PostgresStore._connect_and_seed`). **Verified on Tiger (TimescaleDB 2.32.2 / PG 18.7):** hypertables are created by the backend in a separate transaction after 001 commits — Timescale 2.32/PG18 rejects `create_hypertable()` in the same transaction as `CREATE TABLE` (this was found and fixed during live verification; an earlier DO-block version silently swallowed the error). `simulation_results` stays a regular table (surrogate PK). Guards make both files safe on plain PostgreSQL (Tiger service without the time-series addon).

## Tables

**Reference/geography:** `neighborhoods` (population, area, centre, `risk_profile` JSONB: flood/heat/industrial/low_lying), `city_roads` (type, lanes, speed limit, capacity vph, endpoints, polyline geometry JSONB), `city_sensors` (6 types: traffic, air_quality, weather, electricity, public_transport, water_level).

**Hypertables (partitioned by `time`, PK includes time):**
- `traffic_metrics` — vehicle_count, average_speed, congestion_index (0…1), occupancy
- `air_quality_metrics` — pm25/pm10/no2/co/o3, aqi (US EPA PM2.5), temperature, humidity
- `weather_metrics` — temperature, humidity, rainfall_mm, wind, pressure, visibility
- `water_level_metrics` — level_m, flood_risk indicator (0…1, rain × low-lying — not hydraulics)
- `energy_metrics` — consumption_kwh, renewable_generation_kwh, grid_load_percentage, voltage
- `transit_metrics` — passenger_count, delay_minutes, occupancy, speed_kmh (PK: time+vehicle)

**Scenarios/AI:** `simulation_scenarios` (params JSONB, baseline/sim windows, model_version), `simulation_results` (predictions + confidence bounds; also a hypertable), `ai_investigations` (question, generated_sql, evidence/recommendations JSONB), `anomaly_events` (observed vs expected range, z-score, severity).

## Continuous aggregates & policies

5-minute traffic (operational), hourly traffic/air/weather/energy/transit (reporting + agent queries). Refresh: 5-min CAGG every 5 min (3 h lookback); hourly CAGGs hourly (2 d lookback). Retention: raw traffic 90 days (adjust to your Tiger plan/storage).

## Seeding & ingestion

`PostgresStore` seeds reference data then batch-inserts one deterministic engine run (30 days hourly ≈ 38.6k rows) with `ON CONFLICT DO NOTHING` (idempotent; PKs dedupe). Live ticks append new hours; in fallback mode the identical engine feeds the in-memory store. To re-seed: `POST /api/ingest/reset` (fallback) or truncate + restart backend (Tiger).

## PostGIS

`CREATE EXTENSION postgis` is attempted in 001 (harmless if unavailable — coordinates are stored as lat/lng doubles + JSONB geometry, so spatial filters work either way; enable GiST/`geography` columns when your service offers PostGIS).

## Indexes

`(road_id,time)`, `(neighborhood_id,time)` per fact table, `(sensor_type,status)` + geo on sensors, `(scenario_id,time)` on results, `(detected_at)` on anomalies — matching the dominant query shapes (latest snapshot, range series, ranking).

## Verification queries (run via `tiger db connect` or MCP `db_query`)

```sql
SELECT count(*) FROM timescaledb_information.hypertables;
SELECT view_name, materialization_hypertable_name FROM timescaledb_information.continuous_aggregates;
SELECT road_id, avg(congestion_index) FROM traffic_metrics
 WHERE time > now() - interval '1 hour' GROUP BY 1 ORDER BY 2 DESC LIMIT 5;
```
