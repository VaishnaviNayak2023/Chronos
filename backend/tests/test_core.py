"""CHRONOS core tests — pure-unit level (no Tiger, no network except loopback-refused).

Run from backend/:  python -m pytest tests -q
"""
import io, os, sys, zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from simulation.engine import aqi_from_pm25
from simulation.city import ROAD
from simulation.scenarios import run_scenario
from database.store import LocalStore
from agents.sqlguard import validate_sql, ensure_limit
from agents.agent import _evidence, _llm_narrative
from services.realdata import search_cities, _cache_put, _cache_get, _simplify_points, fetch_stations
from services.gtfs import parse_gtfs_zip, expand_schedule, BUNDLED_FEEDS

STORE = LocalStore(seed=42, days=2)

# ---------------------------------------------------------------- AQI (EPA PM2.5)
def test_aqi_breakpoints():
    assert round(aqi_from_pm25(0)) == 0
    assert round(aqi_from_pm25(12.0)) == 50
    assert round(aqi_from_pm25(35.4)) == 100
    assert round(aqi_from_pm25(55.4)) == 150
    assert aqi_from_pm25(600) == 500.0

# ---------------------------------------------------------------- SQL guard
def test_sqlguard_allows_select():
    ok, why = validate_sql("SELECT neighborhood_id FROM traffic_metrics LIMIT 10")
    assert ok, why

def test_sqlguard_blocks_writes_and_ddl():
    for bad in ("DELETE FROM traffic_metrics WHERE 1=1",
                "DROP TABLE traffic_metrics",
                "UPDATE traffic_metrics SET congestion_index = 0",
                "SELECT * FROM employee_secrets LIMIT 5"):
        ok, why = validate_sql(bad)
        assert not ok, f"should block: {bad} ({why})"

def test_ensure_limit():
    out = ensure_limit("SELECT * FROM traffic_metrics")
    assert "LIMIT 200" in out.upper()

# ---------------------------------------------------------------- scenarios
def test_scenario_unknown_road_rejected():
    try:
        run_scenario(STORE, {"scenario_type": "road_closure", "road_id": "no_such_road"})
        raise AssertionError("expected ValueError")
    except ValueError as e:
        assert "unknown road_id" in str(e)

def test_scenario_unknown_type_rejected():
    try:
        run_scenario(STORE, {"scenario_type": "moon_launch"})
        raise AssertionError("expected ValueError")
    except ValueError as e:
        assert "unknown scenario_type" in str(e)

def test_scenario_valid_closure():
    r = run_scenario(STORE, {"scenario_type": "road_closure", "road_id": "central_ave", "duration_hours": 2})
    assert r["scenario_type"] == "road_closure"
    assert r["model_version"] == "chronos-sim-v1"

# ---------------------------------------------------------------- airport roads fix
def test_airport_has_traffic_rows():
    assert any(r["neighborhood_id"] == "airport" for r in STORE.tables["traffic"])

def test_co_rising_airport_series():
    ev, _ = _evidence("co_rising", STORE)
    airport = [r for r in ev if r["neighborhood"] == "Airport Corridor"][0]
    assert airport["latest_congestion"] is not None
    assert airport["note"] is None

# ---------------------------------------------------------------- India registry search
def test_registry_search_indore():
    r = search_cities("indore")
    assert r["total"] >= 1
    assert r["results"][0]["name"] == "Indore"

def test_registry_search_disambiguates_states():
    r = search_cities("rampur", limit=20)
    states = {x["state"] for x in r["results"]}
    assert len(states) >= 2

# ---------------------------------------------------------------- snapshot cache + point simplification
def test_snapshot_cache_roundtrip():
    _cache_put("weather", 12.9716, 77.5946, {"temperature_c": 21.5})
    assert _cache_get("weather", 12.9716, 77.5946) == {"temperature_c": 21.5}
    assert _cache_get("air", 12.9716, 77.5946) is None

def test_simplify_points():
    pts = [[float(i), float(i)] for i in range(60)]
    out = _simplify_points(pts, 14)
    assert len(out) <= 14
    assert out[0] == pts[0] and out[-1] == pts[-1]

