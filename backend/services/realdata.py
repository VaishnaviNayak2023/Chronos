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
  otherwise reported unavailable (never faked). Snapshots add a derived
  city traffic summary over the sampled points. (TomTom Incidents returns
  404 on this key — a different product entitlement — so no incident layer
  is claimed.)
* Ground truth: nearest OpenAQ reporting station with measured PM2.5 within
  25 km of the center point is fused into the snapshot (`ground_station`)
  when coverage exists; otherwise the payload says modelled-only.
* Transit: bundled per-city static GTFS feeds (BMTC Bengaluru) expand into
  scheduled transit_metrics rows (source `gtfs-scheduled`) via
  services/gtfs.py — schedules, not live positions.

Snapshots are labelled with real source + fetch time and a per-point
`cached` flag. They are NOT persisted into the simulation hypertables
(those stay simulation-labelled).
"""
from __future__ import annotations
import gzip, json, logging, os, re, threading, time
from datetime import datetime, timezone

import httpx

from simulation.engine import aqi_from_pm25
from services.gtfs import BUNDLED_FEEDS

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
    info = dict(_REGISTRY_META)
    info["towns_count"] = len(_REGISTRY) if _REGISTRY is not None else 0
    info["places_count"] = len(load_places())
    info["places_source"] = _PLACES_META.get("source")
    return info

# ---------------------------------------------------------- India places (villages tier)
# GeoNames populated places below town tier (villages/small settlements, any
# population incl. 0): backend/data/india_places.json, built by the same
# importer. Searchable after towns; Census 2011 counted 640,955 villages —
# GeoNames coverage of them is partial (labelled honestly in payloads).
_PLACES: list[dict] | None = None
_PLACES_META: dict = {}
_PLACES_BY_ID: dict | None = None
_PLACES_INDEX: list | None = None

def _places_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "data", "india_places.tsv.gz"))

def load_places() -> list[dict]:
    global _PLACES, _PLACES_META
    if _PLACES is not None:
        return _PLACES
    with _REG_LOCK:
        if _PLACES is not None:
            return _PLACES
        path = _places_path()
        if os.path.exists(path):
            try:
                places: list[dict] = []
                meta: dict = {}
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("#"):
                            m = re.search(r"generated_at=(\S+)", line)
                            if m:
                                meta["generated_at"] = m.group(1)
                            continue
                        parts = line.rstrip("\n").split("\t")
                        if len(parts) < 7:
                            continue
                        try:
                            lat, lng, pop = float(parts[4]), float(parts[5]), int(parts[6] or 0)
                        except ValueError:
                            continue
                        places.append({"id": parts[0], "name": parts[1], "asciiname": parts[2],
                                       "state": parts[3], "lat": lat, "lng": lng,
                                       "population": pop, "tier": "place",
                                       "name_lower": parts[1].lower()})
                _PLACES = places
                meta["source"] = ("GeoNames IN.zip villages/small populated places "
                                  "(india_places.tsv.gz; partial Census village coverage)")
                meta["count"] = len(places)
                _PLACES_META = meta
                log.info("India places registry loaded: %s places", len(_PLACES))
            except Exception as e:
                log.warning("India places registry failed to load (%s): %s", path, e)
                _PLACES, _PLACES_META = [], {}
        else:
            _PLACES = []
        return _PLACES

def _places_by_id() -> dict[str, dict]:
    global _PLACES_BY_ID
    if _PLACES_BY_ID is None:
        _PLACES_BY_ID = {p["id"]: p for p in load_places()}
    return _PLACES_BY_ID

def _places_index() -> list:
    """Pre-lowercased (name, asciiname, entry) tuples for fast linear search."""
    global _PLACES_INDEX
    if _PLACES_INDEX is None:
        _PLACES_INDEX = [(p["name_lower"], (p.get("asciiname") or "").lower(), p)
                         for p in load_places()]
    return _PLACES_INDEX

def _by_id() -> dict[str, dict]:
    return {c["id"]: c for c in load_registry()}

def _curated_entry(cid: str, c: dict) -> dict:
    return {"id": cid, "name": c["name"], "country": c["country"], "state": c.get("state"),
            "lat": c["center"]["lat"], "lng": c["center"]["lng"], "population": None,
            "source": "curated", "has_neighborhoods": True}

def _registry_entry(c: dict) -> dict:
    return {"id": c["id"], "name": c["name"], "country": "India", "state": c.get("state"),
            "lat": c["lat"], "lng": c["lng"], "population": c.get("population", 0),
            "tier": c.get("tier", "town"),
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
    if q:
        # Villages/small places rank after towns (score +5 tier penalty) but
        # remain fully searchable and snapshot-able by id. Tight loop over
        # the pre-lowercased name index (hundreds of thousands of places).
        ql = q.lower()
        for nl, al, c in _places_index():
            if nl == ql:
                s = 0
            elif nl.startswith(ql) or al.startswith(ql):
                s = 1
            elif ql in nl:
                s = 2
            elif al and ql in al:
                s = 3
            else:
                continue
            e = _registry_entry(c)
            e["source"] = "geonames-place"
            scored.append((s + 5, -(c.get("population") or 0), e))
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

_ROADS_CACHE: dict[tuple, tuple[float, dict]] = {}

def fetch_osm_roads(lat: float, lng: float, radius_m: int = 3000, limit: int = 150,
                    major_only: bool = False) -> dict:
    """Real road geometry around a point from OpenStreetMap (Overpass API).

    Public Overpass instances are slow/flaky (429/504 under load), so this
    tries the primary host, backs off, retries, then falls back to a mirror
    instance; successful results are cached for 1h per center/radius.
    """
    radius_m = max(200, min(int(radius_m or 3000), 20000))
    limit = max(1, min(int(limit or 150), 30000))
    key = (round(float(lat), 3), round(float(lng), 3), radius_m, limit, major_only)
    now = time.time()
    with _CACHE_LOCK:
        hit = _ROADS_CACHE.get(key)
        if hit and hit[0] > now:
            return {**hit[1], "cached": True}
    if major_only:
        # Arterial classes only, full geometry (no simplification: interior
        # junction points are connectivity for the assignment graph).
        q = ('[out:json][timeout:120];way["highway"~"^(motorway|motorway_link|trunk|trunk_link|'
             'primary|primary_link|secondary|secondary_link|tertiary|tertiary_link)$"]'
             f'(around:{radius_m},{lat},{lng});out geom {limit};')
    else:
        q = (f'[out:json][timeout:60];way["highway"](around:{radius_m},{lat},{lng});'
             f'out geom {max(400, min(limit, 3000))};')
    query = q
    hosts = (["https://overpass.openstreetmap.fr/api/interpreter",
              "https://overpass-api.de/api/interpreter",
              "https://overpass.openstreetmap.fr/api/interpreter"] if major_only else
             ["https://overpass-api.de/api/interpreter",
              "https://overpass.openstreetmap.fr/api/interpreter",
              "https://overpass-api.de/api/interpreter"])
    last_err = None
    payload = None
    for attempt, url in enumerate(hosts):
        if attempt:
            time.sleep(5 if attempt == 1 else 20)  # backoff for capacity-limited instances
        try:
            with httpx.Client(timeout=90, headers={"User-Agent": "chronos-realdata/1.0"}) as client:
                r = client.post(url, data={"data": query})
                r.raise_for_status()
                payload = r.json()
            break
        except Exception as e:
            last_err = e
            payload = None
            log.warning("Overpass attempt %d (%s) failed: %s", attempt + 1, url, e)
    if payload is None:
        raise RuntimeError(f"OpenStreetMap Overpass request failed after retry: {last_err}")
    roads = []
    for el in payload.get("elements", []):
        geom = el.get("geometry") or []
        if len(geom) < 2:
            continue
        pts = _simplify_points([[round(g["lat"], 6), round(g["lon"], 6)] for g in geom],
                                max_pts=100000 if major_only else 14)
        tags = el.get("tags", {}) or {}
        roads.append({"name": tags.get("name"), "highway_type": tags.get("highway"),
                      "points": pts})
    roads.sort(key=lambda r: (r["name"] is None, -len(r["points"])))
    result = {"source": "openstreetmap-overpass", "center": {"lat": lat, "lng": lng},
              "radius_m": radius_m, "count": len(roads), "roads": roads[:limit],
              "major_only": major_only, "cached": False}
    with _CACHE_LOCK:
        _ROADS_CACHE[key] = (now + 3600, result)
    return result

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
    if not matches:
        matches = [r for r in load_places()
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

def _grid_points(base_id: str, name: str, lat: float, lng: float, spacing_deg: float) -> list[dict]:
    """3x3 modelled-grid sampling around a registry centre (centre first).

    Open-Meteo weather/air are ~9-11 km model cells, so a town/village is
    represented by its centre cell plus the 8 neighbouring cells, each
    labelled as a grid cell (never as sensors). Duplicate model cells are
    called out in the snapshot's model_note.
    """
    dirs = [("centre", 0, 0), ("north", 1, 0), ("north-east", 1, 1), ("east", 0, 1),
            ("south-east", -1, 1), ("south", -1, 0), ("south-west", -1, -1),
            ("west", 0, -1), ("north-west", 1, -1)]
    pts = []
    for i, (label, dlat, dlng) in enumerate(dirs):
        nm = name if label == "centre" else f"{name} {label} cell"
        pts.append(_n(f"{base_id}_g{i}", nm,
                      round(lat + dlat * spacing_deg, 6), round(lng + dlng * spacing_deg, 6)))
    return pts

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
            _grid_points(reg["id"], reg["name"], reg["lat"], reg["lng"], 0.09), "registry-grid-3x3"
    pl = _places_by_id().get(city_id)
    if pl:
        return city_id, pl["name"], "India", pl.get("state"), \
            _grid_points(pl["id"], pl["name"], pl["lat"], pl["lng"], 0.045), "registry-place-grid-3x3"
    raise ValueError(f"unknown city '{city_id}'; curated: {sorted(CITIES)}; "
                     f"India registry: {len(load_registry())} towns + {len(load_places())} places (search via /api/cities?q=...)")

_STATION_CACHE: dict[tuple, tuple[float, dict | None]] = {}

def _nearest_ground_station(city_name: str, lat: float, lng: float) -> dict | None:
    """Nearest OpenAQ reporting station with measured PM2.5 (within 25 km of the
    center point), cached for the snapshot TTL. None when unconfigured, out of
    coverage, or no recent station reports PM2.5 — modelled air is never
    relabelled as measured."""
    key = (round(float(lat), 3), round(float(lng), 3))
    now = time.time()
    with _CACHE_LOCK:
        hit = _STATION_CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
    out = None
    try:
        r = fetch_stations(city_name, float(lat), float(lng))
        if r.get("available"):
            def _num(v):
                return v if isinstance(v, (int, float)) else None
            def _recent(iso) -> bool:
                """True when an OpenAQ updated_utc is within 48h of now (wall clock)."""
                if not iso:
                    return False
                try:
                    t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
                except ValueError:
                    return False
                if t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)
                age_s = (datetime.now(timezone.utc) - t).total_seconds()
                return -86400 <= age_s <= 48 * 3600
            cands = []
            for s in r.get("stations") or []:
                latest = s.get("latest") or {}
                pm25 = _num((latest.get("pm25") or {}).get("value"))
                if pm25 is not None and _recent((latest.get("pm25") or {}).get("updated_utc")):
                    dist = s.get("distance_m")
                    cands.append((dist if isinstance(dist, (int, float)) else 1 << 62, s, latest))
            if cands:
                cands.sort(key=lambda t: t[0])
                _dist, s, latest = cands[0]
                def _v(k):
                    return _num((latest.get(k) or {}).get("value"))
                pm25 = _v("pm25")
                out = {"name": s.get("name"), "provider": s.get("provider"), "owner": s.get("owner"),
                       "distance_m": s.get("distance_m"),
                       "pm25_ugm3": pm25, "pm10_ugm3": _v("pm10"), "no2_ugm3": _v("no2"), "o3_ugm3": _v("o3"),
                       "aqi": round(aqi_from_pm25(pm25), 1) if pm25 is not None else None,
                       "aqi_basis": "US EPA PM2.5 breakpoints (station-measured PM2.5)",
                       "observed_utc": (latest.get("pm25") or {}).get("updated_utc"),
                       "source": "openaq-v3"}
    except Exception as e:
        log.warning("nearest ground station lookup failed: %s", e)
    with _CACHE_LOCK:
        _STATION_CACHE[key] = (now + _TTL_S, out)
    return out

def _traffic_summary(pairs: list) -> dict | None:
    """City-level TomTom summary derived over the sampled points (labelled as such)."""
    vals = [(p, r["traffic"]) for p, r in pairs if r.get("traffic")]
    if not vals:
        return None
    def _nums(k):
        return [t[k] for _, t in vals if isinstance(t.get(k), (int, float))]
    speeds, free = _nums("current_speed_kmh"), _nums("free_flow_speed_kmh")
    ratios = []
    for _, t in vals:
        ct, ft = t.get("current_travel_time_s"), t.get("free_flow_travel_time_s")
        if isinstance(ct, (int, float)) and isinstance(ft, (int, float)) and ft > 0:
            ratios.append(ct / ft)
    slowest_point, slowest_speed = None, None
    for p, t in vals:
        v = t.get("current_speed_kmh")
        if isinstance(v, (int, float)) and (slowest_speed is None or v < slowest_speed):
            slowest_speed, slowest_point = v, p["name"]
    def _mean(xs):
        return round(sum(xs) / len(xs), 2) if xs else None
    return {
        "points_reporting": len(vals),
        "mean_current_speed_kmh": (round(sum(speeds) / len(speeds), 1) if speeds else None),
        "mean_free_flow_speed_kmh": (round(sum(free) / len(free), 1) if free else None),
        "min_current_speed_kmh": slowest_speed, "slowest_point": slowest_point,
        "road_closures": sum(1 for _, t in vals if t.get("road_closure")),
        "mean_travel_time_ratio": _mean(ratios),
        "source": "tomtom-traffic (city summary derived over sampled snapshot points)",
    }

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
    # measured ground truth near the center point (OpenAQ), when coverage exists
    if rows:
        clat, clng = rows[0]["lat"], rows[0]["lng"]
    else:
        clat = clng = None
    ground = _nearest_ground_station(city_name, clat, clng) if clat is not None else None
    summary = _traffic_summary(list(zip(points, rows))) if tomtom_key else None
    sigs = [((r["weather"] or {}).get("temperature_c"), (r["air"] or {}).get("pm25_ugm3")) for r in rows]
    distinct = len({s for s in sigs if s[0] is not None or s[1] is not None})
    model_note = ("Open-Meteo model-grid values (~9-11 km cells), not street-level sensors.")
    if rows and distinct < len(rows):
        model_note += (f" {len(rows) - distinct} of {len(rows)} points share a model cell "
                       "with another point (identical values).")
    transit_src = ("bundled GTFS feed available for this city — ingest scheduled transit via "
                   "POST /api/real/gtfs/ingest-bundled (source gtfs-scheduled, schedules not live positions)"
                   if city_id in BUNDLED_FEEDS else
                   "per-city GTFS feeds (bundled now: " + ", ".join(sorted(BUNDLED_FEEDS)) + "); scheduled only")
    return {
        "city": city_id, "city_name": city_name, "country": country, "state": state,
        "fetched_at": fetched_at, "mode": "real-live-snapshot",
        "points_source": points_source, "cache_ttl_s": _TTL_S,
        "model_note": model_note,
        "ground_station": ground,
        "traffic_summary": summary,
        "sources": {"weather_air": "open-meteo (live, no key; batched + cached)",
                    "ground_air": ("openaq-v3 nearest reporting station (measured PM2.5)"
                                   if ground else "no OpenAQ station with measured PM2.5 within 25 km — modelled air only, never relabelled"),
                    "traffic": "tomtom-traffic" if tomtom_key else "not configured (set TOMTOM_API_KEY) — reported unavailable, never simulated as real",
                    "transit": transit_src},
        "neighborhoods": rows,
    }
