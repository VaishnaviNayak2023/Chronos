"""CHRONOS backend — FastAPI application.

Serves the digital-twin APIs used by the Next.js frontend. All dashboard
values derive from the data layer in database/store.py (Tiger Cloud via
DATABASE_URL when configured, otherwise the clearly-labelled local
simulation fallback). Live ticks are broadcast over /ws/live.
"""
from __future__ import annotations
import asyncio, json, logging, os
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Body, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from database.store import get_store, store_error, RANGES
from simulation.city import NBR, ROAD, ROADS, RIVER, LAKE, TRANSIT_ROUTES
from simulation.scenarios import run_scenario, SCENARIO_TYPES
from agents.agent import investigate, SUGGESTED_QUESTIONS
from agents.mcp_client import get_mcp_client
from services.reports import build_report, pdf_bytes
from services.realdata import (list_cities, search_cities, fetch_snapshot, fetch_osm_roads,
                               fetch_stations, CITIES, load_registry, load_places)
from services.real_ingest import ingest_snapshot, source_summary
from services.gtfs import (parse_gtfs_zip, expand_schedule, ingest_rows,
                           download_bundled_feed, BUNDLED_FEEDS)
from services.history import backfill_history, read_history
from services.gtfs_rt import RT_FEEDS, ingest_realtime
from services.real_scenario import estimate_real_whatif
from services.traffic_recorder import record_city_traffic, read_traffic_history
from services.road_network import run_network_scenario
from services.purpleair import purpleair_nearby

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("chronos")

app = FastAPI(title="CHRONOS API", version="1.0.0",
              description="AI-powered smart-city digital twin backend (Tiger Cloud / TimescaleDB).")
_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins or ["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

store = get_store()
_ws_clients: set[WebSocket] = set()
_live_enabled = True
_live_interval = 8.0

# ---------------------------------------------------------------- helpers
def _hours(range_key: str) -> float:
    return RANGES.get(range_key, 24)

def _at(iso: str | None):
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return None

def _jsonable(obj):
    return json.loads(json.dumps(obj, default=str))

@app.exception_handler(Exception)
async def unhandled(request, exc):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": f"Internal error: {exc.__class__.__name__}: {exc}"})

# ---------------------------------------------------------------- real cities (live snapshots)
@app.get("/api/cities")
def cities(q: str = Query(""), limit: int = Query(20), offset: int = Query(0), search: bool = Query(False)):
    # No params (or search=false without q): curated cities, backward compatible.
    # ?q=indore (or ?search=true): search curated + India registry (GeoNames).
    if q or search:
        return _jsonable(search_cities(q, limit, offset))
    return list_cities()

@app.get("/api/real/snapshot")
def real_snapshot(city: str | None = Query(None), lat: float | None = Query(None),
                  lng: float | None = Query(None), name: str | None = Query(None)):
    try:
        cid = city
        if lat is None and lng is None and not cid:
            cid = "bengaluru"
        return _jsonable(fetch_snapshot(city_id=cid, lat=lat, lng=lng, name=name))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})

def _registry_lookup(city: str | None):
    for reg in load_registry():
        if reg["id"] == city:
            return reg
    for reg in load_places():
        if reg["id"] == city:
            return reg
    return None

def _resolve_center(city: str | None, lat, lng):
    if lat is not None and lng is not None:
        return float(lat), float(lng)
    if city in CITIES:
        c = CITIES[city]["center"]
        return c["lat"], c["lng"]
    reg = _registry_lookup(city)
    if reg:
        return reg["lat"], reg["lng"]
    raise ValueError(f"unknown city '{city}'; pass lat+lng or a curated/registry city id")

def _resolve_city_name(city: str) -> str:
    if city in CITIES:
        return CITIES[city]["name"]
    reg = _registry_lookup(city)
    if reg:
        return reg["name"]
    return city

@app.post("/api/real/ingest")
def real_ingest(city: str | None = Query(None), lat: float | None = Query(None),
                lng: float | None = Query(None), name: str | None = Query(None)):
    try:
        cid = city
        if lat is None and lng is None and not cid:
            cid = "bengaluru"
        snap = fetch_snapshot(city_id=cid, lat=lat, lng=lng, name=name)
        result = ingest_snapshot(store, snap)
        return _jsonable({**result, "snapshot_fetched_at": snap["fetched_at"],
                          "points_source": snap["points_source"]})
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})

