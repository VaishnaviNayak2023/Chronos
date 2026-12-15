"""CHRONOS Intelligence agent.

Workflow: understand question -> plan a read-only analytical query against
the documented schema -> validate (SELECT-only, allowlisted tables, LIMIT)
-> execute via Tiger MCP `db_query` when connected, else via the backend's
read-only Postgres connection, else against the labelled local fallback
store -> produce an evidence-based answer (ANSWER / EVIDENCE /
OBSERVATIONS / RECOMMENDATIONS / CONFIDENCE) plus a SQL inspector payload.

The planner is deterministic; an optional OpenAI-compatible LLM (when
AI_MODEL_API_KEY is set) only rewrites the narrative over already-fetched
evidence — it never invents numbers and never executes SQL itself.
Scenario questions are routed to the deterministic simulation engine.
"""
from __future__ import annotations
import json, logging, math, os, re, uuid
from datetime import timedelta

from agents.sqlguard import validate_sql, ensure_limit
from agents.mcp_client import get_mcp_client
from simulation.city import NBR, ROAD, ROADS, TRANSIT_ROUTES
from simulation.scenarios import run_scenario

log = logging.getLogger("chronos.agent")
ROUTE_NAME = {r[0]: r[1] for r in TRANSIT_ROUTES}

# ---------------------------------------------------------------- utilities
def _avg(rows, k):
    v = [r[k] for r in rows if r.get(k) is not None]
    return round(sum(v) / len(v), 3) if v else 0

def _corr(xs, ys):
    pts = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pts) < 6:
        return 0.0
    mx = sum(p[0] for p in pts) / len(pts); my = sum(p[1] for p in pts) / len(pts)
    num = sum((x - mx) * (y - my) for x, y in pts)
    den = math.sqrt(sum((x - mx) ** 2 for x, y in pts) * sum((y - my) ** 2 for x, y in pts))
    return round(num / den, 3) if den else 0.0

def _slope(xs, ys):
    pts = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pts) < 6:
        return 0.0
    mx = sum(p[0] for p in pts) / len(pts); my = sum(p[1] for p in pts) / len(pts)
    den = sum((x - mx) ** 2 for x, y in pts)
    return round(sum((x - mx) * (y - my) for x, y in pts) / den, 4) if den else 0.0

def _fmt_rows(rows, keys, nd=2):
    out = []
    for r in rows[:12]:
        out.append({k: (round(r[k], nd) if isinstance(r.get(k), float) else r.get(k)) for k in keys})
    return out

