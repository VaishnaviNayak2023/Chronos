"""Real-city data providers (live, on-demand snapshots).

The simulation engine remains the default demo dataset. This module serves
REAL places through the same snapshot shape:

* Curated cities (below): neighborhood-level points for Bengaluru, Mumbai,
  Delhi, London, New York.
* India registry (`backend/data/india_cities.json`, built by
  `scripts/import_india_cities.py` from GeoNames): 5,000+ towns searchable
  via `search_cities`; snapshots sample the town centre point (labelled
  `registry-center` — small-town real data is grid-model resolution, and
  the payload says so).
* Custom coordinates: any lat/lng snapshot without a registry entry.
* Weather + air quality: Open-Meteo (free, no API key), fetched in ONE
  batched request per kind for all points, cached per point for
  REAL_SNAPSHOT_TTL_S seconds (default 1800) to respect free-tier limits.
  AQI uses the same US EPA PM2.5 breakpoints as the simulation engine.
* Traffic speed: TomTom Traffic Flow API, only when TOMTOM_API_KEY is set;
  otherwise reported unavailable (never faked).
* Transit: needs a per-city GTFS feed — not wired yet; reported as such.

Snapshots are labelled with real source + fetch time and a per-point
`cached` flag. They are NOT persisted into the simulation hypertables
(those stay simulation-labelled).
"""
from __future__ import annotations
import json, logging, os, threading, time
from datetime import datetime, timezone

import httpx

from simulation.engine import aqi_from_pm25

log = logging.getLogger("chronos.realdata")

def _n(nid, name, lat, lng):
    return {"id": nid, "name": name, "lat": lat, "lng": lng}

CITIES: dict[str, dict] = {
    "bengaluru": {"name": "Bengaluru", "country": "India", "state": "Karnataka", "tz_hint": "Asia/Kolkata",
                  "center": {"lat": 12.9716, "lng": 77.5946},
                  "neighborhoods": [
                      _n("mg_road", "MG Road", 12.9759, 77.6073),
                      _n("koramangala", "Koramangala", 12.9352, 77.6245),
                      _n("indiranagar", "Indiranagar", 12.9784, 77.6408),
                      _n("whitefield", "Whitefield", 12.9698, 77.7499),
                      _n("jp_nagar", "JP Nagar", 12.9077, 77.5857),
                      _n("peenya", "Peenya", 13.0285, 77.5185),
                  ]},
    "mumbai": {"name": "Mumbai", "country": "India", "state": "Maharashtra", "tz_hint": "Asia/Kolkata",
               "center": {"lat": 19.0760, "lng": 72.8777},
               "neighborhoods": [
                   _n("andheri", "Andheri", 19.1136, 72.8697),
                   _n("bandra", "Bandra", 19.0596, 72.8295),
                   _n("dadar", "Dadar", 19.0176, 72.8478),
                   _n("borivali", "Borivali", 19.2307, 72.8569),
                   _n("colaba", "Colaba", 18.9067, 72.8147),
                   _n("powai", "Powai", 19.1176, 72.9060),
               ]},
    "delhi": {"name": "Delhi", "country": "India", "state": "Delhi", "tz_hint": "Asia/Kolkata",
              "center": {"lat": 28.7041, "lng": 77.1025},
              "neighborhoods": [
                  _n("connaught_place", "Connaught Place", 28.6315, 77.2167),
                  _n("karol_bagh", "Karol Bagh", 28.6519, 77.1907),
                  _n("saket", "Saket", 28.5245, 77.2183),
                  _n("rohini", "Rohini", 28.7495, 77.0565),
                  _n("laxmi_nagar", "Laxmi Nagar", 28.6304, 77.2778),
                  _n("dwarka", "Dwarka", 28.5921, 77.0460),
              ]},
    "london": {"name": "London", "country": "United Kingdom", "state": None, "tz_hint": "Europe/London",
               "center": {"lat": 51.5074, "lng": -0.1278},
               "neighborhoods": [
                   _n("westminster", "Westminster", 51.4995, -0.1248),
                   _n("camden", "Camden", 51.5390, -0.1426),
                   _n("islington", "Islington", 51.5455, -0.1038),
                   _n("hackney", "Hackney", 51.5450, -0.0553),
                   _n("southwark", "Southwark", 51.5035, -0.0805),
                   _n("ealing", "Ealing", 51.5128, -0.3089),
               ]},
    "new_york": {"name": "New York", "country": "USA", "state": None, "tz_hint": "America/New_York",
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
WEATHER_VARS = "temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,wind_direction_10m,pressure_msl"
AIR_VARS = "pm2_5,pm10,nitrogen_dioxide,ozone,carbon_monoxide"

# ---------------------------------------------------------------- India registry
_REGISTRY: list[dict] | None = None
_REGISTRY_META: dict = {}
_REG_LOCK = threading.Lock()

def _registry_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "data", "india_cities.json"))

