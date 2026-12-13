"""Persist real-city snapshots into Tiger hypertables with provenance.

Real rows land in weather_metrics / air_quality_metrics with
source='open-meteo-live' (migration 003), alongside source='simulation'
rows — dashboards and SQL can tell them apart instead of mixing silently.
Neighborhoods and sensors are registered on first ingest (FK targets),
inserts are ON CONFLICT DO NOTHING keyed by (time, sensor_id), so
re-ingesting the same snapshot is idempotent.

Traffic/transit/energy/water real rows are NOT written here: traffic needs
road FKs + a TomTom key, transit needs GTFS. Only weather + air quality,
which Open-Meteo supplies key-free for every coordinate on Earth.
"""
from __future__ import annotations
import logging, re
from datetime import datetime, timedelta, timezone

log = logging.getLogger("chronos.real_ingest")
SOURCE_LABEL = "open-meteo-live"

def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "custom").lower()).strip("_") or "custom"

def _observed_utc(local_iso: str | None, offset_s) -> datetime | None:
    if not local_iso:
        return None
    try:
        naive = datetime.fromisoformat(local_iso)
    except ValueError:
        return None
    off = int(offset_s or 0)
    return (naive - timedelta(seconds=off)).replace(tzinfo=timezone.utc)

def ingest_snapshot(store, snapshot: dict) -> dict:
    conn = getattr(store, "conn", None)
    if conn is None or store.mode != "tiger-cloud-postgres":
        raise ValueError("real ingestion requires the Tiger/Postgres store (set DATABASE_URL); "
                         "local-simulation-fallback does not persist real feeds")
    city_key = _slug(snapshot.get("city") or snapshot.get("city_name") or "custom")
    inserted_weather = inserted_air = points = 0
    with store._db_lock:
        cur = conn.cursor()
        try:
            for row in snapshot.get("neighborhoods", []):
                points += 1
                nid = f"real_{city_key}_{_slug(row['id'])}"[:60]
                cur.execute(
                    "INSERT INTO neighborhoods(id,name,population,area_sq_km,center_latitude,center_longitude) "
                    "VALUES (%s,%s,0,0,%s,%s) ON CONFLICT (id) DO NOTHING",
                    (nid, f"{snapshot.get('city_name')} — {row['name']}"[:120], row["lat"], row["lng"]))
                wx_sensor = f"real_wx_{city_key}_{_slug(row['id'])}"[:60]
                air_sensor = f"real_air_{city_key}_{_slug(row['id'])}"[:60]
                for sid, stype, sname in ((wx_sensor, "weather", f"Open-Meteo weather {row['name']}"),
                                          (air_sensor, "air_quality", f"Open-Meteo air {row['name']}")):
                    cur.execute(
                        "INSERT INTO city_sensors(id,sensor_name,sensor_type,latitude,longitude,neighborhood_id) "
                        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                        (sid, sname[:120], stype, row["lat"], row["lng"], nid))
                w = row.get("weather") or {}
                a = row.get("air") or {}
                wt = _observed_utc(w.get("observed_at"), w.get("utc_offset_seconds"))
                if wt and w.get("temperature_c") is not None:
                    cur.execute(
                        "INSERT INTO weather_metrics(time,sensor_id,neighborhood_id,latitude,longitude,"
                        "temperature,humidity,rainfall_mm,wind_speed,wind_direction,pressure,source) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (wt, wx_sensor, nid, row["lat"], row["lng"], w.get("temperature_c"),
                         w.get("humidity_%"), w.get("precipitation_mm"), w.get("wind_speed_kmh"),
                         w.get("wind_direction_deg"), w.get("pressure_hpa"), SOURCE_LABEL))
                    inserted_weather += max(0, cur.rowcount or 0)
                at = _observed_utc(a.get("observed_at"), a.get("utc_offset_seconds"))
                if at and (a.get("pm25_ugm3") is not None or a.get("aqi") is not None):
                    cur.execute(
                        "INSERT INTO air_quality_metrics(time,sensor_id,neighborhood_id,latitude,longitude,"
                        "pm25,pm10,no2,co,o3,aqi,temperature,humidity,source) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (at, air_sensor, nid, row["lat"], row["lng"], a.get("pm25_ugm3"),
                         a.get("pm10_ugm3"), a.get("no2_ugm3"), a.get("co_ugm3"), a.get("o3_ugm3"),
                         a.get("aqi"), w.get("temperature_c"), w.get("humidity_%"), SOURCE_LABEL))
                    inserted_air += max(0, cur.rowcount or 0)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
    return {"city": snapshot.get("city"), "city_name": snapshot.get("city_name"),
            "source": SOURCE_LABEL, "points": points,
            "inserted_weather": inserted_weather, "inserted_air": inserted_air,
            "ingested_at": datetime.now(timezone.utc).isoformat()}

def source_summary(store) -> dict:
    """Row counts by provenance label, per metric table (Tiger mode only)."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        return {"mode": store.mode, "tables": {},
                "note": "source breakdown requires Tiger/Postgres; local fallback is simulation-only by definition"}
    tables = {}
    for t in ("traffic_metrics", "air_quality_metrics", "weather_metrics",
              "energy_metrics", "transit_metrics", "water_level_metrics"):
        try:
            rows = store.execute_readonly(
                f"SELECT source, count(*) AS n FROM {t} GROUP BY 1 ORDER BY 2 DESC")
            tables[t] = {r["source"] or "(null)": int(r["n"]) for r in rows}
        except Exception as e:
            tables[t] = {"error": str(e)}
    latest = []
    try:
        latest = store.execute_readonly(
            "SELECT time, sensor_id, neighborhood_id, temperature, humidity, rainfall_mm, source "
            "FROM weather_metrics WHERE source = %s ORDER BY time DESC LIMIT 10", (SOURCE_LABEL,))
        latest = [{**r, "time": str(r["time"])} for r in latest]
    except Exception as e:
        latest = [{"error": str(e)}]
    return {"mode": store.mode, "tables": tables, "latest_real_weather": latest}