# ---------------------------------------------------------------- intents
def _plan(question: str, store) -> dict:
    q = question.lower()
    now = store.now
    def hours_ago(h):
        return (now - timedelta(hours=h)).isoformat()

    # --- scenario requests first (deterministic engine, not SQL daydreaming)
    if re.search(r"\b(simulate|what if|what happens if|scenario)\b", q) or ("clos" in q and "avenue|street|road|expressway|highway|drive|boulevard|link|loop".split("|")[0] in q):
        params: dict = {"scenario_type": "traffic_surge", "label": "AI-requested simulation"}
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", q)
        m_hrs = re.search(r"(\d+(?:\.\d+)?)\s*(hour|hr|h)\b", q)
        road = next((r for r in ROADS if r["road_name"].lower() in q), None)
        nbr = next((n for n in NBR.values() if n["name"].lower() in q), None)
        if "clos" in q:
            params["scenario_type"] = "road_closure"
            params["road_id"] = road["id"] if road else "central_ave"
            params["capacity_reduction_pct"] = float(m_pct.group(1)) if m_pct else 80
        elif "rain" in q:
            params["scenario_type"] = "heavy_rainfall"
            params["rainfall_mm_h"] = float(m_pct.group(1)) if m_pct else 12
        elif "transit" in q or "public transport" in q or "bus" in q:
            params["scenario_type"] = "transit_expansion"
            params["frequency_increase_pct"] = float(m_pct.group(1)) if m_pct else 20
        elif "electric" in q or "energy" in q or "grid" in q:
            params["scenario_type"] = "energy_surge"
            params["demand_increase_pct"] = float(m_pct.group(1)) if m_pct else 25
        else:
            params["traffic_increase_pct"] = float(m_pct.group(1)) if m_pct else 30
        if m_hrs:
            params["duration_hours"] = max(1, int(float(m_hrs.group(1))))
        else:
            params["duration_hours"] = 6 if "clos" in q else 12
        if nbr:
            params["neighborhood_ids"] = [nbr["id"]]
        sql = ("-- Baseline for scenario (same-hour averages, previous 14 days)\n"
               "SELECT time_bucket('1 hour', time) AS hour, AVG(congestion_index) AS avg_congestion,\n"
               "       AVG(average_speed) AS avg_speed\n"
               "FROM traffic_metrics\n"
               f"WHERE time > '{hours_ago(14*24)}' AND time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY 1 DESC LIMIT 200")
        return {"intent": "scenario", "params": params, "sql": sql,
                "tables": ["traffic_metrics", "air_quality_metrics", "energy_metrics", "weather_metrics"]}

    if re.search(r"rain(fall)?", q) and re.search(r"traffic|speed|congestion|vulnerab|flood|after", q):
        sql = ("SELECT w.neighborhood_id, AVG(w.rainfall_mm) AS avg_rain_mm_h,\n"
               "       AVG(t.average_speed) AS avg_speed, AVG(t.congestion_index) AS avg_congestion\n"
               "FROM weather_metrics w JOIN traffic_metrics t\n"
               "  ON time_bucket('1 hour', w.time) = time_bucket('1 hour', t.time)\n"
               "  AND w.neighborhood_id = t.neighborhood_id\n"
               f"WHERE w.time > '{hours_ago(24*7)}' AND w.time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_rain_mm_h DESC LIMIT 8")
        return {"intent": "rain_traffic", "sql": sql, "tables": ["weather_metrics", "traffic_metrics", "water_level_metrics"]}

    if re.search(r"electric|energy|grid|power", q) and re.search(r"why|explain|increas|peak|changed|rose|spike", q):
        sql = ("SELECT time_bucket('1 hour', time) AS hour, SUM(consumption_kwh) AS total_kwh,\n"
               "       AVG(grid_load_percentage) AS avg_grid_load\n"
               "FROM energy_metrics\n"
               f"WHERE time > '{hours_ago(24)}' AND time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY 1 LIMIT 48")
        return {"intent": "energy_why", "sql": sql, "tables": ["energy_metrics", "weather_metrics"]}

    if re.search(r"electric|energy|grid|power", q) and re.search(r"most|highest|which|consum|demand|neighborhood", q):
        sql = ("SELECT neighborhood_id, AVG(avg_consumption_kwh) AS avg_kwh, AVG(avg_grid_load) AS avg_grid_load\n"
               "FROM energy_hourly\n"
               f"WHERE bucket > '{hours_ago(24)}' AND bucket <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_kwh DESC LIMIT 8")
        return {"intent": "energy_rank", "sql": sql, "tables": ["energy_hourly", "energy_metrics"]}

    if re.search(r"electric|energy|grid|power", q):
        sql = ("SELECT time_bucket('1 hour', time) AS hour, SUM(consumption_kwh) AS total_kwh,\n"
               "       AVG(grid_load_percentage) AS avg_grid_load\n"
               "FROM energy_metrics\n"
               f"WHERE time > '{hours_ago(24)}' AND time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY 1 LIMIT 48")
        return {"intent": "energy_why", "sql": sql, "tables": ["energy_metrics", "weather_metrics"]}

    if re.search(r"priorit", q) and re.search(r"road|congestion", q):
        sql = ("SELECT road_id, AVG(avg_congestion) AS avg_congestion, AVG(avg_speed) AS avg_speed,\n"
               "       AVG(avg_vehicle_count) AS avg_vehicles\n"
               "FROM traffic_hourly\n"
               f"WHERE bucket > '{hours_ago(24*7)}' AND bucket <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_congestion DESC LIMIT 16")
        return {"intent": "prioritize_roads", "sql": sql, "tables": ["traffic_hourly", "city_roads"]}

    if re.search(r"rush hour", q) and re.search(r"air|pollut|aqi|pm", q):
        sql = ("SELECT neighborhood_id,\n"
               "       AVG(CASE WHEN EXTRACT(HOUR FROM time) IN (7,8,9,17,18,19) THEN aqi END) AS rush_aqi,\n"
               "       AVG(CASE WHEN EXTRACT(HOUR FROM time) NOT IN (7,8,9,17,18,19) THEN aqi END) AS offpeak_aqi,\n"
               "       AVG(aqi) AS avg_aqi\n"
               "FROM air_quality_metrics\n"
               f"WHERE time > '{hours_ago(24*7)}' AND time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY rush_aqi DESC LIMIT 8")
        return {"intent": "rush_air", "sql": sql, "tables": ["air_hourly"]}

    if re.search(r"northern|southern|north.*south|south.*north", q) and re.search(r"air|aqi|pollut|compar", q):
        sql = ("SELECT CASE WHEN n.center_latitude >= 12.99 THEN 'North' ELSE 'South' END AS region,\n"
               "       AVG(a.aqi) AS avg_aqi, AVG(a.pm25) AS avg_pm25, AVG(a.no2) AS avg_no2\n"
               "FROM air_quality_metrics a JOIN neighborhoods n ON n.id = a.neighborhood_id\n"
               f"WHERE a.time > '{hours_ago(24)}' AND a.time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY 1 LIMIT 2")
        return {"intent": "compare_regions", "sql": sql, "tables": ["air_quality_metrics", "neighborhoods"]}

    if re.search(r"transit|bus|tram", q) and re.search(r"delay|late|worst|route", q):
        sql = ("SELECT route_id, AVG(avg_delay_minutes) AS avg_delay_min, AVG(avg_occupancy) AS avg_occupancy,\n"
               "       AVG(avg_speed_kmh) AS avg_speed\n"
               "FROM transit_hourly\n"
               f"WHERE bucket > '{hours_ago(24)}' AND bucket <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_delay_min DESC LIMIT 6")
        return {"intent": "transit_delays", "sql": sql, "tables": ["transit_hourly", "transit_metrics"]}

    if re.search(r"(together|simultaneously|both).*(increas|rising)|multiple.*risk|congestion and pollution", q) or \
       re.search(r"increasing together", q):
        sql = ("SELECT neighborhood_id, time_bucket('1 day', time) AS day,\n"
               "       AVG(aqi) AS avg_aqi\nFROM air_quality_metrics GROUP BY 1,2 ORDER BY 1,2 LIMIT 200")
        return {"intent": "co_rising", "sql": sql, "tables": ["traffic_hourly", "air_hourly"]}

    if re.search(r"archive|backfill|real[- ]city|real[- ]world", q):
        sql = ("SELECT a.neighborhood_id, n.name, count(*) AS hours,\n"
               "       round(avg(a.pm25), 1) AS avg_pm25, max(a.aqi) AS worst_aqi,\n"
               "       round(avg(w.temperature), 1) AS avg_temp_c,\n"
               "       min(w.temperature) AS min_temp_c, max(w.temperature) AS max_temp_c\n"
               "FROM air_quality_metrics a\n"
               "JOIN weather_metrics w ON w.time = a.time AND w.neighborhood_id = a.neighborhood_id\n"
               "JOIN neighborhoods n ON n.id = a.neighborhood_id\n"
               "WHERE a.source = 'open-meteo-archive'\n"
               "GROUP BY 1, 2 ORDER BY worst_aqi DESC LIMIT 20")
        return {"intent": "real_history", "sql": sql,
                "tables": ["air_quality_metrics", "weather_metrics", "neighborhoods"]}

    if re.search(r"compar|versus|vs\.?|last (week|month)|yesterday|seven days|same day", q):
        sql = ("SELECT time_bucket('1 day', time) AS day, AVG(congestion_index) AS avg_congestion\n"
               "FROM traffic_metrics\n"
               f"WHERE time > '{hours_ago(24*30)}' AND time <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY 1 LIMIT 31")
        return {"intent": "period_compare", "sql": sql,
                "tables": ["traffic_metrics", "air_quality_metrics", "energy_metrics", "transit_metrics"]}

    if re.search(r"air|aqi|pollut|pm2|pm10|no2", q):
        sql = ("SELECT neighborhood_id, AVG(avg_aqi) AS avg_aqi, AVG(avg_pm25) AS avg_pm25, AVG(avg_no2) AS avg_no2\n"
               "FROM air_hourly\n"
               f"WHERE bucket > '{hours_ago(24)}' AND bucket <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_aqi DESC LIMIT 8")
        return {"intent": "aqi_rank", "sql": sql, "tables": ["air_hourly", "air_quality_metrics"]}

    if re.search(r"congestion|traffic|congested", q):
        sql = ("SELECT neighborhood_id, AVG(avg_congestion) AS avg_congestion, AVG(avg_speed) AS avg_speed\n"
               "FROM traffic_hourly\n"
               f"WHERE bucket > '{hours_ago(3)}' AND bucket <= '{now.isoformat()}'\n"
               "GROUP BY 1 ORDER BY avg_congestion DESC LIMIT 8")
        return {"intent": "congestion_rank", "sql": sql, "tables": ["traffic_hourly", "traffic_metrics"]}

    sql = ("SELECT time_bucket('1 hour', time) AS hour, AVG(congestion_index) AS avg_congestion\n"
           "FROM traffic_metrics\n"
           f"WHERE time > '{hours_ago(24)}' AND time <= '{now.isoformat()}'\n"
           "GROUP BY 1 ORDER BY 1 LIMIT 48")
    return {"intent": "city_summary", "sql": sql, "tables": ["traffic_metrics", "air_quality_metrics", "weather_metrics", "energy_metrics"]}

