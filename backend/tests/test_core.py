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
from services.gtfs import parse_gtfs_zip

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
