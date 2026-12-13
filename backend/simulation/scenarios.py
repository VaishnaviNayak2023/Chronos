"""Deterministic, explainable Scenario Lab engine (chronos-sim-v1).

No LLM invents numbers here. Baseline = same-hour-of-day averages from the
persisted dataset (previous 14 days). Scenario effects are explicit
multiplicative/additive assumptions documented in docs/simulation-models.md;
outputs are labelled illustrative estimates with widening uncertainty bands.

Congestion model: congestion' = clamp(baseline * factor^1.5) where factor is
the demand/capacity ratio change. Speed follows speed' = speed * (cong'/cong)^-0.45.
AQI follows an emission-proxy: traffic-related share scales with demand.
Flood risk is an indicator from rainfall x low-lying factor — not hydraulics.
"""
from __future__ import annotations
import math, uuid
from datetime import timedelta

from simulation.city import NBR, ROAD, ROADS

MODEL_VERSION = "chronos-sim-v1"

def _clamp(v, lo, hi):
    return max(lo, min(hi, v))

def _baseline_profile(store, field_table, field, neighborhood_id=None, road_id=None, days=14):
    """hour-of-day -> average value from the last `days` in the dataset."""
    end = store.now
    start = end - timedelta(days=days)
    buckets: dict[int, list[float]] = {}
    for r in store.tables[field_table]:
        if not (start < r["time"] <= end):
            continue
        if neighborhood_id and r.get("neighborhood_id") != neighborhood_id:
            continue
        if road_id and r.get("road_id") != road_id:
            continue
        if r.get(field) is None:
            continue
        buckets.setdefault(r["time"].hour, []).append(float(r[field]))
    return {h: (sum(v) / len(v) if v else 0.0) for h, v in buckets.items()}

SCENARIO_TYPES = {
    "road_closure": "Road Closure",
    "traffic_surge": "Traffic Surge",
    "heavy_rainfall": "Heavy Rainfall",
    "transit_expansion": "Public Transport Expansion",
    "energy_surge": "Energy Demand Surge",
    "combined_crisis": "Combined Crisis",
}

ASSUMPTIONS = {
    "road_closure": "Closed road loses the specified share of capacity; 40% of displaced demand redistributes to roads sharing its endpoint neighborhoods, the rest is suppressed. Emissions proxy scales with vehicle-km on affected roads.",
    "traffic_surge": "Demand in the affected zone scales by (1+pct) for the duration. Congestion responds with exponent 1.5 (BPR-inspired), speed with exponent -0.45.",
    "heavy_rainfall": "Rainfall reduces speeds (up to -45% at extreme intensity) and raises congestion; flood-risk indicator = f(cumulative rain, low-lying factor). Not a hydraulic model.",
    "transit_expansion": "Higher frequency shifts up to 30% of the frequency increase from road demand on served corridors; transit occupancy rises sub-linearly.",
    "energy_surge": "Demand scales by (1+pct) in affected neighborhoods; renewable generation held at baseline (weather unchanged).",
    "combined_crisis": "Road closure + heavy rainfall + traffic surge + energy increase composed multiplicatively; interactions compound congestion beyond the sum of parts.",
}

