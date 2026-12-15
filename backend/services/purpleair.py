"""PurpleAir community air-quality sensors (optional, env-gated).

PurpleAir's API requires a free API key (PURPLEAIR_API_KEY). Without one we
say so plainly instead of inventing sensors. With one, we query sensors near
a coordinate; PurpleAir has sparse coverage in India, so "none nearby" is a
normal, honest answer — the CPCB/OpenAQ ground fusion in realdata.py remains
the primary path.
"""
from __future__ import annotations
import math, os
import httpx

SOURCE_LABEL = "purpleair"
_API = "https://api.purpleair.com/v1/sensors"


def parse_sensors(payload: dict, lat: float, lng: float, radius_km: float) -> dict:
    """Pure parser: PurpleAir v1 sensor list -> sorted nearby readings."""
    rows = payload.get("data") or []
    sensors = []
    for r in rows:
        try:
            slat, slng = float(r["latitude"]), float(r["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        # haversine km
        p1, p2 = math.radians(lat), math.radians(slat)
        dp = math.radians(slat - lat)
        dl = math.radians(slng - lng)
        h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        dist = 12742.0 * math.asin(min(1.0, math.sqrt(h)))
        if dist > radius_km:
            continue
        sensors.append({
            "sensor_index": r.get("sensor_index"),
            "name": r.get("name"),
            "distance_km": round(dist, 2),
            "pm25_ugm3": r.get("pm2.5_atm") if r.get("pm2.5_atm") is not None else r.get("pm2.5"),
            "temperature_c": r.get("temperature"),
            "humidity_pct": r.get("humidity"),
            "last_seen": r.get("last_seen"),
        })
    sensors.sort(key=lambda s: s["distance_km"])
    vals = [s["pm25_ugm3"] for s in sensors if isinstance(s["pm25_ugm3"], (int, float))]
    return {
        "source": SOURCE_LABEL, "available": True,
        "sensors_found": len(sensors),
        "nearest_pm25_ugm3": (min(vals) if vals else None),
        "mean_pm25_ugm3": (round(sum(vals) / len(vals), 1) if vals else None),
        "sensors": sensors[:50],
        "note": ("Community PurpleAir sensors (low-cost optical counters; "
                 "not regulatory-grade). Coverage in India is sparse."),
    }


def purpleair_nearby(lat: float, lng: float, radius_km: float = 25) -> dict:
    key = os.environ.get("PURPLEAIR_API_KEY", "").strip()
    if not key:
        return {
            "source": SOURCE_LABEL, "available": False,
            "sensors_found": 0, "sensors": [],
            "reason": ("PURPLEAIR_API_KEY is not configured on this deployment. "
                       "PurpleAir requires a free API key from purpleair.com; "
                       "until one is set, ground air quality comes from CPCB/"
                       "OpenAQ fusion instead."),
        }
    fields = "latitude,longitude,pm2.5,pm2.5_atm,temperature,humidity,last_seen,name"
    with httpx.Client(timeout=30, headers={"X-API-Key": key}) as client:
        resp = client.get(
            _API,
            params={"fields": fields, "location_type": 0,
                    "nwlat": lat + radius_km / 111.0, "selat": lat - radius_km / 111.0,
                    "nwlng": lng - radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.2)),
                    "selng": lng + radius_km / (111.0 * max(math.cos(math.radians(lat)), 0.2))},
        )
        resp.raise_for_status()
        payload = resp.json()
    out = parse_sensors(payload, lat, lng, radius_km)
    out["radius_km"] = radius_km
    return out