def load_registry() -> list[dict]:
    global _REGISTRY, _REGISTRY_META
    if _REGISTRY is not None:
        return _REGISTRY
    with _REG_LOCK:
        if _REGISTRY is not None:
            return _REGISTRY
        path = _registry_path()
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    payload = json.load(f)
                _REGISTRY = payload.get("cities", [])
                _REGISTRY_META = {k: payload.get(k) for k in ("source", "generated_at", "count", "min_population")}
                log.info("India city registry loaded: %s cities", len(_REGISTRY))
            except Exception as e:
                log.warning("India city registry failed to load (%s): %s", path, e)
                _REGISTRY, _REGISTRY_META = [], {}
        else:
            log.warning("India city registry not found at %s — run scripts/import_india_cities.py", path)
            _REGISTRY = []
        return _REGISTRY

def registry_info() -> dict:
    load_registry()
    return dict(_REGISTRY_META)

def _by_id() -> dict[str, dict]:
    return {c["id"]: c for c in load_registry()}

def _curated_entry(cid: str, c: dict) -> dict:
    return {"id": cid, "name": c["name"], "country": c["country"], "state": c.get("state"),
            "lat": c["center"]["lat"], "lng": c["center"]["lng"], "population": None,
            "source": "curated", "has_neighborhoods": True}

def _registry_entry(c: dict) -> dict:
    return {"id": c["id"], "name": c["name"], "country": "India", "state": c.get("state"),
            "lat": c["lat"], "lng": c["lng"], "population": c.get("population", 0),
            "source": "geonames-registry", "has_neighborhoods": False}

def _score(query: str, entry: dict, names: list[str]) -> int | None:
    """0 exact, 1 prefix, 2 substring (name/state/alias). None = no match."""
    q = query.lower()
    for n in names:
        nl = (n or "").lower()
        if nl == q:
            return 0
        if nl.startswith(q):
            return 1
    if q in entry["name"].lower() or q in (entry.get("state") or "").lower():
        return 2
    if any(q in (a or "").lower() for a in names):
        return 3
    return None

def search_cities(q: str = "", limit: int = 20, offset: int = 0) -> dict:
    limit = max(1, min(int(limit or 20), 100))
    offset = max(0, int(offset or 0))
    q = (q or "").strip()
    scored: list[tuple[int, int, dict]] = []  # (score, -population, entry)
    for cid, c in CITIES.items():
        e = _curated_entry(cid, c)
        s = _score(q, e, [c["name"]]) if q else 1
        if s is not None:
            scored.append((s, 0, e))
    for c in load_registry():
        e = _registry_entry(c)
        if not q:
            s = 1
        else:
            s = _score(q, e, [c["name"], c.get("asciiname", "")] + list(c.get("aliases") or []))
        if s is not None:
            scored.append((s, -(c.get("population") or 0), e))
    scored.sort(key=lambda t: (t[0], t[1], t[2]["name"].lower()))
    total = len(scored)
    return {"query": q, "total": total, "limit": limit, "offset": offset,
            "registry": registry_info(),
            "results": [e for _, _, e in scored[offset:offset + limit]]}

def list_cities() -> list[dict]:
    """Backward-compatible curated list (GET /api/cities without query)."""
    return [{"id": cid, "name": c["name"], "country": c["country"],
             "center": c["center"], "neighborhood_count": len(c["neighborhoods"]),
             "neighborhoods": c["neighborhoods"]}
            for cid, c in sorted(CITIES.items())]

# ---------------------------------------------------------------- snapshot cache
_TTL_S = int(os.environ.get("REAL_SNAPSHOT_TTL_S", "1800") or 1800)
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()

def _cache_get(kind: str, lat: float, lng: float):
    key = (kind, round(lat, 3), round(lng, 3))
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    return None

def _cache_put(kind: str, lat: float, lng: float, value: dict):
    key = (kind, round(lat, 3), round(lng, 3))
    with _CACHE_LOCK:
        _CACHE[key] = (time.time() + _TTL_S, value)