# ---------------------------------------------------------------- GTFS preview
def _mini_gtfs() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nS1,Alpha,12.97,77.59\nS2,Beta,12.98,77.60\n")
        z.writestr("routes.txt", "route_id,route_short_name,route_long_name,route_type\nR1,27,Alpha-Beta,3\n")
        z.writestr("trips.txt", "route_id,trip_id\nR1,T1\nR1,T2\n")
        z.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence\nT1,S1,1\nT1,S2,2\n")
    return buf.getvalue()

def test_gtfs_preview_parses():
    out = parse_gtfs_zip(_mini_gtfs())
    assert out["stop_count"] == 2
    assert out["route_count"] == 1
    assert out["trip_count"] == 2
    assert out["routes_sample"][0]["short_name"] == "27"
    assert out["stops_sample"][0]["stop_name"] == "Alpha"

def test_gtfs_preview_rejects_garbage():
    try:
        parse_gtfs_zip(b"not a zip")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

def _schedulable_gtfs():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("agency.txt", "agency_id,agency_name,agency_timezone\nBMTC,BMTC,Asia/Kolkata\n")
        z.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nS1,Alpha,12.9700,77.5900\nS2,Beta,12.9800,77.5900\n")
        z.writestr("routes.txt", "route_id,route_short_name,route_long_name,route_type\nR1,27,Alpha-Beta,3\n")
        z.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nWKDY,1,1,1,1,1,0,0,20261201,20261231\n")
        z.writestr("trips.txt", "route_id,service_id,trip_id\nR1,WKDY,T1\nR1,WKDY,T2\n")
        z.writestr("stop_times.txt",
                   "trip_id,arrival_time,stop_id,stop_sequence\n"
                   "T1,08:00:00,S1,1\nT1,08:05:00,S2,2\n"
                   "T2,25:10:00,S1,1\n")
    return buf.getvalue()

def test_gtfs_expand_schedule_weekday_and_after_midnight():
    from datetime import datetime, timezone
    out = expand_schedule(_schedulable_gtfs(), service_date="20261207")  # Monday
    assert out["source"] == "gtfs-scheduled"
    assert out["service_date"] == "2026-12-07"
    assert out["counts"]["trips_active"] == 2
    rows = {(r["vehicle_id"], r["latitude"]): r for r in out["rows"]}
    t1_first = rows[("T1", 12.97)]
    # 08:00 IST == 02:30 UTC
    assert t1_first["time"] == datetime(2026, 12, 7, 2, 30, tzinfo=timezone.utc)
    assert t1_first["speed_kmh"] is None  # first stop of trip
    assert t1_first["passenger_count"] is None and t1_first["delay_minutes"] == 0
    t1_second = rows[("T1", 12.98)]
    # 1.112 km in 5 min ~= 13.3 km/h derived speed
    assert t1_second["speed_kmh"] is not None and 10.0 < t1_second["speed_kmh"] < 16.0
    t2 = rows[("T2", 12.97)]
    # GTFS 25:10 on service date Dec 7 == Dec 8 01:10 IST == Dec 7 19:40 UTC
    assert t2["time"] == datetime(2026, 12, 7, 19, 40, tzinfo=timezone.utc)

def test_gtfs_expand_schedule_rejects_inactive_date():
    try:
        expand_schedule(_schedulable_gtfs(), service_date="20261206")  # Sunday, no service
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

def test_gtfs_bundled_feeds_registry():
    assert "bengaluru" in BUNDLED_FEEDS
    assert BUNDLED_FEEDS["bengaluru"]["url"].endswith("bmtc.zip")

# ---------------------------------------------------------------- LLM narrative gating
def test_llm_narrative_no_key_falls_back(monkeypatch):
    monkeypatch.delenv("AI_MODEL_API_KEY", raising=False)
    fallback = ("ans", [], [], "conf")
    out, used = _llm_narrative("q?", "city_summary", {}, fallback)
    assert out == fallback and used is False

def test_llm_narrative_unreachable_falls_back(monkeypatch):
    monkeypatch.setenv("AI_MODEL_API_KEY", "fake-key-for-test")
    monkeypatch.setenv("AI_MODEL_BASE_URL", "http://127.0.0.1:9/v1")
    fallback = ("ans", [], [], "conf")
    out, used = _llm_narrative("q?", "city_summary", {}, fallback)
    assert out == fallback and used is False

