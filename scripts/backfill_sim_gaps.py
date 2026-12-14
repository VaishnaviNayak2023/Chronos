"""Backfill missing simulated hours in Tiger Cloud.

Finds whole missing hours (per metric table, source='simulation') inside each
table's existing time range and regenerates them with the exact tick
semantics of database/store.py LocalStore.tick (per-hour RNG seeded by
timestamp; per-date DayPlan), then inserts with ON CONFLICT DO NOTHING.
Simulation tables only — real-ingested rows (source != 'simulation') are
never touched, and GTFS-scheduled transit rows are ignored by the source
filter.

Usage (from repo root):  python scripts/backfill_sim_gaps.py
"""
from __future__ import annotations
import os, random, sys
from datetime import timedelta

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from database.store import _load_env_files
_load_env_files()

from simulation.engine import Engine, DayPlan

SEED = 42
DAY_SEED = SEED + 99  # LocalStore._day_rng_seed = seed + 99

# table -> (LocalStore.tables key, INSERT with named params, PK conflict target or "")
TABLES = {
    "traffic_metrics": ("traffic",
        "INSERT INTO traffic_metrics(time,sensor_id,road_id,neighborhood_id,latitude,longitude,vehicle_count,average_speed,congestion_index,occupancy_percentage,vehicle_type,direction) "
        "VALUES (%(time)s,%(sensor_id)s,%(road_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(vehicle_count)s,%(average_speed)s,%(congestion_index)s,%(occupancy_percentage)s,%(vehicle_type)s,%(direction)s) "
        "ON CONFLICT DO NOTHING"),
    "air_quality_metrics": ("air",
        "INSERT INTO air_quality_metrics(time,sensor_id,neighborhood_id,latitude,longitude,pm25,pm10,no2,co,o3,aqi,temperature,humidity) "
        "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(pm25)s,%(pm10)s,%(no2)s,%(co)s,%(o3)s,%(aqi)s,%(temperature)s,%(humidity)s) "
        "ON CONFLICT DO NOTHING"),
    "weather_metrics": ("weather",
        "INSERT INTO weather_metrics(time,sensor_id,neighborhood_id,latitude,longitude,temperature,humidity,rainfall_mm,wind_speed,wind_direction,pressure,visibility) "
        "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(temperature)s,%(humidity)s,%(rainfall_mm)s,%(wind_speed)s,%(wind_direction)s,%(pressure)s,%(visibility)s) "
        "ON CONFLICT DO NOTHING"),
    "energy_metrics": ("energy",
        "INSERT INTO energy_metrics(time,sensor_id,neighborhood_id,latitude,longitude,consumption_kwh,renewable_generation_kwh,grid_load_percentage,voltage) "
        "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(consumption_kwh)s,%(renewable_generation_kwh)s,%(grid_load_percentage)s,%(voltage)s) "
        "ON CONFLICT DO NOTHING"),
    "water_level_metrics": ("water",
        "INSERT INTO water_level_metrics(time,sensor_id,neighborhood_id,latitude,longitude,level_m,flood_risk) "
        "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(level_m)s,%(flood_risk)s) "
        "ON CONFLICT DO NOTHING"),
    "transit_metrics": ("transit",
        "INSERT INTO transit_metrics(time,vehicle_id,route_id,latitude,longitude,passenger_count,delay_minutes,occupancy_percentage,speed_kmh) "
        "VALUES (%(time)s,%(vehicle_id)s,%(route_id)s,%(latitude)s,%(longitude)s,%(passenger_count)s,%(delay_minutes)s,%(occupancy_percentage)s,%(speed_kmh)s) "
        "ON CONFLICT DO NOTHING"),
}

def missing_hours(cur, table: str) -> list:
    cur.execute(f"""
        SELECT g FROM generate_series(
          (SELECT min(time) FROM {table} WHERE source='simulation'),
          (SELECT max(time) FROM {table} WHERE source='simulation'),
          interval '1 hour') g
        WHERE NOT EXISTS (SELECT 1 FROM {table} x WHERE x.time = g AND x.source='simulation')
        ORDER BY g
    """)
    return [r[0] for r in cur.fetchall()]

def gen_hour(engine: Engine, ts, plan_cache: dict):
    """Replicate LocalStore.tick generation for one hour (profile normal)."""
    rng = random.Random(int(ts.timestamp()) % (2 ** 31) + DAY_SEED)
    day = ts.date()
    if day not in plan_cache:
        day_rng = random.Random(DAY_SEED + ts.day * 131 + int(ts.timestamp()) // 86400)
        plan_cache[day] = DayPlan(day_rng, "normal")
    return engine.generate_hour(rng, ts, plan_cache[day], "normal", None)

def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("ERROR: DATABASE_URL not configured", file=sys.stderr)
        return 2
    import psycopg
    engine = Engine(SEED)
    plan_cache: dict = {}
    total_inserted = 0
    with psycopg.connect(url, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            for table, (key, sql) in TABLES.items():
                gaps = missing_hours(cur, table)
                if not gaps:
                    print(f"{table}: no missing hours")
                    continue
                rows = []
                for ts in gaps:
                    rows.extend(gen_hour(engine, ts, plan_cache)[key])
                cur.executemany(sql, rows)
                conn.commit()
                after = missing_hours(cur, table)
                total_inserted += len(rows)
                print(f"{table}: backfilled {len(gaps)} hour(s) {gaps[0]} .. {gaps[-1]} "
                      f"({len(rows)} rows attempted); missing now: {len(after)}")
    print(f"Done. Total rows attempted: {total_inserted}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