def _batch_fetch(client: httpx.Client, url: str, var_key: str, vars_: str,
                 points: list[dict]) -> list[dict | None]:
    """One Open-Meteo request for all points (comma-separated coords)."""
    if not points:
        return []
    params = {"latitude": ",".join(str(p["lat"]) for p in points),
              "longitude": ",".join(str(p["lng"]) for p in points),
              "timezone": "auto", var_key: vars_}
    r = client.get(url, params=params, timeout=20)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        data = [data]
    return list(data) + [None] * (len(points) - len(data))

def _parse_weather(data: dict) -> dict:
    cur = data.get("current", {}) or {}
    return {"temperature_c": cur.get("temperature_2m"),
            "humidity_%": cur.get("relative_humidity_2m"),
            "precipitation_mm": cur.get("precipitation"),
            "weather_code": cur.get("weather_code"),
            "wind_speed_kmh": cur.get("wind_speed_10m"),
            "wind_direction_deg": cur.get("wind_direction_10m"),
            "pressure_hpa": cur.get("pressure_msl"),
            "observed_at": cur.get("time"),
            "timezone": data.get("timezone"),
            "utc_offset_seconds": data.get("utc_offset_seconds"),
            "source": "open-meteo-weather-live"}

def _parse_air(data: dict) -> dict:
    cur = data.get("current", {}) or {}
    pm25 = cur.get("pm2_5")
    return {"pm25_ugm3": pm25, "pm10_ugm3": cur.get("pm10"),
            "no2_ugm3": cur.get("nitrogen_dioxide"),
            "o3_ugm3": cur.get("ozone"), "co_ugm3": cur.get("carbon_monoxide"),
            "aqi": round(aqi_from_pm25(pm25), 1) if pm25 is not None else None,
            "aqi_basis": "US EPA PM2.5 breakpoints",
            "observed_at": cur.get("time"),
            "timezone": data.get("timezone"),
            "utc_offset_seconds": data.get("utc_offset_seconds"),
            "source": "open-meteo-air-quality-live"}

def _traffic(client: httpx.Client, lat: float, lng: float, key: str | None):
    if not key:
        return None
    try:
        r = client.get("https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json",
                       params={"point": f"{lat},{lng}", "key": key}, timeout=10)
        r.raise_for_status()
        seg = r.json().get("flowSegmentData", {}) or {}
        props = seg.get("properties") or seg  # v4: fields are top-level; older style nested
        return {"current_speed_kmh": props.get("currentSpeed"),
                "free_flow_speed_kmh": props.get("freeFlowSpeed"),
                "current_travel_time_s": props.get("currentTravelTime"),
                "free_flow_travel_time_s": props.get("freeFlowTravelTime"),
                "road_closure": props.get("roadClosure"),
                "confidence": props.get("confidence"),
                "frc": props.get("frc"),
                "source": "tomtom-traffic"}
    except Exception as e:
        log.warning("TomTom traffic fetch failed at %s,%s: %s", lat, lng, e)
        return None

def _simplify_points(pts: list, max_pts: int = 14) -> list:
    if len(pts) <= max_pts:
        return pts
    step = (len(pts) - 1) / (max_pts - 1)
    return [pts[round(i * step)] for i in range(max_pts)]

def fetch_osm_roads(lat: float, lng: float, radius_m: int = 3000, limit: int = 150) -> dict:
    """Real road geometry around a point from OpenStreetMap (Overpass API)."""
    radius_m = max(200, min(int(radius_m or 3000), 20000))
    limit = max(1, min(int(limit or 150), 500))
    query = (f'[out:json][timeout:60];way["highway"](around:{radius_m},{lat},{lng});out geom 400;')
    last_err = None
    for attempt in range(2):  # public Overpass is slow/flaky; one retry before giving up
        try:
            with httpx.Client(timeout=90, headers={"User-Agent": "chronos-realdata/1.0"}) as client:
                r = client.post("https://overpass-api.de/api/interpreter",
                                data={"data": query})
                r.raise_for_status()
                payload = r.json()
            break
        except Exception as e:
            last_err = e
            payload = None
    if payload is None:
        raise RuntimeError(f"OpenStreetMap Overpass request failed after retry: {last_err}")
    roads = []
    for el in payload.get("elements", []):
        geom = el.get("geometry") or []
        if len(geom) < 2:
            continue
        pts = _simplify_points([[round(g["lat"], 6), round(g["lon"], 6)] for g in geom])
        tags = el.get("tags", {}) or {}
        roads.append({"name": tags.get("name"), "highway_type": tags.get("highway"),
                      "points": pts})
    roads.sort(key=lambda r: (r["name"] is None, -len(r["points"])))
    return {"source": "openstreetmap-overpass", "center": {"lat": lat, "lng": lng},
            "radius_m": radius_m, "count": len(roads), "roads": roads[:limit]}