# ---------------------------------------------------------------- local evidence builders
def _evidence(intent: str, store, params: dict | None = None):
    now = store.now
    T = store.tables

    if intent == "real_history":
        if getattr(store, "mode", None) != "tiger-cloud-postgres":
            return {"available": False,
                    "reason": "Real archive history lives in Tiger Cloud; this backend is in "
                              "local-simulation-fallback mode, which holds no real-world rows."}, []
        def _num(v):
            return float(v) if v is not None else None
        try:
            rows = store.execute_readonly(
                "SELECT a.neighborhood_id, n.name, count(*) AS hours, "
                "round(avg(a.pm25),1) AS avg_pm25, max(a.aqi) AS worst_aqi, "
                "round(avg(w.temperature),1) AS avg_temp_c, "
                "min(w.temperature) AS min_temp_c, max(w.temperature) AS max_temp_c "
                "FROM air_quality_metrics a "
                "JOIN weather_metrics w ON w.time = a.time AND w.neighborhood_id = a.neighborhood_id "
                "JOIN neighborhoods n ON n.id = a.neighborhood_id "
                "WHERE a.source = 'open-meteo-archive' GROUP BY 1,2 ORDER BY worst_aqi DESC LIMIT 20")
        except Exception as e:
            return {"available": False, "reason": f"archive query failed: {e}"}, []
        if not rows:
            return {"available": False,
                    "reason": "No real archive history backfilled yet. Use POST "
                              "/api/real/history/backfill?city=<id>&days=30 on the Real Cities page."}, []
        places = [{"name": r["name"], "hours": int(r["hours"]), "avg_pm25": _num(r["avg_pm25"]),
                   "worst_aqi": _num(r["worst_aqi"]), "avg_temp_c": _num(r["avg_temp_c"]),
                   "min_temp_c": _num(r["min_temp_c"]), "max_temp_c": _num(r["max_temp_c"])} for r in rows]
        worst_hour = None
        try:
            wh = store.execute_readonly(
                "SELECT time, aqi, pm25 FROM air_quality_metrics "
                "WHERE source = 'open-meteo-archive' AND neighborhood_id = $1 "
                "ORDER BY aqi DESC LIMIT 1", (rows[0]["neighborhood_id"],))
            if wh:
                worst_hour = {"time": str(wh[0]["time"]), "aqi": _num(wh[0]["aqi"]),
                              "pm25": _num(wh[0]["pm25"])}
        except Exception:
            pass
        return {"available": True, "places": places, "worst_hour_top_place": worst_hour}, places

    if intent == "congestion_rank":
        rows = sorted(store.neighborhood_latest(now), key=lambda x: x["congestion"], reverse=True)
        return _fmt_rows(rows, ["name", "congestion", "avg_speed"]), rows

    if intent == "aqi_rank":
        rows = sorted(store.neighborhood_latest(now), key=lambda x: x["aqi"] or 0, reverse=True)
        return _fmt_rows(rows, ["name", "aqi", "pm25", "no2", "o3"]), rows

    if intent == "energy_rank":
        rows = sorted([r for r in T["energy"] if r["time"] == now], key=lambda x: x["consumption_kwh"], reverse=True)
        ev = [{"neighborhood": NBR[r["neighborhood_id"]]["name"], "avg_kwh": r["consumption_kwh"],
               "grid_load_%": r["grid_load_percentage"], "renewable_kwh": r["renewable_generation_kwh"]} for r in rows]
        return ev, rows

    if intent == "energy_why":
        last24 = [r for r in T["energy"] if now - timedelta(hours=24) < r["time"] <= now]
        by_hour: dict[str, list] = {}
        for r in last24:
            by_hour.setdefault(r["time"].isoformat(), []).append(r)
        series = [{"hour": h, "total_kwh": round(sum(x["consumption_kwh"] for x in v), 0)} for h, v in sorted(by_hour.items())]
        temps = {r["time"]: r["temperature"] for r in T["weather"] if now - timedelta(hours=24) < r["time"] <= now}
        peak = max(series, key=lambda s: s["total_kwh"]) if series else {}
        ev = {"series": series, "peak": peak, "corr_energy_temperature": _corr(
            [s["total_kwh"] for s in series],
            [temps.get(_parse(s["hour"]), 0) for s in series]) if series else 0}
        return ev, series

    if intent == "rain_traffic":
        hrs = sorted({r["time"] for r in T["weather"] if now - timedelta(days=30) < r["time"] <= now})
        rain_by_nbr: dict[str, list] = {}
        wx = [r for r in T["weather"] if now - timedelta(days=30) < r["time"] <= now]
        tr = [r for r in T["traffic"] if now - timedelta(days=30) < r["time"] <= now]
        tr_agg: dict = {}
        for r in tr:
            tr_agg.setdefault((r["time"], r["neighborhood_id"]), []).append(r)
        pairs = []
        for w in wx:
            rows_t = tr_agg.get((w["time"], w["neighborhood_id"]))
            if rows_t:
                pairs.append((w["rainfall_mm"],
                              sum(x["average_speed"] for x in rows_t) / len(rows_t),
                              sum(x["congestion_index"] for x in rows_t) / len(rows_t),
                              w["neighborhood_id"]))
        rain_by_nbr: dict[str, list] = {}
        for w in wx:
            rain_by_nbr.setdefault(w["neighborhood_id"], []).append(w["rainfall_mm"])
        wettest = sorted(({"name": NBR[nid]["name"],
                            "avg_rainfall_mm_h": round(sum(v) / len(v), 2),
                            "max_rainfall_mm_h": round(max(v), 2)}
                           for nid, v in rain_by_nbr.items()),
                          key=lambda x: x["avg_rainfall_mm_h"], reverse=True)
        ev = {"hours_analyzed": len(hrs),
              "corr_rain_speed": _corr([p[0] for p in pairs], [p[1] for p in pairs]),
              "corr_rain_congestion": _corr([p[0] for p in pairs], [p[2] for p in pairs]),
              "wettest_neighborhoods": wettest}
        # avg speed in wet vs dry hours (wet = top-quartile rainfall hours, min 1 mm/h)
        rains_sorted = sorted(p[0] for p in pairs)
        wet_cut = max(1.0, rains_sorted[int(len(rains_sorted) * 0.75)]) if rains_sorted else 1.0
        wet = [p[1] for p in pairs if p[0] >= wet_cut]; dry = [p[1] for p in pairs if p[0] < 0.5]
        ev["wet_threshold_mm_h"] = round(wet_cut, 2)
        ev["avg_speed_wet_h"] = round(sum(wet) / len(wet), 1) if wet else None
        ev["avg_speed_dry_h"] = round(sum(dry) / len(dry), 1) if dry else None
        return ev, pairs

    if intent == "compare_regions":
        latest = store.neighborhood_latest(now)
        north = [n for n in latest if n["latitude"] >= 12.99]
        south = [n for n in latest if n["latitude"] < 12.99]
        def agg(rows):
            return {"neighborhoods": [r["name"] for r in rows],
                    "avg_aqi": round(sum(r["aqi"] or 0 for r in rows) / max(1, len(rows)), 1),
                    "avg_pm25": round(sum(r["pm25"] or 0 for r in rows) / max(1, len(rows)), 1),
                    "avg_no2": round(sum(r["no2"] or 0 for r in rows) / max(1, len(rows)), 1)}
        return {"north": agg(north), "south": agg(south)}, latest

    if intent == "transit_delays":
        last = [r for r in T["transit"] if now - timedelta(hours=24) < r["time"] <= now]
        by_route: dict[str, list] = {}
        for r in last:
            by_route.setdefault(r["route_id"], []).append(r)
        rows = [{"route": ROUTE_NAME.get(k, k), "avg_delay_min": _avg(v, "delay_minutes"),
                 "avg_occupancy_%": _avg(v, "occupancy_percentage"), "avg_speed_kmh": _avg(v, "speed_kmh")} for k, v in by_route.items()]
        rows.sort(key=lambda x: x["avg_delay_min"], reverse=True)
        return rows, rows

    if intent == "prioritize_roads":
        week = [r for r in T["traffic"] if now - timedelta(days=7) < r["time"] <= now]
        by_road: dict[str, list] = {}
        for r in week:
            by_road.setdefault(r["road_id"], []).append(r)
        rows = []
        for rid, v in by_road.items():
            road = ROAD[rid]
            cong = _avg(v, "congestion_index"); spd = _avg(v, "average_speed")
            score = round(cong * max(0.0, (road["speed_limit"] - spd)) * (road["capacity"] / 1000), 1)
            rows.append({"road": road["road_name"], "avg_congestion": cong, "avg_speed_kmh": spd,
                         "speed_limit": road["speed_limit"], "capacity_vph": road["capacity"],
                         "priority_score": score, "neighborhood": NBR[road["neighborhood_id"]]["name"]})
        rows.sort(key=lambda x: x["priority_score"], reverse=True)
        return rows, rows

    if intent == "rush_air":
        rows = []
        for nid, n in NBR.items():
            data = [r for r in T["air"] if r["neighborhood_id"] == nid and now - timedelta(days=7) < r["time"] <= now]
            rush = _avg([r for r in data if r["time"].hour in (7, 8, 9, 17, 18, 19)], "aqi")
            off = _avg([r for r in data if r["time"].hour not in (7, 8, 9, 17, 18, 19)], "aqi")
            rows.append({"neighborhood": n["name"], "rush_hour_aqi": rush, "off_peak_aqi": off,
                         "delta": round(rush - off, 1)})
        rows.sort(key=lambda x: x["rush_hour_aqi"], reverse=True)
        return rows, rows

    if intent == "co_rising":
        rows = []
        for nid, n in NBR.items():
            air = sorted([r for r in T["air"] if r["neighborhood_id"] == nid and now - timedelta(days=7) < r["time"] <= now], key=lambda r: r["time"])
            tr_rows = [r for r in T["traffic"] if r["neighborhood_id"] == nid and now - timedelta(days=7) < r["time"] <= now]
            cong_by_hour: dict = {}
            for r in tr_rows:
                cong_by_hour.setdefault(r["time"], []).append(r["congestion_index"])
            tr = sorted(cong_by_hour.items())  # [(time, [congestion...])]
            air_by_hour = {r["time"]: r["aqi"] for r in air}
            shared = [t for t, _ in tr if t in air_by_hour]
            xs = list(range(len(shared)))
            cong_series = [sum(dict(tr)[t]) / len(dict(tr)[t]) for t in shared]
            aqi_series = [air_by_hour[t] for t in shared]
            rows.append({"neighborhood": n["name"],
                         "congestion_trend_per_day": round(_slope(xs, cong_series) * 24, 4),
                         "aqi_trend_per_day": round(_slope(xs, aqi_series) * 24, 2),
                         "corr_congestion_aqi": _corr(cong_series, aqi_series),
                         "latest_congestion": round(cong_series[-1], 3) if cong_series else None,
                         "latest_aqi": aqi_series[-1] if aqi_series else None,
                         "note": None if cong_series else "no traffic observations mapped to this neighborhood"})
        return rows, rows

    if intent == "period_compare":
        def window(end, days):
            s = end - timedelta(days=days)
            return {"congestion": _avg([r for r in T["traffic"] if s < r["time"] <= end], "congestion_index"),
                    "aqi": _avg([r for r in T["air"] if s < r["time"] <= end], "aqi"),
                    "energy_kwh_per_nbr_h": _avg([r for r in T["energy"] if s < r["time"] <= end], "consumption_kwh"),
                    "delay_min": _avg([r for r in T["transit"] if s < r["time"] <= end], "delay_minutes")}
        return {"last_24h": window(now, 1), "prior_7d_daily_avg": window(now, 7), "last_30d": window(now, 30)}, None

    # city_summary fallback
    k = store.kpis(24, now)
    ev = {"kpis_24h": k, "top_congested_roads": _fmt_rows(sorted(store.roads_latest(now), key=lambda x: x["congestion_index"] or 0, reverse=True)[:5],
                                                         ["road_name", "congestion_index", "average_speed"]),
          "worst_aqi_neighborhoods": _fmt_rows(sorted(store.neighborhood_latest(now), key=lambda x: x["aqi"] or 0, reverse=True)[:5],
                                               ["name", "aqi", "pm25"])}
    return ev, None

