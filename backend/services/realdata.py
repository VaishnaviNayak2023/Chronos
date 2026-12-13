"""Real-city data providers (live, on-demand snapshots).

The simulation engine remains the default demo dataset. This module proves
the same store/UI shape can serve REAL cities:

* Weather + air quality: Open-Meteo (free, no API key) — live current values
  per neighborhood coordinate. AQI uses the same US EPA PM2.5 breakpoints as
  the simulation engine (`simulation.engine.aqi_from_pm25`).
* Traffic speed: TomTom Traffic Flow API, used only when TOMTOM_API_KEY is
  configured; otherwise traffic is reported as unavailable (never faked).
* Transit: requires a per-city GTFS feed — not wired yet; reported as such.

Snapshots are fetched live on request and labelled with their real source
and fetch time. They are NOT persisted into the simulation hypertables
(those stay simulation-labelled); persisting real feeds would be an
ingestion job writing with a source tag.
"""
from __future__ import annotations
import logging, os
from datetime import datetime, timezone

import httpx

from simulation.engine import aqi_from_pm25

log = logging.getLogger("chronos.realdata")

def _n(nid, name, lat, lng):
    return {"id": nid, "name": name, "lat": lat, "lng": lng}

CITIES: dict[str, dict] = {
    "bengaluru": {"name": "Bengaluru", "country": "India", "tz_hint": "Asia/Kolkata",
                  "center": {"lat": 12.9716, "lng": 77.5946},
                  "neighborhoods": [
                      _n("mg_road", "MG Road", 12.9759, 77.6073),
                      _n("koramangala", "Koramangala", 12.9352, 77.6245),
                      _n("indiranagar", "Indiranagar", 12.9784, 77.6408),
                      _n("whitefield", "Whitefield", 12.9698, 77.7499),
                      _n("jp_nagar", "JP Nagar", 12.9077, 77.5857),
                      _n("peenya", "Peenya", 13.0285, 77.5185),
                  ]},
    "mumbai": {"name": "Mumbai", "country": "India", "tz_hint": "Asia/Kolkata",
               "center": {"lat": 19.0760, "lng": 72.8777},
               "neighborhoods": [
                   _n("andheri", "Andheri", 19.1136, 72.8697),
                   _n("bandra", "Bandra", 19.0596, 72.8295),
                   _n("dadar", "Dadar", 19.0176, 72.8478),
                   _n("borivali", "Borivali", 19.2307, 72.8569),
                   _n("colaba", "Colaba", 18.9067, 72.8147),
                   _n("powai", "Powai", 19.1176, 72.9060),
               ]},
    "delhi": {"name": "Delhi", "country": "India", "tz_hint": "Asia/Kolkata",
              "center": {"lat": 28.7041, "lng": 77.1025},
              "neighborhoods": [
                  _n("connaught_place", "Connaught Place", 28.6315, 77.2167),
                  _n("karol_bagh", "Karol Bagh", 28.6519, 77.1907),
                  _n("saket", "Saket", 28.5245, 77.2183),
                  _n("rohini", "Rohini", 28.7495, 77.0565),
                  _n("laxmi_nagar", "Laxmi Nagar", 28.6304, 77.2778),
                  _n("dwarka", "Dwarka", 28.5921, 77.0460),
              ]},
    "london": {"name": "London", "country": "United Kingdom", "tz_hint": "Europe/London",
               "center": {"lat": 51.5074, "lng": -0.1278},
               "neighborhoods": [
                   _n("westminster", "Westminster", 51.4995, -0.1248),
                   _n("camden", "Camden", 51.5390, -0.1426),
                   _n("islington", "Islington", 51.5455, -0.1038),
                   _n("hackney", "Hackney", 51.5450, -0.0553),
                   _n("southwark", "Southwark", 51.5035, -0.0805),
                   _n("ealing", "Ealing", 51.5128, -0.3089),
               ]},
    "new_york": {"name": "New York", "country": "USA", "tz_hint": "America/New_York",
                 "center": {"lat": 40.7128, "lng": -74.0060},
                 "neighborhoods": [
                     _n("midtown", "Midtown Manhattan", 40.7580, -73.9855),
                     _n("brooklyn_heights", "Brooklyn Heights", 40.6958, -73.9939),
                     _n("astoria", "Astoria", 40.7720, -73.9301),
                     _n("mott_haven", "Mott Haven", 40.8116, -73.9223),
                     _n("harlem", "Harlem", 40.8116, -73.9465),
                     _n("st_george", "St. George (Staten Island)", 40.5795, -74.1502),
                 ]},
}

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