# ---------------------------------------------------------------- OpenAQ stations gating
def test_stations_no_key_unavailable(monkeypatch):
    monkeypatch.delenv("OPENAQ_API_KEY", raising=False)
    out = fetch_stations("Indore", 22.7196, 75.8577)
    assert out["available"] is False
    assert "not configured" in out["reason"]

# ---------------------------------------------------------------- KPI NULL-window fallback
def test_kpis_null_sql_falls_back_to_local_values():
    """Empty SQL window (all AVG NULL) must fall back to local KPI keys, not KeyError."""
    from database.store import PostgresStore
    s = PostgresStore.__new__(PostgresStore)
    LocalStore.__init__(s, seed=42, days=2)  # in-memory only; no DB connection
    s.errors = []
    def fake(sql, params=()):
        return [{"congestion": None, "speed": None, "aqi": None, "pm25": None,
                 "no2": None, "temp": None, "hum": None, "delay": None, "energy": None}]
    s.execute_readonly = fake
    out = s.kpis(24)
    assert out["source"] == "tiger-cloud-sql"
    assert out["avg_congestion"] is not None
    assert out["citywide_aqi"] is not None

# ---------------------------------------------------------------- registry grid sampling
def test_registry_grid_sampling():
    from services.realdata import _resolve, _grid_points
    _cid, name, _co, _st, points, source = _resolve("in1269743", None, None, None)  # Indore (registry town)
    assert source == "registry-grid-3x3"
    assert len(points) == 9
    assert points[0]["name"] == name  # centre first (ground-station fusion anchors here)
    assert abs(abs(points[1]["lat"] - points[0]["lat"]) - 0.09) < 1e-6  # north cell one grid step away
    ids = [p["id"] for p in points]
    assert len(set(ids)) == 9
    grid = _grid_points("x1", "Village", 10.0, 20.0, 0.045)
    assert grid[0]["name"] == "Village" and "north-east" in grid[2]["name"]

# ---------------------------------------------------------------- real history archive rows
def test_history_row_building_skips_missing_hours():
    from services.history import build_history_rows
    wx = {"hourly": {"time": ["2026-12-01T00:00", "2026-12-01T01:00", "2026-12-01T02:00"],
                     "temperature_2m": [15.1, None, 16.0], "relative_humidity_2m": [60, 61, 62],
                     "precipitation": [0.0, 0.0, 0.1], "wind_speed_10m": [5, 6, 7],
                     "wind_direction_10m": [90, 100, 110], "surface_pressure": [1010, 1011, 1012]}}
    air = {"hourly": {"time": ["2026-12-01T00:00", "2026-12-01T01:00", "2026-12-01T02:00"],
                      "pm2_5": [74.7, 80.0, None], "pm10": [90, 95, 100],
                      "nitrogen_dioxide": [10.3, 12.0, 13.0], "carbon_monoxide": [300, 310, 320],
                      "ozone": [20, 21, 22]}}
    wx_rows, air_rows = build_history_rows(wx, air)
    assert len(wx_rows) == 2 and len(air_rows) == 2  # null-temp / null-pm25 hours skipped, never interpolated
    assert wx_rows[0]["temperature"] == 15.1 and wx_rows[0]["time"].tzinfo is not None
    assert air_rows[0]["pm25"] == 74.7 and abs(air_rows[0]["aqi"] - aqi_from_pm25(74.7)) < 0.11

