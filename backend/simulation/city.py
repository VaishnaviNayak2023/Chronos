"""NOVA CITY geography — fictional but geographically coherent.

Coordinates are centred on (12.9716, 77.5946). Replace NEIGHBORHOODS / ROADS
with a real city's GeoJSON-derived data to re-target CHRONOS; the simulation
engine only depends on the shapes defined here.
"""
from __future__ import annotations

CENTER_LAT, CENTER_LNG = 12.9716, 77.5946

NEIGHBORHOODS = [
    # id, name, lat_off, lng_off, population, area_km2, risk_profile
    ("downtown",   "Downtown Core",       0.000,  0.000, 420000, 18.5, {"flood": 0.35, "heat": 0.8, "industrial_emissions": 0.45, "low_lying": 0.3}),
    ("north_hills","North Hills",         0.048, -0.012, 265000, 22.0, {"flood": 0.15, "heat": 0.45, "industrial_emissions": 0.15, "low_lying": 0.1}),
    ("riverbend",  "Riverbend",           0.012,  0.058, 310000, 16.5, {"flood": 0.9,  "heat": 0.55, "industrial_emissions": 0.35, "low_lying": 0.95}),
    ("industrial", "Industrial Park",    -0.022,  0.052, 180000, 20.0, {"flood": 0.4,  "heat": 0.85,"industrial_emissions": 0.95, "low_lying": 0.35}),
    ("university", "University District",-0.042, -0.046, 240000, 14.0, {"flood": 0.25, "heat": 0.5,  "industrial_emissions": 0.1,  "low_lying": 0.2}),
    ("old_town",   "Old Town",           -0.016, -0.052, 295000, 12.5, {"flood": 0.5,  "heat": 0.7,  "industrial_emissions": 0.4,  "low_lying": 0.5}),
    ("lakeview",   "Lakeview",            0.042,  0.046, 205000, 15.5, {"flood": 0.7,  "heat": 0.4,  "industrial_emissions": 0.2,  "low_lying": 0.7}),
    ("airport",    "Airport Corridor",   -0.052,  0.014, 150000, 25.0, {"flood": 0.3,  "heat": 0.6,  "industrial_emissions": 0.55,"low_lying": 0.3}),
]

NBR = {n[0]: {"id": n[0], "name": n[1], "lat": CENTER_LAT + n[2], "lng": CENTER_LNG + n[3],
             "population": n[4], "area_sq_km": n[5], "risk_profile": n[6]} for n in NEIGHBORHOODS}

# id, name, type, from_nbr, to_nbr, lanes, speed_limit, capacity(vph)
_ROADS = [
    ("central_ave",   "Central Avenue",    "arterial",   "downtown",   "riverbend",  4, 50, 2400),
    ("main_street",   "Main Street",       "arterial",   "north_hills","downtown",   4, 50, 2200),
    ("river_road",    "River Road",        "collector",  "riverbend",  "industrial", 2, 40, 1100),
    ("lakeview_dr",   "Lakeview Drive",    "collector",  "lakeview",   "riverbend",  2, 40, 1000),
    ("airport_expy",  "Airport Expressway","expressway", "airport",    "downtown",   6, 80, 3600),
    ("university_ave","University Avenue", "arterial",   "university", "downtown",   4, 45, 2000),
    ("old_town_rd",   "Old Town Road",     "collector",  "old_town",   "downtown",   3, 40, 1500),
    ("industrial_hwy","Industrial Highway","arterial",   "industrial", "downtown",   4, 60, 2600),
    ("north_link",    "North Link",        "collector",  "north_hills","lakeview",   2, 45, 1200),
    ("hillcrest_blvd","Hillcrest Boulevard","collector", "north_hills","old_town",   3, 40, 1400),
    ("ring_east",     "Ring Road East",    "arterial",   "riverbend",  "airport",    4, 60, 2300),
    ("ring_west",     "Ring Road West",    "arterial",   "old_town",   "university", 3, 50, 1800),
    ("campus_rd",     "Campus Road",       "local",      "university", "airport",    2, 35, 900),
    ("harbor_rd",     "Harbor Road",       "collector",  "industrial", "airport",    3, 50, 1700),
    ("lakeside_ave",  "Lakeside Avenue",   "local",      "lakeview",   "north_hills",2, 35, 950),
    ("market_st",     "Market Street",     "local",      "old_town",   "downtown",   2, 30, 850),
]

def _mid(a, b, jitter):
    return [(a[0] + b[0]) / 2 + jitter[0], (a[1] + b[1]) / 2 + jitter[1]]