def _parse(s):
    from datetime import datetime, timezone
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None

# ---------------------------------------------------------------- narrative
def _narrative(intent: str, ev, store, question: str):
    now = store.now
    if intent == "real_history":
        if not (isinstance(ev, dict) and ev.get("available")):
            reason = ev.get("reason", "No archived real history available.") if isinstance(ev, dict) else "No archived real history available."
            return (f"I can't summarise real archive history yet: {reason}",
                    ["Backfill a place first (Real Cities → “Backfill 30-day history”), then ask again."],
                    ["Backfill real history for the place you care about, then retry this question."],
                    "Real ERA5/CAMS archive rows (source open-meteo-archive) in Tiger Cloud; "
                    "modelled ~9–11 km grid values, not street sensors.")
        places = ev.get("places") or []
        q = (question or "").lower()
        top = next((p for p in places if p["name"].split(" — ")[0].lower() in q), places[0] if places else {})
        wh = ev.get("worst_hour_top_place") or {}
        names = ", ".join(p["name"].split(" — ")[0] for p in places[:3])
        return (f"**{top.get('name', '—')}** (real archive): worst hourly AQI {top.get('worst_aqi')} over "
                f"{top.get('hours')} backfilled hours, average PM2.5 {top.get('avg_pm25')} µg/m³, "
                f"temperatures {top.get('min_temp_c')}–{top.get('max_temp_c')} °C (avg {top.get('avg_temp_c')} °C).",
                [f"Worst archived hour for the top place: AQI {wh.get('aqi')} at {wh.get('time')} (PM2.5 {wh.get('pm25')} µg/m³).",
                 f"Places with archived history: {names}. AQI is US EPA PM2.5-based, computed from archived PM2.5."],
                ["Open Real Cities → history chart for the hour-by-hour curve behind these numbers.",
                 "Backfill more places (or a longer window, up to 92 days) to compare across cities."],
                "Open-Meteo archive (ERA5 weather + CAMS air reanalysis, modelled grid); "
                "missing hours were skipped at backfill, never interpolated.")
    if intent == "congestion_rank":
        top = ev[0] if ev else {}
        return (f"**{top.get('name','—')}** has the highest congestion right now (index {top.get('congestion')}, "
                f"avg speed {top.get('avg_speed')} km/h).",
                [f"Lowest-congestion area: {ev[-1].get('name')} ({ev[-1].get('congestion')})." if ev else "No data."],
                ["Inspect the top-ranked roads in Traffic Intelligence before signal retiming.",
                 "Ask: “Simulate closing Main Street for 2 hours” to test redistribution."],
                "Live snapshot at the latest persisted hour; congestion is the mean of road indices in each neighborhood.")
    if intent == "aqi_rank":
        top = ev[0] if ev else {}
        return (f"**{top.get('name','—')}** currently has the worst air quality (AQI {top.get('aqi')}, PM2.5 {top.get('pm25')} µg/m³, NO₂ {top.get('no2')} µg/m³, US EPA PM2.5-based AQI).",
                [f"Citywide picture: {ev[1].get('name')} AQI {ev[1].get('aqi')}, {ev[2].get('name')} AQI {ev[2].get('aqi')}." if len(ev) > 2 else ""],
                ["Correlate rush-hour peaks with traffic in the Environmental Monitor.",
                 "Prioritise freight rerouting / transit capacity on the worst corridors."],
                "AQI follows the US EPA PM2.5 breakpoints (disclosed). Values are simulated sensor observations persisted in the dataset.")
    if intent == "energy_rank":
        top = ev[0] if ev else {}
        return (f"**{top.get('neighborhood','—')}** consumes the most electricity right now (≈{top.get('avg_kwh')} kWh, grid load {top.get('grid_load_%')}%).",
                [f"Renewable generation there: {top.get('renewable_kwh')} kWh." if top else ""],
                ["Shift flexible load away from the evening peak; pre-cooling during solar hours."],
                "Latest persisted hour only; ask about trends for a 24h view.")
    if intent == "energy_why":
        peak = ev.get("peak", {}) if isinstance(ev, dict) else {}
        return (f"City demand peaked at **{peak.get('hour','—')}** with ≈{peak.get('total_kwh')} kWh across monitored neighborhoods in the last 24h.",
                [f"Correlation between hourly demand and temperature over 24h: r={ev.get('corr_energy_temperature') if isinstance(ev, dict) else '—'} (positive ⇒ hotter hours draw more power, consistent with cooling load in the simulation assumptions)."],
                ["Cross-check the Energy Monitor's renewable curve against the peak window."],
                "Descriptive correlation from persisted hourly data; not a causal attribution.")
    if intent == "rain_traffic":
        return (f"In wet hours (at least {ev.get('wet_threshold_mm_h')} mm/h rainfall) average speed was **{ev.get('avg_speed_wet_h')} km/h** vs **{ev.get('avg_speed_dry_h')} km/h** in dry hours over the last 30 days.",
                [f"Rain↔speed correlation r={ev.get('corr_rain_speed')}; rain↔congestion r={ev.get('corr_rain_congestion')}. Wettest neighborhood (30d mean rainfall): {ev['wettest_neighborhoods'][0]['name'] if ev.get('wettest_neighborhoods') else '—'}."],
                ["Pre-position crews on Riverbend / Lakeview low-lying roads when rain ≥ 8 mm/h is forecast.",
                 "Run a Heavy Rainfall scenario in the Scenario Lab to quantify disruption."],
                "Flood risk is an indicator (rain × low-lying factor), not a hydraulic prediction.")
    if intent == "compare_regions":
        n, s = ev["north"], ev["south"]
        return (f"**North** (AQI {n['avg_aqi']}) vs **South** (AQI {s['avg_aqi']}) right now — PM2.5 {n['avg_pm25']} vs {s['avg_pm25']} µg/m³, NO₂ {n['avg_no2']} vs {s['avg_no2']} µg/m³.",
                [f"North districts: {', '.join(n['neighborhoods'])}. South districts: {', '.join(s['neighborhoods'])}."],
                ["Drill into the worst district in the Environmental Monitor."],
                "Regional split by latitude of neighborhood centres (≥12.99°N = North).")
    if intent == "transit_delays":
        top = ev[0] if ev else {}
        return (f"**{top.get('route','—')}** has the largest average delay in the last 24h ({top.get('avg_delay_min')} min, occupancy {top.get('avg_occupancy_%')}%).",
                [f"{r['route']}: {r['avg_delay_min']} min" for r in ev[1:3]] if len(ev) > 1 else [],
                ["Add frequency on the worst route or grant signal priority at its bottleneck stops."],
                "Averages over the last 24 persisted hours.")
    if intent == "prioritize_roads":
        top = ev[0] if ev else {}
        names = ", ".join(r["road"] for r in ev[:3])
        return (f"Top congestion-reduction priorities: **{names}**.",
                [f"{ev[0]['road']} leads on score {ev[0]['priority_score']} (congestion {ev[0]['avg_congestion']}, speed {ev[0]['avg_speed_kmh']} vs limit {ev[0]['speed_limit']} km/h)." if ev else ""],
                ["Score = avg congestion × speed deficit × capacity — revisit assumptions in Traffic Intelligence."],
                "Ranking assumptions are explicit in the evidence; change the weights and the order changes.")
    if intent == "rush_air":
        top = ev[0] if ev else {}
        return (f"**{top.get('neighborhood','—')}** shows the worst rush-hour air (AQI {top.get('rush_hour_aqi')} vs off-peak {top.get('off_peak_aqi')}).",
                [f"Rush-hour excess there: +{top.get('delta')} AQI points vs off-peak (7-day scan)." if top else ""],
                ["Stagger school/freight peak demand near the worst corridor."],
                "7-day persisted hourly observations; rush = 07–09 & 17–19.")
    if intent == "co_rising":
        both = [r for r in ev if (r["congestion_trend_per_day"] or 0) > 0 and (r["aqi_trend_per_day"] or 0) > 0]
        by_corr = sorted(ev, key=lambda r: r["corr_congestion_aqi"] or 0, reverse=True)[:2]
        names = ", ".join(r["neighborhood"] for r in both) or "none today"
        lead = (f"Neighborhoods where congestion **and** AQI trended up together over 7 days: **{names}**."
                if both else
                f"No neighborhood has both trends rising over 7 days. Strongest congestion–AQI coupling: "
                f"{by_corr[0]['neighborhood']} (r={by_corr[0]['corr_congestion_aqi']}), then {by_corr[1]['neighborhood']} (r={by_corr[1]['corr_congestion_aqi']}).")
        return (lead,
                [f"{r['neighborhood']}: congestion {r['congestion_trend_per_day']:+}/day, AQI {r['aqi_trend_per_day']:+}/day, r={r['corr_congestion_aqi']}" for r in (both or ev)[:3]],
                ["Treat co-rising districts as combined traffic+environment interventions, not single-metric fixes."],
                "Linear trends over persisted hourly data; correlation is descriptive.")
    if intent == "period_compare":
        a, b = ev["last_24h"], ev["prior_7d_daily_avg"]
        return (f"Last 24h vs 7-day daily average: congestion {a['congestion']} vs {b['congestion']}, AQI {a['aqi']} vs {b['aqi']}, transit delay {a['delay_min']} vs {b['delay_min']} min.",
                [f"Energy per neighborhood-hour: {a['energy_kwh_per_nbr_h']} vs {b['energy_kwh_per_nbr_h']} kWh."],
                ["Open the Time Machine to inspect the exact hours behind these averages."],
                "Window means over persisted data; the 7-day figure includes the last 24h.")
    # city summary
    k = ev["kpis_24h"] if isinstance(ev, dict) else {}
    return (f"City snapshot (24h): congestion {k.get('avg_congestion')}, AQI {k.get('citywide_aqi')}, {k.get('avg_temperature')}°C, "
            f"{k.get('sensors_active')}/{k.get('sensors_total')} sensors active, {k.get('anomalies_open')} open anomalies.",
            [f"Worst road now: {ev['top_congested_roads'][0]['road_name']} ({ev['top_congested_roads'][0]['congestion_index']})." if isinstance(ev, dict) and ev.get("top_congested_roads") else ""],
            ["Try: “Which neighborhood has the highest congestion right now?”",
             "Try: “Simulate closing Central Avenue for 2 hours.”"],
            "Summary of the latest persisted hour; ask a targeted question for a full investigation.")

