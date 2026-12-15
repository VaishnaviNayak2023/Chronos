"""CHRONOS live smoke test — hits a running backend (+ frontend) and reports PASS/FAIL.

Usage:
    python scripts/smoke_test.py [--base http://localhost:8000] [--web http://localhost:3000]
Exit code 0 only if every check passes. Writes: one AI ask (stored investigation),
one small real-history backfill (idempotent archive rows), one what-if estimate (stateless).
"""
import argparse, json, sys, urllib.request, urllib.error

def get(url, timeout=60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read()

def post_json(url, body, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode())

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--web", default="http://localhost:3000")
    ap.add_argument("--skip-snapshot", action="store_true", help="skip the live Open-Meteo snapshot check")
    args = ap.parse_args()
    B, W = args.base.rstrip("/"), args.web.rstrip("/")
    failures = []

    def check(label, fn):
        try:
            detail = fn()
            print(f"PASS  {label}  {detail or ''}")
        except Exception as e:
            failures.append(label)
            print(f"FAIL  {label}  {e}")

    def jget(path, timeout=60):
        s, b = get(B + path, timeout)
        return json.loads(b.decode())

    check("health", lambda: f"mode={jget('/api/health')['mode']}")
    check("status (Tiger+MCP fields)", lambda: f"tiger={jget('/api/status')['tiger_connected']} mcp={jget('/api/status')['mcp']['connected']}")
    check("kpis source", lambda: f"source={jget('/api/kpis?range=24h')['source']}")
    check("map-state", lambda: f"roads={len(jget('/api/map-state')['roads'])}")
    check("series", lambda: f"points={len(jget('/api/series/congestion?range=24h')['points'])}")
    check("anomalies", lambda: f"count={len(jget('/api/anomalies'))}")
    check("scenario types", lambda: f"types={len(jget('/api/scenarios/types'))}")
    check("suggested questions", lambda: f"count={len(jget('/api/ai/suggested-questions'))}")
    check("cities curated", lambda: f"count={len(jget('/api/cities'))}")
    check("cities registry search", lambda: f"indore total={jget('/api/cities?q=indore')['total']}")
    if not args.skip_snapshot:
        check("real snapshot (bengaluru, live)", lambda: f"points={len(jget('/api/real/snapshot?city=bengaluru', 120)['neighborhoods'])}")
    check("real ingested summary", lambda: f"tables={list(jget('/api/real/ingested')['tables'])}")
    check("gtfs bundled feeds (multi-city)", lambda: f"ids={sorted(f['id'] for f in jget('/api/real/gtfs/feeds')['feeds'])}")
    check("gtfs-realtime feeds", lambda: f"ids={sorted(f['id'] for f in jget('/api/real/gtfs/realtime/feeds')['feeds'])}")
    def _history_check():
        _s, bf = post_json(B + "/api/real/history/backfill?city=in1269743&days=7", {}, timeout=180)
        hist = jget("/api/real/history?city=in1269743&days=7", 120)
        assert hist.get("available") and hist["stats"]["hours"] > 0, f"no history points: {hist}"
        return f"inserted_wx={bf['inserted_weather']} hours={hist['stats']['hours']} worst_aqi={hist['stats']['worst_aqi']}"
    check("real history backfill+read (indore 7d)", _history_check)
    def _scenario_check():
        _s, r = post_json(B + "/api/real/scenario?city=bengaluru&scenario_type=traffic_surge&traffic_increase_pct=30&duration_hours=2", {}, timeout=240)
        d = r["summary"]["avg_congestion_delta"]
        assert d is not None and d > 0, f"expected positive congestion delta, got {r['summary']}"
        return f"delta={d} points={r['points_reporting']}"
    check("real what-if surge (bengaluru)", _scenario_check)
    def _purpleair_check():
        r = jget("/api/real/purpleair?city=bengaluru&radius_km=25", 120)
        assert "available" in r, f"unexpected shape: {r}"
        return f"available={r['available']} sensors={r.get('sensors_found')}"
    check("purpleair adapter (env-gated)", _purpleair_check)
    def _traffic_history_check():
        r = jget("/api/real/traffic/history?city=bengaluru&days=7", 120)
        return f"available={r.get('available')} hours={r.get('stats', {}).get('hours')}"
    check("recorded traffic history endpoint", _traffic_history_check)
    check("AI ask", lambda: f"source={post_json(B + '/api/ai/ask', {'question': 'Which neighborhood has the highest congestion right now?'})[1]['execution_source']}")
    check("frontend /overview", lambda: f"HTTP {get(W + '/overview', 30)[0]}")
    check("frontend /real-cities", lambda: f"HTTP {get(W + '/real-cities', 30)[0]}")

    print(f"\n{len(failures)} failure(s)" if failures else "\nALL CHECKS PASSED")
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