def list_cities() -> list[dict]:
    return [{"id": cid, "name": c["name"], "country": c["country"],
             "center": c["center"], "neighborhood_count": len(c["neighborhoods"]),
             "neighborhoods": c["neighborhoods"]}
            for cid, c in sorted(CITIES.items())]

def _traffic(client: httpx.Client, lat: float, lng: float, key: str | None):
    if not key:
        return None
    try:
        r = client.get("https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json",
                       params={"point": f"{lat},{lng}", "key": key}, timeout=10)
        r.raise_for_status()
        seg = r.json().get("flowSegmentData", {}).get("properties", {})
        return {"current_speed_kmh": seg.get("currentSpeed"), "free_flow_speed_kmh": seg.get("freeFlowSpeed"),
                "road_name": seg.get("roadName"), "source": "tomtom-traffic"}
    except Exception as e:
        log.warning("TomTom traffic fetch failed at %s,%s: %s", lat, lng, e)
        return None

def fetch_snapshot(city_id: str) -> dict:
    city = CITIES.get(city_id)
    if not city:
        raise ValueError(f"unknown city '{city_id}'; valid: {sorted(CITIES)}")
    tomtom_key = os.environ.get("TOMTOM_API_KEY") or None
    fetched_at = datetime.now(timezone.utc).isoformat()
    rows = []
    with httpx.Client(timeout=15) as client:
        for n in city["neighborhoods"]:
            row: dict = {"id": n["id"], "name": n["name"], "lat": n["lat"], "lng": n["lng"],
                         "weather": None, "air": None, "traffic": None, "error": None}
            try:
                w = client.get(WEATHER_URL, params={
                    "latitude": n["lat"], "longitude": n["lng"], "timezone": "auto",
                    "current": "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,wind_direction_10m,pressure_msl",
                }).json()
                cur = w.get("current", {})
                row["weather"] = {
                    "temperature_c": cur.get("temperature_2m"),
                    "humidity_%": cur.get("relative_humidity_2m"),
                    "precipitation_mm": cur.get("precipitation"),
                    "weather_code": cur.get("weather_code"),
                    "wind_speed_kmh": cur.get("wind_speed_10m"),
                    "wind_direction_deg": cur.get("wind_direction_10m"),
                    "pressure_hpa": cur.get("pressure_msl"),
                    "observed_at": cur.get("time"),
                    "source": "open-meteo-weather-live",
                }
            except Exception as e:
                row["error"] = f"weather fetch failed: {e}"
            try:
                a = client.get(AIR_URL, params={
                    "latitude": n["lat"], "longitude": n["lng"], "timezone": "auto",
                    "current": "pm2_5,pm10,nitrogen_dioxide,ozone,carbon_monoxide",
                }).json()
                cur = a.get("current", {})
                pm25 = cur.get("pm2_5")
                row["air"] = {
                    "pm25_ugm3": pm25, "pm10_ugm3": cur.get("pm10"),
                    "no2_ugm3": cur.get("nitrogen_dioxide"),
                    "o3_ugm3": cur.get("ozone"), "co_ugm3": cur.get("carbon_monoxide"),
                    "aqi": round(aqi_from_pm25(pm25), 1) if pm25 is not None else None,
                    "aqi_basis": "US EPA PM2.5 breakpoints",
                    "observed_at": cur.get("time"),
                    "source": "open-meteo-air-quality-live",
                }
            except Exception as e:
                row["error"] = (row["error"] + "; " if row["error"] else "") + f"air fetch failed: {e}"
            row["traffic"] = _traffic(client, n["lat"], n["lng"], tomtom_key)
            rows.append(row)
    return {
        "city": city_id, "city_name": city["name"], "country": city["country"],
        "fetched_at": fetched_at, "mode": "real-live-snapshot",
        "sources": {"weather_air": "open-meteo (live, no key)",
                    "traffic": "tomtom-traffic" if tomtom_key else "not configured (set TOMTOM_API_KEY) — reported unavailable, never simulated as real",
                    "transit": "not wired (needs per-city GTFS feed)"},
        "neighborhoods": rows,
    }