def _stations_center(city_name: str, lat, lng):
    if lat is not None and lng is not None:
        return float(lat), float(lng)
    if city_name in CITIES:
        c = CITIES[city_name]["center"]
        return c["lat"], c["lng"]
    for c in CITIES.values():
        if c["name"].lower() == (city_name or "").lower():
            return c["center"]["lat"], c["center"]["lng"]
    reg = _by_id().get(city_name)
    if reg:
        return reg["lat"], reg["lng"]
    matches = [r for r in load_registry()
               if r["name"].lower() == (city_name or "").lower()
               or (r.get("asciiname") or "").lower() == (city_name or "").lower()]
    if matches:
        best = max(matches, key=lambda r: r.get("population") or 0)
        return best["lat"], best["lng"]
    return None, None

def fetch_stations(city_name: str, lat=None, lng=None, radius_m: int = 25000) -> dict:
    """Ground air-quality stations near a city via OpenAQ v3 (CPCB/MPPCB
    stations in India feed OpenAQ). Requires OPENAQ_API_KEY (free at
    openeaq.org). v3 has no cities endpoint: locations are searched by
    coordinates+radius, latest values via /v3/locations/{id}/latest with
    sensorsId mapped back to parameter names via the location's sensors.

    Honest degradation: unconfigured/unreachable/no-stations all return
    available=False with the reason — model data is never presented as
    station data.
    """
    key = os.environ.get("OPENAQ_API_KEY", "").strip()
    if not key:
        return {"available": False, "source": "openaq-v3",
                "reason": "not configured (set OPENAQ_API_KEY — free at https://openaq.org)",
                "stations": []}
    clat, clng = _stations_center(city_name, lat, lng)
    radius_m = max(1000, min(int(radius_m or 25000), 25000))  # OpenAQ v3 caps radius at 25000
    if clat is None:
        return {"available": False, "source": "openaq-v3",
                "reason": f"city '{city_name}' has no coordinates locally (not curated/registry); pass lat/lng",
                "stations": []}
    headers = {"X-API-Key": key, "User-Agent": "chronos-realdata/1.0"}
    try:
        with httpx.Client(timeout=30, headers=headers) as client:
            r = client.get("https://api.openaq.org/v3/locations",
                           params={"coordinates": f"{clat},{clng}", "radius": int(radius_m), "limit": 50})
            if r.status_code != 200:
                return {"available": False, "source": "openaq-v3",
                        "reason": f"OpenAQ v3 locations returned HTTP {r.status_code}: {r.text[:200]}",
                        "stations": []}
            locations = r.json().get("results", []) or []
            def _last_utc(loc):
                v = loc.get("datetimeLast")
                return (v.get("utc") or "") if isinstance(v, dict) else (v or "")
            locations.sort(key=_last_utc, reverse=True)
            stations = []
            for loc in locations[:10]:
                lid = loc.get("id")
                sensor_param = {}
                for s in (loc.get("sensors") or []):
                    p = s.get("parameter") or {}
                    if s.get("id") is not None and p.get("name"):
                        sensor_param[s["id"]] = p
                latest: dict[str, dict] = {}
                note = None
                try:
                    lr = client.get(f"https://api.openaq.org/v3/locations/{lid}/latest", timeout=20)
                    if lr.status_code == 200:
                        for m in (lr.json().get("results") or []):
                            p = sensor_param.get(m.get("sensorsId"))
                            if not p:
                                continue
                            latest[p["name"]] = {
                                "value": m.get("value"), "unit": p.get("units"),
                                "display_name": p.get("displayName"),
                                "updated_utc": (m.get("datetime") or {}).get("utc")}
                    else:
                        note = f"latest HTTP {lr.status_code}"
                except Exception as e:
                    note = f"latest fetch failed: {e}"
                pm25 = (latest.get("pm25") or {}).get("value")
                stations.append({
                    "id": lid, "name": loc.get("name"), "locality": loc.get("locality"),
                    "provider": (loc.get("provider") or {}).get("name"),
                    "owner": (loc.get("owner") or {}).get("name"),
                    "coordinates": loc.get("coordinates"), "timezone": loc.get("timezone"),
                    "last_updated": _last_utc(loc),
                    "distance_m": loc.get("distance"),
                    "latest": latest,
                    "aqi": round(aqi_from_pm25(pm25), 1) if isinstance(pm25, (int, float)) else None,
                    "aqi_basis": "US EPA PM2.5 breakpoints (station-measured PM2.5)",
                    **({"note": note} if note else {})})
    except Exception as e:
        return {"available": False, "source": "openaq-v3",
                "reason": f"OpenAQ v3 request failed: {e}", "stations": []}
    if not stations:
        return {"available": False, "source": "openaq-v3",
                "reason": f"no OpenAQ locations within {radius_m} m of {city_name} ({clat},{clng})",
                "center": {"lat": clat, "lng": clng}, "stations": []}
    return {"available": True, "source": "openaq-v3", "city_query": city_name,
            "center": {"lat": clat, "lng": clng}, "radius_m": int(radius_m),
            "count": len(stations), "stations": stations}