@app.get("/api/real/ingested")
def real_ingested():
    return _jsonable(source_summary(store))

@app.get("/api/real/roads")
def real_roads(city: str | None = Query(None), lat: float | None = Query(None),
               lng: float | None = Query(None), radius: int = Query(3000), limit: int = Query(150)):
    try:
        clat, clng = _resolve_center(city, lat, lng)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    try:
        return _jsonable(fetch_osm_roads(clat, clng, radius, limit))
    except RuntimeError as e:
        return JSONResponse(status_code=502, content={"detail": str(e)})

@app.get("/api/real/stations")
def real_stations(city: str = Query("Indore"), lat: float | None = Query(None), lng: float | None = Query(None)):
    clat, clng = lat, lng
    if clat is None and clng is None:
        try:
            clat, clng = _resolve_center(city, None, None)
        except ValueError:
            pass
    return _jsonable(fetch_stations(_resolve_city_name(city), clat, clng))

@app.post("/api/real/gtfs/preview")
async def gtfs_preview(file: UploadFile = File(...)):
    try:
        data = await file.read()
        return _jsonable(parse_gtfs_zip(data))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})

def _gtfs_ingest_result(expanded: dict) -> dict:
    url = getattr(store, "database_url", None)
    if not url:
        return {"error": "GTFS ingestion needs the Tiger/Postgres store (set DATABASE_URL)"}
    res = ingest_rows(url, expanded.pop("rows"))
    return {"service_date": expanded["service_date"], "agency_timezone": expanded["agency_timezone"],
            "counts": expanded["counts"], **res, "note": expanded["note"]}

@app.get("/api/real/gtfs/feeds")
def gtfs_feeds():
    return _jsonable({"feeds": [{"id": cid, **meta} for cid, meta in BUNDLED_FEEDS.items()],
                      "note": "Bundled real static GTFS feeds, downloadable per curated city. "
                              "Ingestion expands one service date of scheduled times into "
                              "transit_metrics (source gtfs-scheduled) — schedules, not live positions."})

@app.post("/api/real/gtfs/ingest")
async def gtfs_ingest(file: UploadFile = File(...), date: str | None = Query(None),
                      max_rows: int = Query(400000)):
    try:
        data = await file.read()
        expanded = expand_schedule(data, service_date=date, max_rows=max_rows)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    out = _gtfs_ingest_result(expanded)
    if "error" in out:
        return JSONResponse(status_code=400, content={"detail": out["error"]})
    return _jsonable(out)

@app.post("/api/real/gtfs/ingest-bundled")
def gtfs_ingest_bundled(city: str = Query("bengaluru"), date: str | None = Query(None),
                        max_rows: int = Query(400000)):
    try:
        data = download_bundled_feed(city)
        expanded = expand_schedule(data, service_date=date, max_rows=max_rows)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except RuntimeError as e:
        return JSONResponse(status_code=502, content={"detail": str(e)})
    out = _gtfs_ingest_result(expanded)
    if "error" in out:
        return JSONResponse(status_code=400, content={"detail": out["error"]})
    return _jsonable({**out, "feed": BUNDLED_FEEDS[city]["name"], "feed_license": BUNDLED_FEEDS[city]["license"]})

@app.post("/api/real/history/backfill")
def real_history_backfill(city: str | None = Query(None), lat: float | None = Query(None),
                          lng: float | None = Query(None), name: str | None = Query(None),
                          days: int = Query(30)):
    """Backfill real hourly history (ERA5 weather + CAMS air) for a place into
    Tiger (source open-meteo-archive). Idempotent; safe to re-run."""
    try:
        return _jsonable(backfill_history(store, city, lat, lng, name, days))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"archive fetch failed: {e}"})

@app.get("/api/real/history")
def real_history(city: str | None = Query(None), lat: float | None = Query(None),
                 lng: float | None = Query(None), name: str | None = Query(None),
                 days: int = Query(30)):
    """Merged hourly series + stats from a previous backfill for the place."""
    try:
        return _jsonable(read_history(store, city, lat, lng, name, days))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})

@app.get("/api/real/gtfs/realtime/feeds")
def gtfs_rt_feeds():
    return _jsonable({"feeds": [{"id": fid, **meta} for fid, meta in RT_FEEDS.items()],
                      "note": "Live GTFS-Realtime vehicle-position feeds (mirrored via reclaim.city). "
                              "Ingestion persists one snapshot at the feed timestamp into "
                              "transit_metrics (source gtfs-realtime) — real positions, "
                              "delay vs schedule not computed."})

