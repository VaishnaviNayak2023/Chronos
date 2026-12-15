"""First-order what-if estimates on REAL snapshot baselines.

The Scenario Lab engine (simulation/scenarios.py) is wired to the simulated
city's road topology, so it cannot honestly run on a real place. This module
applies the *same published formulas* (congestion' = baseline * factor^1.5,
speed' = speed * (cong'/cong)^-0.45, AQI traffic-share 0.62+0.38*factor)
to measured snapshot baselines instead: TomTom current/free-flow speeds
per point (congestion proxy = 1 - current/free-flow) and Open-Meteo air.

Stated limits (also in every response): baseline held flat at current
measured values over the horizon; no road-network assignment/diversion
simulation for real cities (closure diversion is a simple neighbour share);
grid points are modelled cells. Output is labelled an illustrative
first-order estimate, exactly like the simulation Scenario Lab.
"""
from __future__ import annotations
import math
from simulation.engine import aqi_from_pm25

REAL_SCENARIO_TYPES = ("traffic_surge", "road_closure", "heavy_rainfall", "combined_crisis")
LABEL = ("Illustrative first-order estimate from current measured baselines — "
         "not a validated forecast and not a road-network assignment model.")


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _haversine_km(a_lat, a_lng, b_lat, b_lng):
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def estimate_real_whatif(snapshot: dict, scenario_type: str = "traffic_surge",
                         traffic_increase_pct: float = 30, capacity_reduction_pct: float = 80,
                         rainfall_mm_h: float = 12, point: str | None = None,
                         duration_hours: int = 12) -> dict:
    if scenario_type not in REAL_SCENARIO_TYPES:
        raise ValueError(f"unknown scenario_type '{scenario_type}'; valid: {list(REAL_SCENARIO_TYPES)}")
    pts = []
    for row in snapshot.get("neighborhoods", []):
        t = row.get("traffic") or {}
        cur, ff = t.get("current_speed_kmh"), t.get("free_flow_speed_kmh")
        if cur is None or not ff:
            continue
        cong0 = _clamp(1 - cur / ff, 0.01, 0.99)
        air = row.get("air") or {}
        aqi0 = air.get("aqi")
        if aqi0 is None and air.get("pm25_ugm3") is not None:
            aqi0 = aqi_from_pm25(air["pm25_ugm3"])
        pts.append({"name": row["name"], "lat": row["lat"], "lng": row["lng"],
                    "cong0": cong0, "speed0": float(cur), "aqi0": float(aqi0) if aqi0 is not None else None})
    if not pts:
        raise ValueError("real what-if needs per-point TomTom traffic (set TOMTOM_API_KEY) — "
                         "no sampled point reported speeds in this snapshot")
    hours = max(1, min(int(duration_hours or 12), 72))
    surge_f = 1 + float(traffic_increase_pct or 0) / 100.0
    rain = float(rainfall_mm_h or 0) if scenario_type in ("heavy_rainfall", "combined_crisis") else 0.0
    factors = {p["name"]: 1.0 for p in pts}
    target = None
    if scenario_type in ("traffic_surge", "combined_crisis"):
        for p in pts:
            factors[p["name"]] *= surge_f
    if scenario_type in ("road_closure", "combined_crisis"):
        if point:
            match = [p for p in pts if point.lower() == p["name"].lower()] or \
                    [p for p in pts if point.lower() in p["name"].lower()]
            if not match:
                raise ValueError(f"point '{point}' not in snapshot; sampled points: {[p['name'] for p in pts]}")
            target = match[0]
        else:
            target = max(pts, key=lambda p: p["cong0"])
        red = _clamp(float(capacity_reduction_pct or 80) / 100.0, 0.05, 0.95)
        factors[target["name"]] *= 1.0 / max(0.05, 1 - red)
        neighbours = sorted((p for p in pts if p is not target),
                            key=lambda p: _haversine_km(target["lat"], target["lng"], p["lat"], p["lng"]))[:3]
        if neighbours:
            lost = factors[target["name"]] - 1.0
            for nb in neighbours:
                factors[nb["name"]] *= 1 + lost * 0.40 / len(neighbours)
    if rain:
        rf = 1 + min(0.5, rain * 0.02)
        for p in pts:
            factors[p["name"]] *= rf

    per_point = []
    for p in pts:
        f = factors[p["name"]]
        cong1 = _clamp(p["cong0"] * (f ** 1.5), 0.01, 0.99) if f != 1 else p["cong0"]
        speed1 = p["speed0"] * ((cong1 / max(p["cong0"], 0.01)) ** -0.45) if p["cong0"] > 0 else p["speed0"]
        if rain:
            speed1 *= 1 - min(0.45, rain * 0.018)
        aqi1 = None
        if p["aqi0"] is not None:
            aqi1 = _clamp(p["aqi0"] * (0.62 + 0.38 * f), 5, 480)
            if rain:
                aqi1 *= 1 - min(0.18, rain * 0.006)
        per_point.append({**p, "factor": round(f, 3),
                          "congestion": round(cong1, 3), "speed_kmh": round(speed1, 1),
                          "aqi": (round(aqi1, 1) if aqi1 is not None else None)})
    def _avg(key, src):
        vals = [r[key] for r in src if r.get(key) is not None]
        return round(sum(vals) / len(vals), 3) if vals else None
    scen_cong = _avg("congestion", per_point)
    base_cong = _avg("cong0", pts)
    scen_spd = _avg("speed_kmh", per_point)
    base_spd = _avg("speed0", pts)
    scen_aqi = _avg("aqi", per_point)
    base_aqi = _avg("aqi0", pts)
    series = [{"hour_offset": h, "baseline_congestion": base_cong, "scenario_congestion": scen_cong,
               "baseline_speed_kmh": base_spd, "scenario_speed_kmh": scen_spd,
               "baseline_aqi": base_aqi, "scenario_aqi": scen_aqi} for h in range(hours)]
    assumptions = (
        "Same transparent formulas as the simulation Scenario Lab (congestion exponent 1.5, "
        "speed exponent -0.45, AQI traffic-share 0.38), applied to measured baselines: "
        "TomTom current/free-flow speeds (congestion proxy = 1 - current/free-flow) and "
        "Open-Meteo AQI at snapshot time. Baseline held flat over the horizon. "
        + ("Closure diversion: 40% of displaced demand shared by the 3 nearest sampled points. "
           if target is not None else "")
        + ("Rainfall: speed/congestion/AQI penalties per the documented rainfall assumptions. "
           if rain else "")
        + "No road-network assignment model exists for real cities in CHRONOS yet.")
    return {
        "city": snapshot.get("city"), "city_name": snapshot.get("city_name"),
        "scenario_type": scenario_type,
        "parameters": {"traffic_increase_pct": traffic_increase_pct,
                       "capacity_reduction_pct": capacity_reduction_pct,
                       "rainfall_mm_h": rainfall_mm_h, "duration_hours": hours,
                       "closed_point": target["name"] if target else None},
        "baseline_source": "live snapshot: tomtom-traffic speeds + open-meteo air (measured/modelled, labelled in snapshot)",
        "points_reporting": len(pts),
        "per_point": per_point,
        "summary": {"avg_congestion": base_cong, "avg_congestion_scenario": scen_cong,
                    "avg_congestion_delta": (round(scen_cong - base_cong, 3) if scen_cong is not None and base_cong is not None else None),
                    "avg_speed_kmh": base_spd, "avg_speed_scenario_kmh": scen_spd,
                    "avg_aqi": base_aqi, "avg_aqi_scenario": scen_aqi},
        "series": series, "assumptions": assumptions, "label": LABEL,
    }