def _resolve(city_id: str | None, lat, lng, name):
    """Return (city_id, city_name, country, state, points, points_source)."""
    if lat is not None and lng is not None:
        lat_f, lng_f = float(lat), float(lng)
        if not (-90 <= lat_f <= 90 and -180 <= lng_f <= 180):
            raise ValueError(f"invalid coordinates lat={lat_f} lng={lng_f}")
        label = name or f"{lat_f:.4f},{lng_f:.4f}"
        return None, label, None, None, [_n("center", label, lat_f, lng_f)], "custom-coordinates"
    if not city_id:
        raise ValueError("provide city (curated id or registry id) or lat+lng")
    if city_id in CITIES:
        c = CITIES[city_id]
        return city_id, c["name"], c["country"], c.get("state"), c["neighborhoods"], "curated-neighborhoods"
    reg = _by_id().get(city_id)
    if reg:
        return city_id, reg["name"], "India", reg.get("state"), \
            [_n(reg["id"], reg["name"], reg["lat"], reg["lng"])], "registry-center"
    raise ValueError(f"unknown city '{city_id}'; curated: {sorted(CITIES)}; "
                     f"India registry: {len(load_registry())} cities (search via /api/cities?q=...)")

def fetch_snapshot(city_id: str | None = None, lat=None, lng=None, name: str | None = None) -> dict:
    city_id, city_name, country, state, points, points_source = _resolve(city_id, lat, lng, name)
    tomtom_key = os.environ.get("TOMTOM_API_KEY") or None
    fetched_at = datetime.now(timezone.utc).isoformat()
    rows = [{"id": p["id"], "name": p["name"], "lat": p["lat"], "lng": p["lng"],
             "weather": None, "air": None, "traffic": None, "cached": False, "error": None}
            for p in points]
    with httpx.Client(timeout=20) as client:
        for kind, url, var_key, vars_, field, parser in (
            ("weather", WEATHER_URL, "current", WEATHER_VARS, "weather", _parse_weather),
            ("air", AIR_URL, "current", AIR_VARS, "air", _parse_air),
        ):
            missing_idx: list[int] = []
            for i, (p, row) in enumerate(zip(points, rows)):
                hit = _cache_get(kind, p["lat"], p["lng"])
                if hit is not None:
                    row[field] = hit
                    row["cached"] = True
                else:
                    missing_idx.append(i)
            if not missing_idx:
                continue
            missing_pts = [points[i] for i in missing_idx]
            try:
                results = _batch_fetch(client, url, var_key, vars_, missing_pts)
            except Exception as e:
                log.warning("batched %s fetch failed, falling back per-point: %s", kind, e)
                results = []
                for p in missing_pts:
                    try:
                        results.append(_batch_fetch(client, url, var_key, vars_, [p])[0])
                    except Exception:
                        results.append(None)
            for i, data in zip(missing_idx, results):
                p, row = points[i], rows[i]
                if data is None:
                    row["error"] = (row["error"] + "; " if row["error"] else "") + f"{kind} fetch failed"
                    continue
                parsed = parser(data)
                row[field] = parsed
                _cache_put(kind, p["lat"], p["lng"], parsed)
        for p, row in zip(points, rows):
            row["traffic"] = _traffic(client, p["lat"], p["lng"], tomtom_key)
    return {
        "city": city_id, "city_name": city_name, "country": country, "state": state,
        "fetched_at": fetched_at, "mode": "real-live-snapshot",
        "points_source": points_source, "cache_ttl_s": _TTL_S,
        "sources": {"weather_air": "open-meteo (live, no key; batched + cached)",
                    "traffic": "tomtom-traffic" if tomtom_key else "not configured (set TOMTOM_API_KEY) — reported unavailable, never simulated as real",
                    "transit": "not wired (needs per-city GTFS feed)"},
        "neighborhoods": rows,
    }