@app.post("/api/real/gtfs/realtime/ingest")
def gtfs_rt_ingest(feed: str = Query("delhi")):
    try:
        return _jsonable(ingest_realtime(store, feed))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"realtime fetch failed: {e}"})

@app.post("/api/real/scenario")
def real_scenario(city: str = Query(...), scenario_type: str = Query("traffic_surge"),
                  traffic_increase_pct: float = Query(30), capacity_reduction_pct: float = Query(80),
                  rainfall_mm_h: float = Query(12), point: str | None = Query(None),
                  duration_hours: int = Query(12)):
    """First-order what-if on measured snapshot baselines (see real_scenario)."""
    try:
        snap = fetch_snapshot(city_id=city)
        return _jsonable(estimate_real_whatif(
            snap, scenario_type=scenario_type, traffic_increase_pct=traffic_increase_pct,
            capacity_reduction_pct=capacity_reduction_pct, rainfall_mm_h=rainfall_mm_h,
            point=point, duration_hours=duration_hours))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"snapshot fetch failed: {e}"})

@app.post("/api/real/traffic/record")
def real_traffic_record(city: str = Query(...)):
    """Record one measured TomTom flow sample set for a city (history accrual)."""
    try:
        return _jsonable(record_city_traffic(store, city))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"traffic recording failed: {e}"})

@app.get("/api/real/traffic/history")
def real_traffic_history(city: str = Query(...), days: int = Query(7)):
    """Hourly recorded-speed series for a city (accrued, not archived)."""
    return _jsonable(read_traffic_history(store, city, days))

@app.post("/api/real/network-scenario")
def real_network_scenario(city: str = Query(...), scenario_type: str = Query("traffic_surge"),
                          road_name: str | None = Query(None),
                          traffic_increase_pct: float = Query(30),
                          radius: int = Query(3000)):
    """Graph-assignment what-if over real OSM geometry (see road_network)."""
    try:
        snap = fetch_snapshot(city_id=city)
        try:
            clat, clng = _resolve_center(city, None, None)
        except ValueError:
            pts = snap.get("neighborhoods") or []
            if not pts:
                raise
            clat = sum(z["lat"] for z in pts) / len(pts)
            clng = sum(z["lng"] for z in pts) / len(pts)
        # radius must cover every snapshot zone, else distant zones snap to
        # the graph edge and the model silently represents the wrong places
        import math as _math
        far_m = 0.0
        for z in snap.get("neighborhoods") or []:
            dp = _math.radians(z["lat"] - clat)
            dl = _math.radians(z["lng"] - clng)
            h = _math.sin(dp / 2) ** 2 + _math.cos(_math.radians(clat)) * _math.cos(_math.radians(z["lat"])) * _math.sin(dl / 2) ** 2
            far_m = max(far_m, 12742000.0 * _math.asin(min(1.0, _math.sqrt(h))))
        eff_radius = int(max(radius, min(far_m + 2000, 20000)))
        roads = fetch_osm_roads(clat, clng, eff_radius, 30000, major_only=True)
        out = run_network_scenario(
            snap, roads, scenario_type=scenario_type, road_name=road_name,
            traffic_increase_pct=traffic_increase_pct)
        out["roads_radius_m"] = eff_radius
        out["roads_cached"] = roads.get("cached")
        return _jsonable(out)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    except Exception as e:
        return JSONResponse(status_code=502, content={"detail": f"network scenario failed: {e}"})

@app.get("/api/real/purpleair")
def real_purpleair(city: str | None = Query(None), lat: float | None = Query(None),
                   lng: float | None = Query(None), radius_km: float = Query(25)):
    """Community PurpleAir sensors near a place (needs PURPLEAIR_API_KEY)."""
    try:
        try:
            clat, clng = _resolve_center(city, lat, lng)
        except ValueError:
            from services.realdata import _stations_center
            clat, clng = _stations_center(city, lat, lng)
            if clat is None:
                raise
        return _jsonable(purpleair_nearby(clat, clng, radius_km))
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})

# ---------------------------------------------------------------- status
@app.get("/api/health")
def health():
    return {"ok": True, "mode": store.mode, "sim_time": store.now.isoformat()}

