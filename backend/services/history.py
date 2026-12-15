"""Real-city history backfill from the Open-Meteo archive APIs.

The live snapshot path covers *now*; this module gives real places a
replayable past. ERA5 weather + CAMS air-quality reanalysis (both free, no
key) are fetched hourly for a place's centre point and persisted into the
same hypertables as live ingests, with source='open-meteo-archive' so real
history can never be confused with the simulation (KPI/series queries for
the twin filter source='simulation').

Coverage honesty: archive data lags real time by ~5 days, and missing
hours are skipped (never interpolated). Row counts + the covered window
are returned so the UI can state exactly what was backfilled.
"""
from __future__ import annotations
import logging, re
from datetime import datetime, timedelta, timezone

import httpx

from simulation.engine import aqi_from_pm25
from .realdata import CITIES, _resolve

log = logging.getLogger("chronos.history")
SOURCE_LABEL = "open-meteo-archive"
WX_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_ARCHIVE_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WX_VARS = ("temperature_2m,relative_humidity_2m,precipitation,"
           "wind_speed_10m,wind_direction_10m,surface_pressure")
AIR_VARS = "pm2_5,pm10,nitrogen_dioxide,carbon_monoxide,ozone"
MAX_DAYS = 92


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (s or "custom").lower()).strip("_") or "custom"


def resolve_history_target(city_id=None, lat=None, lng=None, name=None):
    """(slug, display_name, lat, lng) for a history target.

    Curated cities use the average of their neighbourhood points; registry
    towns/places use their centre cell; explicit coordinates are used as-is.
    Raises ValueError with the same guidance as snapshot resolution.
    """
    if lat is not None and lng is not None:
        label = name or f"{float(lat):.4f},{float(lng):.4f}"
        return _slug(label), label, float(lat), float(lng)
    if city_id and city_id in CITIES:
        c = CITIES[city_id]
        pts = c["neighborhoods"]
        clat = sum(p["lat"] for p in pts) / len(pts)
        clng = sum(p["lng"] for p in pts) / len(pts)
        return _slug(city_id), c["name"], round(clat, 6), round(clng, 6)
    cid, cname, _country, _state, points, _src = _resolve(city_id, None, None, name)
    p0 = points[0]
    return _slug(cid or cname), cname, p0["lat"], p0["lng"]


def _hourly(payload: dict) -> dict[str, dict]:
    """index an Open-Meteo hourly payload by its time string."""
    h = (payload or {}).get("hourly") or {}
    times = h.get("time") or []
    out = {}
    for i, t in enumerate(times):
        out[t] = {k: (v[i] if isinstance(v, list) and i < len(v) else None)
                  for k, v in h.items() if k != "time"}
    return out


def build_history_rows(wx_payload: dict, air_payload: dict):
    """Pure transform: archive payloads -> (weather_rows, air_rows).

    Rows carry an aware UTC datetime plus metric fields (None where the
    archive had no value). Hours with no temperature (weather) or no PM2.5
    (air) are skipped — the archive lag window is reported via row counts,
    never filled with invented values.
    """
    wx_rows, air_rows = [], []
    for t, m in _hourly(wx_payload).items():
        temp = m.get("temperature_2m")
        if temp is None:
            continue
        wx_rows.append({
            "time": datetime.fromisoformat(t).replace(tzinfo=timezone.utc),
            "temperature": temp, "humidity": m.get("relative_humidity_2m"),
            "rainfall_mm": m.get("precipitation"), "wind_speed": m.get("wind_speed_10m"),
            "wind_direction": m.get("wind_direction_10m"), "pressure": m.get("surface_pressure"),
        })
    for t, m in _hourly(air_payload).items():
        pm25 = m.get("pm2_5")
        if pm25 is None:
            continue
        air_rows.append({
            "time": datetime.fromisoformat(t).replace(tzinfo=timezone.utc),
            "pm25": pm25, "pm10": m.get("pm10"), "no2": m.get("nitrogen_dioxide"),
            "co": m.get("carbon_monoxide"), "o3": m.get("ozone"),
            "aqi": aqi_from_pm25(pm25),
        })
    wx_rows.sort(key=lambda r: r["time"])
    air_rows.sort(key=lambda r: r["time"])
    return wx_rows, air_rows


def fetch_archive(lat: float, lng: float, days: int):
    """Fetch (weather, air) archive payloads. End date lags 5 days (CAMS/ERA5
    availability); leading missing hours are dropped by build_history_rows."""
    days = max(1, min(int(days or 30), MAX_DAYS))
    end = (datetime.now(timezone.utc) - timedelta(days=5)).date()
    start = end - timedelta(days=days - 1)
    base = {"latitude": lat, "longitude": lng, "start_date": start.isoformat(),
            "end_date": end.isoformat(), "timezone": "UTC"}
    with httpx.Client(timeout=60, headers={"User-Agent": "chronos-history/1.0"}) as client:
        wr = client.get(WX_ARCHIVE_URL, params={**base, "hourly": WX_VARS})
        wr.raise_for_status()
        ar = client.get(AIR_ARCHIVE_URL, params={**base, "hourly": AIR_VARS})
        ar.raise_for_status()
    return wr.json(), ar.json(), start, end