# ---------------------------------------------------------------- execution
def _try_mcp(plan_sql: str, store):
    """Returns (rows|None, source, note). Only when MCP verified connected."""
    client = get_mcp_client()
    st = client.status()
    service_id = st.get("service_id")
    if not (st.get("connected") and service_id):
        return None, None, f"Tiger MCP not connected ({st.get('error') or 'no service_id'}); executed via backend data layer."
    ok, why = validate_sql(plan_sql)
    if not ok:
        return None, None, f"SQL blocked by guard: {why}"
    result, err = client.call_tool("db_query", {"service_id": service_id, "query": plan_sql,
                                                 "timeout_seconds": 30}, timeout=35)
    if err or result is None:
        return None, None, f"Tiger MCP db_query failed: {err}"
    # normalise MCP result_sets -> rows
    try:
        sets = result.get("structuredContent", {}).get("result_sets") or []
        if not sets:
            txt = _mcp_text(result)
            parsed = json.loads(txt) if txt.strip().startswith("{") else None
            sets = (parsed or {}).get("result_sets", []) if parsed else []
        rows = []
        for rs in sets:
            cols = [c.get("name") for c in rs.get("columns", []) or []]
            for raw in rs.get("rows", []) or []:
                rows.append({cols[i]: raw[i] for i in range(min(len(cols), len(raw)))})
        return rows, "tiger-mcp", "Executed via Tiger MCP db_query against Tiger Cloud."
    except Exception as e:
        return None, None, f"could not parse MCP result: {e}"