@app.get("/api/status")
def status():
    mcp = get_mcp_client()
    st = mcp.status()
    return {
        "mode": store.mode,
        "tiger_connected": store.mode == "tiger-cloud-postgres",
        "tiger_error": store_error(),
        "database_url_configured": bool(os.environ.get("DATABASE_URL", "").strip()),
        "mcp": st,
        "sim_time": store.now.isoformat(),
        "dataset": {"start": store.start.isoformat(), "end": store.now.isoformat(),
                    "rows": store.counts(), "total_rows": sum(store.counts().values())},
        "profile": store.profile, "crisis_active": store.crisis_active,
        "crisis_neighborhoods": sorted(store.crisis_neighborhoods),
        "live_ingestion": _live_enabled,
        "sensors_total": len(store.sensors),
        "sensors_active": sum(1 for s in store.sensors if s["status"] == "active"),
    }

@app.get("/api/city/geography")
def geography():
    return {
        "neighborhoods": list(NBR.values()),
        "roads": [{k: r[k] for k in ("id", "road_name", "road_type", "lanes", "speed_limit", "capacity",
                                     "neighborhood_id", "status", "geometry", "start_latitude",
                                     "start_longitude", "end_latitude", "end_longitude")} for r in ROADS],
        "river": RIVER, "lake": LAKE,
        "transit_routes": [{"id": r[0], "name": r[1], "stops": r[2]} for r in TRANSIT_ROUTES],
    }

# ---------------------------------------------------------------- KPIs & series
@app.get("/api/kpis")
def kpis(range: str = Query("24h"), at: str | None = None):
    return _jsonable(store.kpis(_hours(range), _at(at)))

@app.get("/api/series/{metric}")
def series(metric: str, range: str = Query("24h"), at: str | None = None, bucket: int = 1):
    bucket = bucket if _hours(range) > 48 else 1
    return _jsonable({"metric": metric, "range": range,
                      "points": store.series(metric, _hours(range), _at(at), bucket)})

@app.get("/api/neighborhoods")
def neighborhoods(at: str | None = None):
    return _jsonable(store.neighborhood_latest(_at(at)))

@app.get("/api/roads")
def roads(at: str | None = None):
    return _jsonable(store.roads_latest(_at(at)))

@app.get("/api/sensors")
def sensors(at: str | None = None, type: str | None = None):
    rows = store.sensors_latest(_at(at))
    if type:
        rows = [r for r in rows if r["sensor_type"] == type]
    return _jsonable(rows)

@app.get("/api/sensors/{sensor_id}/history")
def sensor_history(sensor_id: str, hours: float = 24):
    return _jsonable({"sensor_id": sensor_id, "points": store.sensor_history(sensor_id, hours)})

@app.get("/api/transit/vehicles")
def transit_vehicles(at: str | None = None):
    snap = store.snapshot(_at(at))
    return _jsonable(snap["transit"])

@app.get("/api/map-state")
def map_state(at: str | None = None, mode: str = "traffic"):
    t = store._nearest(_at(at))
    snap = store.snapshot(t)
    return _jsonable({
        "time": t.isoformat(), "mode": mode,
        "neighborhoods": store.neighborhood_latest(t),
        "roads": store.roads_latest(t),
        "sensors": store.sensors_latest(t),
        "transit": snap["transit"],
        "kpis": store.kpis(1, t),
    })

