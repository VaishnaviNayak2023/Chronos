"""Smoke test for a running CHRONOS backend.

Usage: python scripts/testing/smoke.py
Exits non-zero on the first failing check.
"""
import json, os, sys, urllib.request

BASE = os.environ.get("CHRONOS_API", "http://localhost:8000")

def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.load(r)

def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

checks = []
def check(name, ok, detail=""):
    checks.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        sys.exit(1)

s = get("/api/status")
check("status.mode present", bool(s.get("mode")), s.get("mode"))
check("dataset rows > 10000", s["dataset"]["total_rows"] > 10000, str(s["dataset"]["total_rows"]))
k = get("/api/kpis?range=24h")
check("kpis congestion in [0,1]", 0 <= k["avg_congestion"] <= 1, str(k["avg_congestion"]))
ms = get("/api/map-state?mode=traffic")
check("map-state has roads+sensors", len(ms["roads"]) >= 10 and len(ms["sensors"]) >= 40)
tm = get("/api/time-machine/meta")
check("time-machine >= 700 hours", tm["total_hours"] >= 700, str(tm["total_hours"]))
ai = post("/api/ai/ask", {"question": "Which neighborhood has the highest congestion right now?"})
check("ai intent=congestion_rank", ai.get("intent") == "congestion_rank", ai.get("intent", ""))
check("ai sql valid", ai.get("sql_valid") is True)
ai2 = post("/api/ai/ask", {"question": "Simulate closing Central Avenue for 2 hours"})
check("ai scenario routed to engine", ai2.get("intent") == "scenario" and bool(ai2.get("scenario")))
sc = post("/api/scenarios/run", {"scenario_type": "heavy_rainfall", "rainfall_mm_h": 14, "duration_hours": 6, "neighborhood_ids": ["riverbend"]})
check("scenario summary", "peak_congestion_delta" in sc["summary"] and len(sc["series"]) == 6)
an = get("/api/anomalies")
check("anomalies list", isinstance(an, list))
rep = get("/api/reports/daily")
check("report summary", bool(rep.get("summary")))
crisis = post("/api/demo/crisis", {})
check("crisis demo", crisis.get("ok") is True and len(crisis["affected_neighborhoods"]) == 3)
print(f"\nALL {len(checks)} SMOKE CHECKS PASSED")