def _mcp_text(result):
    parts = []
    for c in result.get("content", []) or []:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(c.get("text", ""))
    return "\n".join(parts)

def _try_postgres(plan_sql: str, store):
    if getattr(store, "mode", "") != "tiger-cloud-postgres":
        return None, None, None
    try:
        ok, why = validate_sql(plan_sql)
        if not ok:
            return None, None, f"SQL blocked by guard: {why}"
        return store.execute_readonly(plan_sql), "direct-postgres-readonly", "Executed as read-only SQL against Tiger Cloud/Postgres."
    except Exception as e:
        return None, None, f"direct SQL failed ({e}); served from data-layer cache."

def _llm_narrative(question: str, intent: str, ev, fallback: tuple):
    key = os.environ.get("AI_MODEL_API_KEY", "").strip()
    if not key:
        return fallback, False
    base = os.environ.get("AI_MODEL_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("AI_MODEL_NAME", "").strip() or "gpt-4o-mini"
    try:
        import httpx
        prompt = (
            "You are CHRONOS Intelligence. Answer ONLY from the evidence JSON. "
            "Never invent numbers. Return JSON with keys answer, observations[], recommendations[], confidence.\n"
            f"Question: {question}\nIntent: {intent}\nEvidence: {json.dumps(ev, default=str)[:6000]}")
        r = httpx.post(f"{base}/chat/completions",
                       headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                       json={"model": model, "temperature": 0.2,
                             "messages": [{"role": "user", "content": prompt}]},
                       timeout=float(os.environ.get("AI_MODEL_TIMEOUT_S", "30")))
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)
        data = json.loads(m.group(0)) if m else {}
        if data.get("answer"):
            return (data["answer"], data.get("observations", fallback[1]),
                    data.get("recommendations", fallback[2]), data.get("confidence", fallback[3])), True
    except Exception as e:
        log.warning("LLM narrative failed, using evidence template: %s", e)
    return fallback, False

