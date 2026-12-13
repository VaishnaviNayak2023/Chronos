"""Manual ingestion helper: advance the live simulation by N hours.

Usage: python scripts/ingestion/tick.py [hours] [profile]
Requires the backend running on http://localhost:8000 (override with CHRONOS_API env).
"""
import os, sys, json, urllib.request

BASE = os.environ.get("CHRONOS_API", "http://localhost:8000")
hours = int(sys.argv[1]) if len(sys.argv) > 1 else 1
profile = sys.argv[2] if len(sys.argv) > 2 else None

body = json.dumps({"profile": profile} if profile else {}).encode()
for i in range(hours):
    req = urllib.request.Request(f"{BASE}/api/ingest/tick", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    print(f"tick {i+1}/{hours}: sim_time={d['time']} profile={d['profile']} rows_added={d['rows_added']}")
print("done")