@app.get("/api/time-machine/meta")
def tm_meta():
    times = [t.isoformat() for t in store.times[::max(1, len(store.times) // 200)]]
    return {"start": store.start.isoformat(), "end": store.now.isoformat(),
            "step": "1h", "sampled_times": times, "total_hours": len(store.times)}

@app.get("/api/events")
def events(range: str = Query("24h"), at: str | None = None):
    return _jsonable(store.events(_hours(range), _at(at)))

@app.get("/api/anomalies")
def anomalies():
    return _jsonable(store.anomalies())

# ---------------------------------------------------------------- scenarios
class ScenarioRequest(BaseModel):
    scenario_type: str = "traffic_surge"
    scenario_name: str | None = None
    label: str | None = None
    duration_hours: int = 12
    start_offset_hours: int = 0
    road_id: str | None = None
    neighborhood_ids: list[str] | None = None
    neighborhood_id: str | None = None
    capacity_reduction_pct: float | None = None
    traffic_increase_pct: float | None = None
    rainfall_mm_h: float | None = None
    frequency_increase_pct: float | None = None
    demand_increase_pct: float | None = None
    route_ids: list[str] | None = None
    description: str = ""

@app.get("/api/scenarios/types")
def scenario_types():
    return SCENARIO_TYPES

@app.post("/api/scenarios/run")
def run_scenario_ep(req: ScenarioRequest):
    params = req.model_dump(exclude_none=True)
    try:
        scenario = run_scenario(store, params)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})
    return _jsonable(scenario)

@app.get("/api/scenarios")
def list_scenarios():
    rows = []
    for s in store.scenarios.values():
        rows.append({k: s[k] for k in ("id", "scenario_name", "scenario_type", "status",
                                       "model_version", "created_at", "simulation_start", "summary")})
    return _jsonable(list(reversed(rows)))

@app.get("/api/scenarios/{scenario_id}")
def get_scenario(scenario_id: str):
    s = store.scenarios.get(scenario_id)
    if not s:
        return JSONResponse(status_code=404, content={"detail": "scenario not found"})
    return _jsonable(s)

# ---------------------------------------------------------------- AI
class AskRequest(BaseModel):
    question: str

@app.get("/api/ai/suggested-questions")
def suggested():
    return SUGGESTED_QUESTIONS

@app.post("/api/ai/ask")
def ask(req: AskRequest):
    if not req.question.strip():
        return JSONResponse(status_code=400, content={"detail": "question is required"})
    return _jsonable(investigate(req.question.strip(), store))

@app.get("/api/ai/investigations")
def investigations():
    return _jsonable(store.investigations[-20:][::-1])

# ---------------------------------------------------------------- ingestion / demo
class TickRequest(BaseModel):
    profile: str | None = None
    crisis_neighborhoods: list[str] | None = None

@app.post("/api/ingest/tick")
def ingest_tick(req: TickRequest | None = None):
    r = req or TickRequest()
    result = store.tick(profile=r.profile,
                        crisis_neighborhoods=set(r.crisis_neighborhoods) if r.crisis_neighborhoods is not None else None)
    return _jsonable({**result, "kpis": store.kpis(1), "counts": store.counts()})

@app.post("/api/ingest/reset")
def ingest_reset():
    store.reset()
    return {"ok": True, "sim_time": store.now.isoformat(), "rows": store.counts()}

@app.post("/api/demo/crisis")
def demo_crisis():
    affected = ["riverbend", "downtown", "lakeview"]
    result = store.tick(profile="combined_crisis", crisis_neighborhoods=set(affected))
    # advance a few hours so anomalies + map reflect the event
    for _ in range(3):
        result = store.tick(profile="combined_crisis", crisis_neighborhoods=set(affected))
    ms = {"time": store.now.isoformat(), "neighborhoods": store.neighborhood_latest(),
          "roads": store.roads_latest(), "kpis": store.kpis(1)}
    payload = {"ok": True, "event": "City Crisis Simulation", "affected_neighborhoods": affected,
               "tick": result, "kpis": store.kpis(1), "events": store.events(6),
               "anomalies": store.anomalies()[:10],
               "map_state": ms}
    _schedule_broadcast(payload)
    return _jsonable(payload)

class InterventionRequest(BaseModel):
    intervention: str = "transit_boost"   # transit_boost | signal_priority | road_metering

@app.post("/api/demo/intervention")
def demo_intervention(req: InterventionRequest):
    affected = sorted(store.crisis_neighborhoods) or ["riverbend", "downtown", "lakeview"]
    if req.intervention == "transit_boost":
        params = {"scenario_type": "transit_expansion", "frequency_increase_pct": 30,
                  "neighborhood_ids": affected, "duration_hours": 12,
                  "label": "Crisis intervention: +30% transit frequency"}
    elif req.intervention == "signal_priority":
        params = {"scenario_type": "traffic_surge", "traffic_increase_pct": -12,
                  "neighborhood_ids": affected, "duration_hours": 12,
                  "label": "Crisis intervention: signal priority (-12% effective demand)"}
    else:
        params = {"scenario_type": "road_closure", "road_id": "river_road",
                  "capacity_reduction_pct": 40, "neighborhood_ids": affected,
                  "duration_hours": 6, "label": "Crisis intervention: meter River Road access"}
    scenario = run_scenario(store, params)
    payload = {"ok": True, "intervention": req.intervention, "scenario": scenario,
               "current_kpis": store.kpis(1)}
    _schedule_broadcast(payload)
    return _jsonable(payload)

# ---------------------------------------------------------------- reports
@app.get("/api/reports/{kind}")
def report(kind: str):
    return _jsonable(build_report(store, kind))

@app.get("/api/reports/{kind}/pdf")
def report_pdf(kind: str):
    data = pdf_bytes(build_report(store, kind))
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="chronos-{kind}-report.pdf"'})

# ---------------------------------------------------------------- websocket + live loop
async def _broadcast(payload: dict):
    dead = []
    for ws in list(_ws_clients):
        try:
            await ws.send_text(json.dumps(payload, default=str))
        except Exception:
            dead.append(ws)
    for ws in dead:
        _ws_clients.discard(ws)

def _schedule_broadcast(payload: dict):
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_broadcast({"type": "tick", **payload}))
    except RuntimeError:
        pass