def investigate(question: str, store) -> dict:
    plan = _plan(question, store)
    intent = plan["intent"]
    sql = ensure_limit(plan["sql"])
    ok, why = validate_sql(sql)
    if not ok:
        sql = sql + f"\n-- guard note: {why}"
    inv_id = f"inv_{uuid.uuid4().hex[:10]}"
    now_iso = store.now.isoformat()

    if intent == "scenario":
        scenario = run_scenario(store, plan["params"])
        ev = {"scenario": {k: scenario[k] for k in ("id", "scenario_name", "scenario_type", "summary", "assumptions", "label")},
              "series_head": scenario["series"][:6]}
        rows, source, note = _try_mcp(sql, store)
        if rows is None:
            rows2, source2, note2 = _try_postgres(sql, store)
            if rows2 is not None:
                rows, source, note = rows2, source2, note2
            else:
                source, note = "simulation-engine", note2 or "Baseline computed by backend from persisted data; scenario executed by the deterministic simulation engine (chronos-sim-v1)."
        s = scenario["summary"]
        answer = (f"Simulation **{scenario['scenario_name']}** complete. Peak congestion change "
                  f"{s['peak_congestion_delta']:+} at {s['peak_time']}; average AQI change {s['avg_aqi_delta']:+}; "
                  f"average speed change {s['avg_speed_delta']:+} km/h; max flood-risk indicator {s['max_flood_risk']}.")
        recs = ["Open the Scenario Lab to compare this against the pristine baseline.",
                "Adjust duration or magnitude and re-run — results are stored and labelled illustrative estimates."]
        result = {"id": inv_id, "question": question, "intent": intent, "generated_sql": sql,
                  "sql_valid": ok, "sql_guard": why, "tables": plan["tables"],
                  "execution_source": source, "execution_note": note,
                  "answer": answer,
                  "evidence": ev, "evidence_rows": rows or [],
                  "observations": [scenario["assumptions"]],
                  "recommendations": recs,
                  "confidence": scenario["label"] + " Baseline windows are shown in the evidence.",
                  "scenario": scenario, "time_range": {"as_of": now_iso},
                  "created_at": now_iso, "status": "completed", "mode": store.mode}
        store.investigations.append(result)
        return result

    ev, _raw = _evidence(intent, store, plan.get("params"))
    # execution: MCP (preferred) -> direct PG -> local semantic equivalent
    rows, source, note = _try_mcp(sql, store)
    if rows is None:
        rows2, source2, note2 = _try_postgres(sql, store)
        if rows2 is not None:
            rows, source, note = rows2, source2, note2
        else:
            source = "local-fallback-equivalent" if store.mode == "local-simulation-fallback" else "backend-cache"
            note = (note2 or note or "") + " Evidence below was computed by the backend data layer over the same persisted dataset semantics; the SQL shown is the promoted analytical query."
            rows = ev if isinstance(ev, list) else [ev] if isinstance(ev, dict) else []
    answer, observations, recs, confidence = _narrative(intent, ev, store, question)
    _fb = (answer, observations, recs, confidence)
    llm, used_llm = _llm_narrative(question, intent, ev, _fb)
    if used_llm:
        answer, observations, recs, confidence = llm
        source = source + "+llm-narrative"
    result = {"id": inv_id, "question": question, "intent": intent, "generated_sql": sql,
              "sql_valid": ok, "sql_guard": why, "tables": plan["tables"],
              "execution_source": source, "execution_note": note,
              "answer": answer, "evidence": ev, "evidence_rows": rows if isinstance(rows, list) else [],
              "observations": observations, "recommendations": recs, "confidence": confidence,
              "time_range": {"as_of": now_iso}, "created_at": now_iso, "status": "completed",
              "mode": store.mode}
    store.investigations.append(result)
    return result

SUGGESTED_QUESTIONS = [
    "Which neighborhood has the highest congestion right now?",
    "Which neighborhoods have the worst air quality?",
    "Compare air quality between the northern and southern districts.",
    "What happened to traffic after the rainfall events this week?",
    "Which roads are most vulnerable during heavy rainfall?",
    "Explain why electricity demand changed today.",
    "Compare current conditions with last week.",
    "Find neighborhoods where congestion and pollution are increasing together.",
    "Which roads should be prioritized for congestion reduction?",
    "Which neighborhoods consistently experience poor air quality during rush hour?",
    "Simulate closing Central Avenue for 2 hours.",
    "Simulate a 30% increase in city traffic.",
    "Summarize the archived real air history (Open-Meteo archive) by place.",
]
