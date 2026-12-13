"""Transparent anomaly detection: same-hour-of-day historical baseline (7d+),
rolling mean/std, z-score thresholds. A deviation is flagged, not declared an
emergency; severity scales with z-score."""
from __future__ import annotations
import math
from datetime import timedelta

def _stats(vals):
    if len(vals) < 6:
        return None
    m = sum(vals) / len(vals)
    var = sum((v - m) ** 2 for v in vals) / len(vals)
    sd = math.sqrt(var)
    return m, sd

def _severity(z: float) -> str:
    az = abs(z)
    return "critical" if az >= 4 else "high" if az >= 3 else "medium" if az >= 2.5 else "low"

def detect_anomalies(store, hours_back: int = 72, z_threshold: float = 2.5) -> list[dict]:
    out: list[dict] = []
    end = store.now
    start = end - timedelta(hours=hours_back)

    def check(series: list[tuple], metric: str, sensor_id, neighborhood_id, unit=""):
        # series: [(time, value)] sorted
        by_hour = {}
        vals = [(t, v) for t, v in series if v is not None]
        for t, v in vals:
            by_hour.setdefault(t.hour, []).append(v)
        for t, v in vals:
            if not (start < t <= end):
                continue
            baseline = [x for x in by_hour.get(t.hour, []) if x != v]
            st = _stats(baseline)
            if not st:
                continue
            m, sd = st
            if sd <= 1e-9:
                continue
            z = (v - m) / sd
            if abs(z) >= z_threshold:
                out.append({
                    "id": f"anom_{metric}_{sensor_id or neighborhood_id}_{int(t.timestamp())}",
                    "sensor_id": sensor_id, "neighborhood_id": neighborhood_id,
                    "metric_type": metric, "observed_value": round(v, 2),
                    "expected_low": round(m - 2 * sd, 2), "expected_high": round(m + 2 * sd, 2),
                    "baseline_mean": round(m, 2), "z_score": round(z, 2),
                    "severity": _severity(z), "detected_at": t.isoformat(),
                    "status": "open", "unit": unit,
                    "explanation": f"{metric} observed {v:.2f}{unit} vs same-hour baseline {m:.2f} ± {sd:.2f} (z={z:.2f}).",
                })

    # traffic congestion per road
    from collections import defaultdict
    by_road = defaultdict(list)
    for r in store.tables["traffic"]:
        by_road[r["road_id"]].append((r["time"], r["congestion_index"]))
    for road_id, s in by_road.items():
        nbr = next((x["neighborhood_id"] for x in store.tables["traffic"] if x["road_id"] == road_id), None)
        check(sorted(s), "congestion_index", f"traf_{road_id}", nbr, "")
    by_nbr_air = defaultdict(list); by_nbr_en = defaultdict(list); by_nbr_wl = defaultdict(list)
    for r in store.tables["air"]:
        by_nbr_air[r["neighborhood_id"]].append((r["time"], r["aqi"]))
    for r in store.tables["energy"]:
        by_nbr_en[r["neighborhood_id"]].append((r["time"], r["consumption_kwh"]))
    for r in store.tables["water"]:
        by_nbr_wl[r["neighborhood_id"]].append((r["time"], r["flood_risk"]))
    for nid, s in by_nbr_air.items():
        check(sorted(s), "aqi", f"air_{nid}", nid, "")
    for nid, s in by_nbr_en.items():
        check(sorted(s), "consumption_kwh", f"en_{nid}", nid, " kWh")
    for nid, s in by_nbr_wl.items():
        check(sorted(s), "flood_risk", f"wl_{nid}", nid, "")
    by_route_delay = defaultdict(list)
    for r in store.tables["transit"]:
        by_route_delay[r["route_id"]].append((r["time"], r["delay_minutes"]))
    for route, s in by_route_delay.items():
        check(sorted(s), "delay_minutes", route, None, " min")

    # offline sensors as (separate, explicit) events
    for s in store.sensors:
        if s["status"] != "active":
            out.append({"id": f"anom_offline_{s['id']}", "sensor_id": s["id"],
                        "neighborhood_id": s["neighborhood_id"], "metric_type": "sensor_offline",
                        "observed_value": 0, "expected_low": None, "expected_high": None,
                        "z_score": None, "severity": "low", "detected_at": end.isoformat(),
                        "status": "open", "unit": "",
                        "explanation": f"Sensor {s['sensor_name']} reports status '{s['status']}'."})
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    out.sort(key=lambda a: (order.get(a["severity"], 9), a["detected_at"]))
    return out[:80]