@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    await ws.accept()
    _ws_clients.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "hello", "mode": store.mode,
                                       "sim_time": store.now.isoformat(),
                                       "tiger_connected": store.mode == "tiger-cloud-postgres"}))
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=30)
                if msg.strip() == "ping":
                    await ws.send_text(json.dumps({"type": "pong", "sim_time": store.now.isoformat()}))
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"type": "heartbeat", "sim_time": store.now.isoformat()}))
    except WebSocketDisconnect:
        pass
    finally:
        _ws_clients.discard(ws)

async def _live_loop():
    await asyncio.sleep(6)
    while True:
        if _live_enabled:
            try:
                result = store.tick()
                await _broadcast({"type": "tick", "tick": result, "kpis": store.kpis(1)})
            except Exception as e:
                log.warning("live tick failed: %s", e)
        await asyncio.sleep(_live_interval)

async def _real_ingest_loop():
    """Optional poller: REAL_INGEST_CITIES=id1,id2 REAL_INGEST_INTERVAL_S=3600.
    Off unless REAL_INGEST_CITIES is set (protects free-tier quotas)."""
    ids = [s.strip() for s in os.environ.get("REAL_INGEST_CITIES", "").split(",") if s.strip()]
    if not ids:
        return
    interval = max(300, int(os.environ.get("REAL_INGEST_INTERVAL_S", "3600") or 3600))
    await asyncio.sleep(20)
    while True:
        for cid in ids:
            try:
                snap = await asyncio.to_thread(fetch_snapshot, cid)
                res = await asyncio.to_thread(ingest_snapshot, store, snap)
                log.info("real ingest %s: +%s weather +%s air rows", cid, res["inserted_weather"], res["inserted_air"])
            except Exception as e:
                log.warning("real ingest loop failed for %s: %s", cid, e)
        await asyncio.sleep(interval)

async def _traffic_record_loop():
    """Accrue real traffic history: record curated cities' TomTom flow every
    TRAFFIC_RECORD_INTERVAL_MIN minutes (default 60, 0 disables). No-ops
    unless Tiger mode + a TomTom key are present (quota: ~6 pts x 5 cities x
    24/day at hourly cadence)."""
    interval_min = int(os.environ.get("TRAFFIC_RECORD_INTERVAL_MIN", "60") or 60)
    if interval_min <= 0:
        return
    ids = [s.strip() for s in os.environ.get(
        "TRAFFIC_RECORD_CITIES", ",".join(sorted(CITIES))).split(",") if s.strip()]
    await asyncio.sleep(45)
    while True:
        if getattr(store, "mode", "") == "tiger-cloud-postgres" and os.environ.get("TOMTOM_API_KEY"):
            for cid in ids:
                try:
                    res = await asyncio.to_thread(record_city_traffic, store, cid)
                    log.info("traffic recorder %s: +%s samples @ %s", cid, res["inserted"], res["sample_time"])
                except Exception as e:
                    log.warning("traffic recorder failed for %s: %s", cid, e)
        await asyncio.sleep(interval_min * 60)

@app.on_event("startup")
async def _startup():
    asyncio.create_task(_live_loop())
    asyncio.create_task(_real_ingest_loop())
    asyncio.create_task(_traffic_record_loop())
    log.info("CHRONOS backend ready · mode=%s · sim_time=%s · rows=%s",
             store.mode, store.now.isoformat(), store.counts())