def backfill_history(store, city_id=None, lat=None, lng=None, name=None, days: int = 30) -> dict:
    """Fetch + persist archive history for one place. Tiger/Postgres only."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        raise ValueError("real history backfill requires the Tiger/Postgres store "
                         "(set DATABASE_URL); local fallback does not persist real feeds")
    slug, display, clat, clng = resolve_history_target(city_id, lat, lng, name)
    wx_payload, air_payload, start, end = fetch_archive(clat, clng, days)
    wx_rows, air_rows = build_history_rows(wx_payload, air_payload)
    nid = f"real_{slug}_hist"[:60]
    wx_sensor, air_sensor = f"hist_wx_{slug}"[:60], f"hist_air_{slug}"[:60]
    ins_wx = ins_air = 0
    with store._db_lock:
        cur = store.conn.cursor()
        try:
            cur.execute(
                "INSERT INTO neighborhoods(id,name,population,area_sq_km,center_latitude,center_longitude) "
                "VALUES (%s,%s,0,0,%s,%s) ON CONFLICT (id) DO NOTHING",
                (nid, f"{display} — archive history centre"[:120], clat, clng))
            for sid, stype, sname in ((wx_sensor, "weather", f"Open-Meteo archive weather {display}"),
                                      (air_sensor, "air_quality", f"Open-Meteo archive air {display}")):
                cur.execute(
                    "INSERT INTO city_sensors(id,sensor_name,sensor_type,latitude,longitude,neighborhood_id) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                    (sid, sname[:120], stype, clat, clng, nid))
            if wx_rows:
                cur.executemany(
                    "INSERT INTO weather_metrics(time,sensor_id,neighborhood_id,latitude,longitude,"
                    "temperature,humidity,rainfall_mm,wind_speed,wind_direction,pressure,source) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    [(r["time"], wx_sensor, nid, clat, clng, r["temperature"], r["humidity"],
                      r["rainfall_mm"], r["wind_speed"], r["wind_direction"], r["pressure"], SOURCE_LABEL)
                     for r in wx_rows])
                ins_wx = max(0, cur.rowcount or 0)
            if air_rows:
                cur.executemany(
                    "INSERT INTO air_quality_metrics(time,sensor_id,neighborhood_id,latitude,longitude,"
                    "pm25,pm10,no2,co,o3,aqi,temperature,humidity,source) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    [(r["time"], air_sensor, nid, clat, clng, r["pm25"], r["pm10"], r["no2"],
                      r["co"], r["o3"], r["aqi"], None, None, SOURCE_LABEL) for r in air_rows])
                ins_air = max(0, cur.rowcount or 0)
            store.conn.commit()
        except Exception:
            store.conn.rollback()
            raise
        finally:
            cur.close()
    return {"city": city_id, "city_name": display, "source": SOURCE_LABEL,
            "center": {"lat": clat, "lng": clng},
            "requested_window": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
            "covered_hours": {"weather": len(wx_rows), "air": len(air_rows)},
            "inserted_weather": ins_wx, "inserted_air": ins_air,
            "neighborhood_id": nid,
            "note": "ERA5/CAMS archive reanalysis (modelled grid, ~9-11 km cells), "
                    "not street sensors; missing hours skipped, never interpolated.",
            "backfilled_at": datetime.now(timezone.utc).isoformat()}


def read_history(store, city_id=None, lat=None, lng=None, name=None, days: int = 30) -> dict:
    """Merged hourly series + stats for a backfilled place (Tiger only)."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        return {"available": False, "source": SOURCE_LABEL, "points": [],
                "reason": "history requires Tiger/Postgres (set DATABASE_URL)"}
    slug, display, clat, clng = resolve_history_target(city_id, lat, lng, name)
    wx_sensor, air_sensor = f"hist_wx_{slug}"[:60], f"hist_air_{slug}"[:60]
    wx = store.execute_readonly(
        "SELECT time, temperature, humidity, rainfall_mm, wind_speed FROM weather_metrics "
        "WHERE sensor_id = $1 ORDER BY time DESC LIMIT $2", (wx_sensor, int(days) * 24))
    air = store.execute_readonly(
        "SELECT time, pm25, pm10, no2, aqi FROM air_quality_metrics "
        "WHERE sensor_id = $1 ORDER BY time DESC LIMIT $2", (air_sensor, int(days) * 24))
    by_time = {}
    for r in wx:
        by_time[str(r["time"])] = {"time": str(r["time"]), "temperature_c": r["temperature"],
                                   "humidity_%": r["humidity"], "rainfall_mm": r["rainfall_mm"],
                                   "wind_speed_kmh": r["wind_speed"], "pm25_ugm3": None, "aqi": None}
    for r in air:
        p = by_time.setdefault(str(r["time"]), {"time": str(r["time"]), "temperature_c": None,
                                                 "humidity_%": None, "rainfall_mm": None,
                                                 "wind_speed_kmh": None, "pm25_ugm3": None, "aqi": None})
        p["pm25_ugm3"], p["pm10_ugm3"], p["no2_ugm3"], p["aqi"] = r["pm25"], r["pm10"], r["no2"], r["aqi"]
    points = [by_time[k] for k in sorted(by_time)]
    temps = [p["temperature_c"] for p in points if p["temperature_c"] is not None]
    pm25s = [p["pm25_ugm3"] for p in points if p["pm25_ugm3"] is not None]
    def _avg(xs):
        return round(sum(xs) / len(xs), 1) if xs else None
    worst = max((p for p in points if p["aqi"] is not None), key=lambda p: p["aqi"], default=None)
    return {"available": bool(points), "source": SOURCE_LABEL, "city_name": display,
            "center": {"lat": clat, "lng": clng}, "points": points,
            "stats": {"hours": len(points),
                      "temp_avg_c": _avg(temps), "temp_min_c": (min(temps) if temps else None),
                      "temp_max_c": (max(temps) if temps else None),
                      "pm25_avg_ugm3": _avg(pm25s),
                      "worst_aqi": ({"aqi": worst["aqi"], "time": worst["time"]} if worst else None)},
            "note": "Open-Meteo archive (ERA5 + CAMS reanalysis, modelled ~9-11 km grid). "
                    "Run POST /api/real/history/backfill first if empty."}