def run_scenario(store, params: dict) -> dict:
    stype = params.get("scenario_type") or params.get("type") or "traffic_surge"
    if stype not in SCENARIO_TYPES:
        raise ValueError(f"unknown scenario_type '{stype}'; valid: {sorted(SCENARIO_TYPES)}")
    if params.get("road_id") and params["road_id"] not in ROAD:
        raise ValueError(f"unknown road_id '{params['road_id']}'; valid: {sorted(ROAD)}")
    name = params.get("scenario_name") or f"{SCENARIO_TYPES.get(stype, stype)} — {params.get('label','run')}"
    hours = int(params.get("duration_hours", 12))
    start_offset = int(params.get("start_offset_hours", 0))
    sim_start = (store.now + timedelta(hours=start_offset)).replace(minute=0, second=0, microsecond=0)
    affected_nbrs = params.get("neighborhood_ids") or ([params["neighborhood_id"]] if params.get("neighborhood_id") else None)
    if affected_nbrs is None:
        if stype in ("road_closure", "combined_crisis") and params.get("road_id") in ROAD:
            affected_nbrs = list(ROAD[params["road_id"]]["neighbors"])
        else:
            affected_nbrs = list(NBR.keys())
    if isinstance(affected_nbrs, str):
        affected_nbrs = [affected_nbrs]

    # compose effect spec
    effects = {
        "traffic_factor_zone": {},   # nbr -> demand factor
        "capacity_reduction": {},    # road_id -> fraction removed
        "rain_mm_h": 0.0,
        "transit_freq_pct": 0.0,
        "transit_routes": [],
        "energy_factor": {},
        "divert_share": 0.40,
    }
    components = [stype]
    if stype == "road_closure":
        effects["capacity_reduction"][params.get("road_id", "central_ave")] = float(params.get("capacity_reduction_pct", 80)) / 100.0
    elif stype == "traffic_surge":
        f = 1 + float(params.get("traffic_increase_pct", 30)) / 100.0
        for n in affected_nbrs:
            effects["traffic_factor_zone"][n] = f
    elif stype == "heavy_rainfall":
        effects["rain_mm_h"] = float(params.get("rainfall_mm_h", 12))
    elif stype == "transit_expansion":
        effects["transit_freq_pct"] = float(params.get("frequency_increase_pct", 20))
        effects["transit_routes"] = params.get("route_ids") or ["bus_1", "bus_2", "tram_1"]
    elif stype == "energy_surge":
        f = 1 + float(params.get("demand_increase_pct", 25)) / 100.0
        for n in affected_nbrs:
            effects["energy_factor"][n] = f
    elif stype == "combined_crisis":
        components = ["road_closure", "heavy_rainfall", "traffic_surge", "energy_surge"]
        effects["capacity_reduction"][params.get("road_id", "central_ave")] = float(params.get("capacity_reduction_pct", 60)) / 100.0
        effects["rain_mm_h"] = float(params.get("rainfall_mm_h", 14))
        tf = 1 + float(params.get("traffic_increase_pct", 35)) / 100.0
        ef = 1 + float(params.get("demand_increase_pct", 20)) / 100.0
        for n in affected_nbrs:
            effects["traffic_factor_zone"][n] = tf
            effects["energy_factor"][n] = ef

    # baselines
    cong_road = {r["id"]: _baseline_profile(store, "traffic", "congestion_index", road_id=r["id"]) for r in ROADS}
    spd_road = {r["id"]: _baseline_profile(store, "traffic", "average_speed", road_id=r["id"]) for r in ROADS}
    aqi_nbr = {n: _baseline_profile(store, "air", "aqi", neighborhood_id=n) for n in NBR}
    en_nbr = {n: _baseline_profile(store, "energy", "consumption_kwh", neighborhood_id=n) for n in NBR}
    delay_base = _baseline_profile(store, "transit", "delay_minutes")

    # diversion targets for closures
    divert_targets: dict[str, float] = {}
    for rid, red in effects["capacity_reduction"].items():
        road = ROAD.get(rid)
        if not road:
            continue
        demand_lost = road["capacity"] * red
        alts = [r for r in ROADS if r["id"] != rid and set(r["neighbors"]) & set(road["neighbors"])]
        for a in alts:
            divert_targets[a["id"]] = divert_targets.get(a["id"], 0.0) + demand_lost * effects["divert_share"] / max(1, len(alts)) / a["capacity"]

    results, series = [], []
    rain_cum = 0.0
    for i in range(hours):
        t = sim_start + timedelta(hours=i)
        hod = t.hour
        active = 0 <= (i - start_offset) < hours  # effect window == whole horizon once started
        rain = effects["rain_mm_h"] if active else 0.0
        rain_cum = rain_cum * 0.82 + rain
        hour_rows = {"time": t.isoformat(), "baseline": {}, "scenario": {}}
        agg = {"congestion": [], "speed": [], "aqi": [], "energy": [], "flood": [], "delay": []}
        agg_b = {"congestion": [], "speed": [], "aqi": [], "energy": [], "flood": [], "delay": []}
        for r in ROADS:
            nbr = r["neighborhood_id"]
            base_c = cong_road[r["id"]].get(hod, 0.3)
            base_s = spd_road[r["id"]].get(hod, 35.0)
            factor = 1.0
            if active:
                factor *= effects["traffic_factor_zone"].get(nbr, 1.0)
                # long roads count for both endpoint neighborhoods (half weight)
                for other in r["neighbors"]:
                    if other != nbr:
                        factor *= 1 + (effects["traffic_factor_zone"].get(other, 1.0) - 1) * 0.35
                if r["id"] in effects["capacity_reduction"]:
                    red = effects["capacity_reduction"][r["id"]]
                    factor *= 1.0 / max(0.05, 1 - red)
                factor *= 1 + divert_targets.get(r["id"], 0.0)
                if effects["transit_freq_pct"] and (r["neighborhood_id"] in affected_nbrs or set(r["neighbors"]) & set(affected_nbrs)):
                    factor *= 1 - min(0.3, effects["transit_freq_pct"] / 100.0 * 0.35)
                if rain:
                    factor *= 1 + min(0.5, rain * 0.02)
            new_c = _clamp(base_c * (factor ** 1.5), 0.01, 0.99) if factor != 1 else base_c
            new_s = base_s * ((new_c / max(base_c, 0.01)) ** -0.45) if base_c > 0 else base_s
            if rain:
                new_s *= 1 - min(0.45, rain * 0.018)
            results.append({"time": t.isoformat(), "road_id": r["id"], "neighborhood_id": nbr,
                            "predicted_traffic": round(r["capacity"] * factor * max(base_c, 0.15), 0),
                            "predicted_congestion": round(new_c, 3), "predicted_speed": round(new_s, 1),
                            "baseline_congestion": round(base_c, 3), "baseline_speed": round(base_s, 1)})
            agg["congestion"].append(new_c); agg_b["congestion"].append(base_c)
            agg["speed"].append(new_s); agg_b["speed"].append(base_s)
        for nid, n in NBR.items():
            base_aqi = aqi_nbr[nid].get(hod, 80.0)
            base_en = en_nbr[nid].get(hod, 1000.0)
            nbr_factor = effects["traffic_factor_zone"].get(nid, 1.0)
            if active and nid in effects["capacity_reduction"].values():
                pass
            closed_touch = any(rid in ROAD and nid in ROAD[rid]["neighbors"] for rid in effects["capacity_reduction"])
            traffic_share_new = nbr_factor * (1.25 if closed_touch and active else 1.0)
            new_aqi = _clamp(base_aqi * (0.62 + 0.38 * traffic_share_new), 5, 480) if active else base_aqi
            if rain and active:
                new_aqi *= 1 - min(0.18, rain * 0.006)
            ef = effects["energy_factor"].get(nid, 1.0) if active else 1.0
            new_en = base_en * ef
            flood = _clamp((rain_cum * 0.02) * n["risk_profile"]["flood"] * (1.6 if nid in affected_nbrs else 1.0), 0, 1)
            delay = delay_base.get(hod, 4.0) * (1 + (nbr_factor - 1) * 0.6 + (rain * 0.04 if active else 0))
            if active and effects["transit_freq_pct"]:
                delay *= 1 - min(0.35, effects["transit_freq_pct"] / 100.0 * 0.5)
            width = 0.08 + i * 0.012
            results.append({"time": t.isoformat(), "neighborhood_id": nid, "road_id": None,
                            "predicted_aqi": round(new_aqi, 1), "baseline_aqi": round(base_aqi, 1),
                            "predicted_energy_demand": round(new_en, 0), "baseline_energy_demand": round(base_en, 0),
                            "predicted_flood_risk": round(flood, 3),
                            "predicted_delay_minutes": round(delay, 1),
                            "confidence_lower": round(new_aqi * (1 - width), 1) if new_aqi else None,
                            "confidence_upper": round(new_aqi * (1 + width), 1) if new_aqi else None})
            agg["aqi"].append(new_aqi); agg_b["aqi"].append(base_aqi)
            agg["energy"].append(new_en); agg_b["energy"].append(base_en)
            agg["flood"].append(flood); agg["delay"].append(delay); agg_b["delay"].append(delay_base.get(hod, 4.0))
        def mean(v):
            return round(sum(v) / len(v), 3) if v else 0
        row = {"time": t.isoformat(),
               "baseline_congestion": mean(agg_b["congestion"]), "scenario_congestion": mean(agg["congestion"]),
               "baseline_speed": mean(agg_b["speed"]), "scenario_speed": mean(agg["speed"]),
               "baseline_aqi": mean(agg_b["aqi"]), "scenario_aqi": mean(agg["aqi"]),
               "baseline_energy": mean(agg_b["energy"]), "scenario_energy": mean(agg["energy"]),
               "scenario_flood_risk": round(max(agg["flood"]) if agg["flood"] else 0, 3),
               "baseline_delay": mean(agg_b["delay"]), "scenario_delay": mean(agg["delay"])}
        series.append(row)

    peak = max(series, key=lambda s: s["scenario_congestion"] - s["baseline_congestion"]) if series else {}
    scenario = {
        "id": f"scn_{uuid.uuid4().hex[:10]}",
        "scenario_name": name, "scenario_type": stype, "components": components,
        "description": params.get("description", ""),
        "parameters": params, "effects": effects,
        "baseline_start": (store.now - timedelta(days=14)).isoformat(), "baseline_end": store.now.isoformat(),
        "simulation_start": sim_start.isoformat(), "simulation_end": (sim_start + timedelta(hours=hours)).isoformat(),
        "status": "completed", "model_version": MODEL_VERSION,
        "created_at": store.now.isoformat(),
        "assumptions": ASSUMPTIONS.get(stype, ""),
        "label": "Illustrative estimate from transparent model assumptions — not a validated forecast.",
        "summary": {
            "peak_congestion_delta": round(peak.get("scenario_congestion", 0) - peak.get("baseline_congestion", 0), 3) if peak else 0,
            "peak_time": peak.get("time"),
            "avg_congestion_delta": round(sum(s["scenario_congestion"] - s["baseline_congestion"] for s in series) / max(1, len(series)), 3),
            "avg_aqi_delta": round(sum(s["scenario_aqi"] - s["baseline_aqi"] for s in series) / max(1, len(series)), 1),
            "avg_speed_delta": round(sum(s["scenario_speed"] - s["baseline_speed"] for s in series) / max(1, len(series)), 1),
            "max_flood_risk": round(max((s["scenario_flood_risk"] for s in series), default=0), 3),
            "affected_neighborhoods": [NBR[n]["name"] for n in affected_nbrs if n in NBR],
            "affected_roads": list(effects["capacity_reduction"].keys()) or [r["id"] for r in ROADS if r["neighborhood_id"] in affected_nbrs][:4],
        },
        "series": series, "results": results,
    }
    store.save_scenario(scenario)
    # best-effort persistence into Tiger Cloud when available
    if getattr(store, "mode", "") == "tiger-cloud-postgres" and getattr(store, "conn", None):
        try:
            cur = store.conn.cursor()
            cur.execute("INSERT INTO simulation_scenarios(id,scenario_name,scenario_type,description,parameters,baseline_start,baseline_end,simulation_start,simulation_end,status,model_version,completed_at) "
                        "VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,'completed',%s,now()) ON CONFLICT (id) DO NOTHING",
                        (scenario["id"], name, stype, scenario["description"], _dumps(params),
                         scenario["baseline_start"], scenario["baseline_end"], scenario["simulation_start"], scenario["simulation_end"], MODEL_VERSION))
            for r in results:
                if r.get("neighborhood_id") and not r.get("road_id"):
                    cur.execute("INSERT INTO simulation_results(scenario_id,time,neighborhood_id,road_id,predicted_traffic,predicted_congestion,predicted_aqi,predicted_energy_demand,predicted_flood_risk,confidence_lower,confidence_upper,model_version) "
                                "VALUES (%s,%s,%s,NULL,NULL,NULL,%s,%s,%s,%s,%s,%s)",
                                (scenario["id"], r["time"], r.get("neighborhood_id"), r.get("predicted_aqi"), r.get("predicted_energy_demand"),
                                 r.get("predicted_flood_risk"), r.get("confidence_lower"), r.get("confidence_upper"), MODEL_VERSION))
            store.conn.commit(); cur.close()
        except Exception:
            try: store.conn.rollback()
            except Exception: pass
    return scenario

def _dumps(obj):
    import json
    return json.dumps(obj)