def test_history_backfill_requires_tiger_store(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from services.history import backfill_history
    try:
        backfill_history(STORE, city_id="in1269743", days=2)
        raise AssertionError("expected ValueError on local fallback store")
    except ValueError as e:
        assert "Tiger" in str(e)

# ---------------------------------------------------------------- GTFS-Realtime parsing
def test_gtfs_rt_parse_vehicle_positions():
    from google.transit import gtfs_realtime_pb2 as g
    from services.gtfs_rt import parse_vehicle_positions, RT_FEEDS
    fm = g.FeedMessage()
    fm.header.gtfs_realtime_version = "2.0"
    fm.header.timestamp = 1797300000
    e1 = fm.entity.add(); e1.id = "e1"
    e1.vehicle.trip.route_id = "2227"
    e1.vehicle.vehicle.id = "DL51EV3384"
    e1.vehicle.position.latitude = 28.698; e1.vehicle.position.longitude = 77.1196
    e1.vehicle.position.speed = 8.333  # ~30 km/h
    e1.vehicle.timestamp = 1797300000
    e2 = fm.entity.add(); e2.id = "e2"  # alert-only entity: skipped
    e2.alert.header_text.translation.add().text = "diversion"
    rows, header_ts = parse_vehicle_positions(fm.SerializeToString())
    assert header_ts is not None and len(rows) == 1
    r = rows[0]
    assert r["vehicle_id"] == "DL51EV3384" and r["route_id"] == "2227"
    assert r["speed_kmh"] == 30.0
    assert "delhi" in RT_FEEDS and "bengaluru" in RT_FEEDS

def test_bundled_feeds_expanded_registry():
    for cid in ("delhi", "mumbai", "hyderabad", "chennai", "pune", "kolkata"):
        assert cid in BUNDLED_FEEDS, cid
        assert BUNDLED_FEEDS[cid]["mirror"].endswith(".zip")

# ---------------------------------------------------------------- real-city what-if math
def test_real_whatif_surge_and_closure():
    from services.real_scenario import estimate_real_whatif
    snap = {"city": "in1269743", "city_name": "Indore", "neighborhoods": [
        {"id": "a", "name": "Centre", "lat": 22.72, "lng": 75.86,
         "traffic": {"current_speed_kmh": 25.0, "free_flow_speed_kmh": 50.0}, "air": {"aqi": 120, "pm25_ugm3": 70}},
        {"id": "b", "name": "North cell", "lat": 22.81, "lng": 75.86,
         "traffic": {"current_speed_kmh": 40.0, "free_flow_speed_kmh": 50.0}, "air": {"aqi": 90, "pm25_ugm3": 50}},
    ]}
    out = estimate_real_whatif(snap, "traffic_surge", traffic_increase_pct=30, duration_hours=6)
    # Centre congestion baseline = 1 - 25/50 = 0.5; surge factor 1.3^1.5
    centre = [p for p in out["per_point"] if p["name"] == "Centre"][0]
    assert abs(centre["congestion"] - round(0.5 * 1.3 ** 1.5, 3)) < 0.002
    assert out["summary"]["avg_congestion_delta"] > 0
    assert "Illustrative" in out["label"]
    out2 = estimate_real_whatif(snap, "road_closure", capacity_reduction_pct=80)
    assert out2["parameters"]["closed_point"] == "Centre"  # slowest baseline point
    try:
        estimate_real_whatif({"neighborhoods": [{"name": "X", "lat": 0, "lng": 0, "traffic": None, "air": {}}]})
        raise AssertionError("expected ValueError without TomTom baselines")
    except ValueError:
        pass

# ---------------------------------------------------------------- agent real-history intent
def test_real_history_intent_and_local_unavailable():
    from agents.agent import _plan
    plan = _plan("Summarize the archived real air history (Open-Meteo archive) by place", STORE)
    assert plan["intent"] == "real_history"
    ev, _rows = _evidence("real_history", STORE)
    assert ev["available"] is False and "Tiger" in ev["reason"]

# ---------------------------------------------------------------- road-network assignment
def test_network_scenario_surge_and_closure_reroute():
    from services.road_network import build_graph, run_network_scenario
    # 2x2 street grid: Main St (E-W) + Cross St (N-S), junctions shared
    roads = {"roads": [
        {"name": "Main St", "highway_type": "primary",
         "points": [[22.7200, 75.8550], [22.7200, 75.8600], [22.7200, 75.8650]]},
        {"name": "Cross St", "highway_type": "secondary",
         "points": [[22.7150, 75.8600], [22.7200, 75.8600], [22.7250, 75.8600]]},
        {"name": "Back St", "highway_type": "secondary",
         "points": [[22.7150, 75.8550], [22.7150, 75.8600], [22.7150, 75.8650]]},
        {"name": "Front St", "highway_type": "secondary",
         "points": [[22.7250, 75.8550], [22.7250, 75.8600], [22.7250, 75.8650]]},
        {"name": "West Link", "highway_type": "tertiary",
         "points": [[22.7150, 75.8550], [22.7200, 75.8550], [22.7250, 75.8550]]},
        {"name": "East Link", "highway_type": "tertiary",
         "points": [[22.7150, 75.8650], [22.7200, 75.8650], [22.7250, 75.8650]]},
    ]}
    g = build_graph(roads)
    assert len(g["edges"]) >= 8 and len(g["nodes"]) >= 6
    snap = {"city": "indore", "city_name": "Indore",
            "neighborhoods": [
                {"name": "West", "lat": 22.7200, "lng": 75.8550},
                {"name": "East", "lat": 22.7200, "lng": 75.8650},
                {"name": "South", "lat": 22.7150, "lng": 75.8600},
                {"name": "North", "lat": 22.7250, "lng": 75.8600}],
            "traffic_summary": {"mean_current_speed_kmh": 24.0, "mean_free_flow_speed_kmh": 40.0}}
    out = run_network_scenario(snap, roads, scenario_type="traffic_surge", traffic_increase_pct=50)
    assert out["baseline"]["vehicle_hours"] > 0
    assert out["scenario"]["vehicle_hours"] > out["baseline"]["vehicle_hours"]
    out2 = run_network_scenario(snap, roads, scenario_type="road_closure", road_name="Main St")
    assert out2["parameters"]["closed_road"] == "Main St"
    rows = {r["road"]: r for r in out2["top_affected_roads"]}
    assert rows["Main St"]["flow_after"] == 0
    assert any(r["flow_after"] > r["flow_before"] for r in rows.values() if r["road"] != "Main St")
    try:
        run_network_scenario(snap, roads, scenario_type="road_closure", road_name="Nowhere Rd")
        raise AssertionError("expected ValueError for unknown road")
    except ValueError:
        pass
    # auto-close must pick a NAMED road, never an unnamed segment
    roads2 = {"roads": roads["roads"] + [
        {"name": None, "highway_type": "tertiary",
         "points": [[22.7150, 75.8575], [22.7150, 75.8625]]}]}
    out3 = run_network_scenario(snap, roads2, scenario_type="road_closure")
    assert out3["parameters"]["closed_road"] and not out3["parameters"]["closed_road"].startswith("unnamed")

# ---------------------------------------------------------------- purpleair (env-gated)
def test_purpleair_parser_and_no_key(monkeypatch):
    from services.purpleair import parse_sensors, purpleair_nearby
    payload = {"data": [
        {"sensor_index": 1, "name": "near", "latitude": 22.7210, "longitude": 75.8560,
         "pm2.5_atm": 42.0, "temperature": 25, "humidity": 40, "last_seen": "2026-12-15T00:00:00Z"},
        {"sensor_index": 2, "name": "far", "latitude": 23.5, "longitude": 76.5, "pm2.5": 9.0},
        {"sensor_index": 3, "name": "broken"},
    ]}
    out = parse_sensors(payload, 22.72, 75.856, 25)
    assert out["available"] is True and out["sensors_found"] == 1
    assert out["mean_pm25_ugm3"] == 42.0
    monkeypatch.delenv("PURPLEAIR_API_KEY", raising=False)
    out2 = purpleair_nearby(22.72, 75.856, 25)
    assert out2["available"] is False and "PURPLEAIR_API_KEY" in out2["reason"]

# ---------------------------------------------------------------- traffic recorder rows
def test_traffic_recorder_rows_skip_unmeasured():
    from services.traffic_recorder import build_sample_rows
    snap = {"city": "indore", "fetched_at": "2026-12-15T05:00:00Z",
            "neighborhoods": [
                {"name": "A", "lat": 1.0, "lng": 2.0,
                 "traffic": {"current_speed_kmh": 20.0, "free_flow_speed_kmh": 40.0,
                             "travel_time_ratio": 2.0, "road_closure": False}},
                {"name": "B", "lat": 3.0, "lng": 4.0, "traffic": None}]}
    rows = build_sample_rows(snap)
    assert len(rows) == 1 and rows[0]["point_name"] == "A"
    assert rows[0]["travel_time_ratio"] == 2.0