ROADS = []
for i, (rid, name, rtype, a, b, lanes, limit, cap) in enumerate(_ROADS):
    pa = (NBR[a]["lat"], NBR[a]["lng"]); pb = (NBR[b]["lat"], NBR[b]["lng"])
    j = (0.004 * ((i % 3) - 1), 0.005 * ((i % 4) - 1.5) / 1.5)
    ROADS.append({
        "id": rid, "road_name": name, "road_type": rtype,
        "start_latitude": pa[0], "start_longitude": pa[1],
        "end_latitude": pb[0], "end_longitude": pb[1],
        "lanes": lanes, "speed_limit": limit, "capacity": cap,
        "neighborhood_id": a, "status": "open",
        "geometry": [[pa[0], pa[1]], list(_mid(pa, pb, j)), [pb[0], pb[1]]],
        "neighbors": [a, b],
    })
ROAD = {r["id"]: r for r in ROADS}

RIVER = [[CENTER_LAT + 0.055, CENTER_LNG - 0.09], [CENTER_LAT + 0.045, CENTER_LNG - 0.03],
         [CENTER_LAT + 0.03, CENTER_LNG + 0.03], [CENTER_LAT + 0.015, CENTER_LNG + 0.09]]
LAKE = [[CENTER_LAT + 0.04, CENTER_LNG + 0.045], [CENTER_LAT + 0.048, CENTER_LNG + 0.055],
        [CENTER_LAT + 0.038, CENTER_LNG + 0.062]]

TRANSIT_ROUTES = [
    ("bus_1", "Bus 1 — North–South", ["north_hills", "downtown", "airport"]),
    ("bus_2", "Bus 2 — East–West",   ["old_town", "downtown", "riverbend"]),
    ("bus_3", "Bus 3 — Ring West",   ["university", "old_town", "north_hills"]),
    ("bus_4", "Bus 4 — Industrial",  ["downtown", "industrial", "riverbend"]),
    ("bus_5", "Bus 5 — Lake Loop",   ["lakeview", "riverbend", "airport"]),
    ("tram_1","Tram 1 — Central",    ["old_town", "downtown", "lakeview"]),
]

def build_sensors():
    sensors = []
    for r in ROADS:
        sensors.append({"id": f"traf_{r['id']}", "sensor_name": f"Traffic · {r['road_name']}",
                        "sensor_type": "traffic", "latitude": r["geometry"][1][0],
                        "longitude": r["geometry"][1][1], "neighborhood_id": r["neighborhood_id"],
                        "road_id": r["id"], "status": "active"})
    for n in NBR.values():
        sensors.append({"id": f"air_{n['id']}", "sensor_name": f"Air Quality · {n['name']}",
                        "sensor_type": "air_quality", "latitude": n["lat"] + 0.004,
                        "longitude": n["lng"] + 0.004, "neighborhood_id": n["id"],
                        "road_id": None, "status": "active"})
    # extra air sensors in the busiest / most industrial areas
    for nbr_id, name in [("industrial", "Air Quality · Industrial East"), ("downtown", "Air Quality · Downtown Rooftop"),
                         ("riverbend", "Air Quality · Riverbend Bridge"), ("old_town", "Air Quality · Old Town Market")]:
        n = NBR[nbr_id]
        sensors.append({"id": f"airx_{nbr_id}_{len(sensors)}", "sensor_name": name,
                        "sensor_type": "air_quality", "latitude": n["lat"] - 0.006,
                        "longitude": n["lng"] - 0.006, "neighborhood_id": nbr_id,
                        "road_id": None, "status": "active"})
    for nbr_id in ["downtown", "north_hills", "riverbend", "industrial", "university", "airport"]:
        n = NBR[nbr_id]
        sensors.append({"id": f"wx_{nbr_id}", "sensor_name": f"Weather · {n['name']}",
                        "sensor_type": "weather", "latitude": n["lat"],
                        "longitude": n["lng"], "neighborhood_id": nbr_id,
                        "road_id": None, "status": "active"})
    for n in NBR.values():
        sensors.append({"id": f"en_{n['id']}", "sensor_name": f"Energy · {n['name']}",
                        "sensor_type": "electricity", "latitude": n["lat"] - 0.003,
                        "longitude": n["lng"] + 0.003, "neighborhood_id": n["id"],
                        "road_id": None, "status": "active"})
    for nbr_id in ["riverbend", "lakeview", "downtown", "old_town"]:
        n = NBR[nbr_id]
        sensors.append({"id": f"wl_{nbr_id}", "sensor_name": f"Water Level · {n['name']}",
                        "sensor_type": "water_level", "latitude": n["lat"] + 0.002,
                        "longitude": n["lng"] - 0.004, "neighborhood_id": nbr_id,
                        "road_id": None, "status": "active"})
    for i, (rid, rname, stops) in enumerate(TRANSIT_ROUTES):
        for v in range(2):
            n = NBR[stops[v % len(stops)]]
            sensors.append({"id": f"veh_{rid}_{v}", "sensor_name": f"{rname} · Vehicle {v+1}",
                            "sensor_type": "public_transport", "latitude": n["lat"],
                            "longitude": n["lng"], "neighborhood_id": stops[v % len(stops)],
                            "road_id": None, "status": "active", "route_id": rid})
    return sensors
