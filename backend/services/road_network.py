"""Real road-network assignment model over OpenStreetMap geometry.

Upgrades the first-order real what-if (measured baselines, no network) to a
graph assignment: OSM ways become edges (capacities/free-flow speeds by
highway class), snapshot points become zones, and trips follow a gravity
model (distance-discounted, calibrated so baseline congestion matches the
measured TomTom current/free-flow ratio). Assignment uses BPR link
performance functions with method-of-successive-averages iterations.

Every input is measured or published (OSM geometry/tags, TomTom speeds);
every modelling choice is stated in the response assumptions. Capacities
from highway class are estimates (OSM lane data is incomplete in much of
India), the OD matrix is synthetic, and results remain labelled
illustrative estimates — but closures now genuinely reroute through the
real street graph instead of a neighbour-share heuristic.
"""
from __future__ import annotations
import heapq, math

# veh/h per direction by OSM highway class (planning defaults, stated honestly)
_CAPACITY = {"motorway": 3600, "motorway_link": 1800, "trunk": 3000, "trunk_link": 1800,
             "primary": 2400, "primary_link": 1600, "secondary": 2000, "secondary_link": 1400,
             "tertiary": 1600, "tertiary_link": 1200, "unclassified": 1200, "residential": 1200,
             "living_street": 600, "service": 600, "track": 400, "busway": 1200}
_FREEFLOW_KMH = {"motorway": 100, "motorway_link": 60, "trunk": 80, "trunk_link": 60,
                 "primary": 60, "primary_link": 50, "secondary": 50, "secondary_link": 40,
                 "tertiary": 40, "tertiary_link": 30, "unclassified": 30, "residential": 30,
                 "living_street": 20, "service": 20, "track": 20, "busway": 30}
LABEL = ("Illustrative estimate from a simplified assignment model over OpenStreetMap "
         "geometry — not a validated traffic forecast.")


def _haversine_km(a_lat, a_lng, b_lat, b_lng):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = math.radians(b_lat - a_lat)
    dl = math.radians(b_lng - a_lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742.0 * math.asin(min(1.0, math.sqrt(h)))


def _node_key(lat, lng):
    return (round(float(lat), 4), round(float(lng), 4))


def build_graph(roads_payload: dict) -> dict:
    """OSM ways -> graph. Nodes snapped to ~11 m cells so way endpoints that
    meet at junctions merge into shared nodes."""
    nodes: dict[tuple, tuple[float, float]] = {}
    edges: list[dict] = []
    endpoints: set = set()
    for wi, way in enumerate(roads_payload.get("roads") or []):
        pts = way.get("points") or []
        if len(pts) < 2:
            continue
        htype = way.get("highway_type") or "residential"
        cap = _CAPACITY.get(htype, 1000)
        ff = _FREEFLOW_KMH.get(htype, 30)
        wname = way.get("name") or f"unnamed {htype}"
        keys = [_node_key(p[0], p[1]) for p in pts]
        endpoints.add(keys[0])
        endpoints.add(keys[-1])
        for k, p in zip(keys, pts):
            nodes.setdefault(k, (float(p[0]), float(p[1])))
        for i in range(len(keys) - 1):
            u, v = keys[i], keys[i + 1]
            if u == v:
                continue
            (la1, lo1), (la2, lo2) = nodes[u], nodes[v]
            length_m = _haversine_km(la1, lo1, la2, lo2) * 1000
            if length_m < 1:
                continue
            edges.append({"id": len(edges), "u": u, "v": v, "way": wi, "way_name": wname,
                          "named": bool(way.get("name")),
                          "highway_type": htype, "length_km": length_m / 1000.0,
                          "capacity": cap, "freeflow_kmh": ff})
    # adjacency (undirected: OSM ways here are two-way centreline geometry)
    adj: dict[tuple, list[int]] = {}
    for e in edges:
        adj.setdefault(e["u"], []).append(e["id"])
        adj.setdefault(e["v"], []).append(e["id"])
    return {"nodes": nodes, "edges": edges, "adj": adj, "endpoints": endpoints}


def stitch_graph(graph, max_endpoint_m=60.0, max_any_m=30.0):
    """Connect graph fragments at way endpoints (junctions): endpoint↔endpoint
    within max_endpoint_m, endpoint↔any-node within max_any_m. Interior
    geometry points never stitch (dual carriageways stay separate).
    Kruskal-style: shortest cross-component links first. Returns count."""
    nodes = graph["nodes"]
    endpoints = graph.get("endpoints") or set(nodes)
    cells: dict[tuple, list] = {}
    for k, (la, lo) in nodes.items():
        cells.setdefault((round(la / 0.001), round(lo / 0.001)), []).append(k)
    cand = []
    for k in endpoints:
        la, lo = nodes[k]
        ci, cj = round(la / 0.001), round(lo / 0.001)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for other in cells.get((ci + di, cj + dj), []):
                    if other == k:
                        continue
                    (la2, lo2) = nodes[other]
                    d_m = _haversine_km(la, lo, la2, lo2) * 1000
                    lim = max_endpoint_m if other in endpoints else max_any_m
                    if d_m <= lim:
                        cand.append((d_m, k, other) if k < other else (d_m, other, k))
    cand = sorted(set(cand))
    parent = {k: k for k in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    added = 0
    for d_m, u, v in cand:
        ru, rv = find(u), find(v)
        if ru == rv:
            continue
        parent[ru] = rv
        graph["edges"].append({
            "id": len(graph["edges"]), "u": u, "v": v, "way": -1, "named": False,
            "way_name": "junction connector", "highway_type": "connector",
            "length_km": max(d_m / 1000.0, 0.005), "capacity": 3000, "freeflow_kmh": 30})
        added += 1
    if added:
        graph["adj"] = {}
        for e in graph["edges"]:
            graph["adj"].setdefault(e["u"], []).append(e["id"])
            graph["adj"].setdefault(e["v"], []).append(e["id"])
    return added


def _nearest_node(graph, lat, lng):
    best, bd = None, 1 << 62
    for k, (la, lo) in graph["nodes"].items():
        d = _haversine_km(lat, lng, la, lo)
        if d < bd:
            best, bd = k, d
    return best


def _bpr_time_h(edge, flow):
    """Travel time (hours) under BPR: t0 * (1 + 0.15 * (v/c)^4)."""
    t0 = edge["length_km"] / max(edge["freeflow_kmh"], 1)
    vc = flow / max(edge["capacity"], 1)
    return t0 * (1 + 0.15 * vc ** 4)


def _dijkstra(graph, src, flows, closed_ways, targets=None):
    dist = {src: 0.0}
    prev = {}
    pq = [(0.0, src)]
    remaining = set(targets) if targets else None
    if remaining is not None:
        remaining.discard(src)
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, 1 << 62):
            continue
        if remaining is not None and u in remaining:
            remaining.discard(u)
            if not remaining:
                break
        for eid in graph["adj"].get(u, []):
            e = graph["edges"][eid]
            if e["way"] in closed_ways:
                continue
            v = e["v"] if e["u"] == u else e["u"]
            nd = d + _bpr_time_h(e, flows[eid])
            if nd < dist.get(v, 1 << 62):
                dist[v] = nd
                prev[v] = (u, eid)
                heapq.heappush(pq, (nd, v))
    return dist, prev


def _assign_once(graph, od, flows, closed_ways):
    """All-or-nothing assignment of OD trips onto current shortest paths."""
    new = [0.0] * len(graph["edges"])
    served = 0.0
    by_origin: dict[tuple, list] = {}
    for (o, d, trips) in od:
        by_origin.setdefault(o, []).append((d, trips))
    for o, dests in by_origin.items():
        dist, prev = _dijkstra(graph, o, flows, closed_ways,
                               targets={d for d, _ in dests})
        for d, trips in dests:
            if d not in dist:
                continue
            served += trips
            node = d
            while node != o:
                pu, eid = prev[node]
                new[eid] += trips
                node = pu
    return new, served


def _run_assignment(graph, od, closed_ways, iters=8):
    flows = [0.0] * len(graph["edges"])
    served = 0.0
    for k in range(1, iters + 1):
        new, served = _assign_once(graph, od, flows, closed_ways)
        w = 1.0 / k
        flows = [(1 - w) * f + w * n for f, n in zip(flows, new)]
    return flows, served


def _metrics(graph, flows):
    veh_km = veh_h = 0.0
    congested = 0
    for e, f in zip(graph["edges"], flows):
        if f <= 0:
            continue
        veh_km += f * e["length_km"]
        veh_h += f * _bpr_time_h(e, f)
        if f / max(e["capacity"], 1) > 1.0:
            congested += 1
    return {"vehicle_km": round(veh_km, 1), "vehicle_hours": round(veh_h, 2),
            "mean_speed_kmh": (round(veh_km / veh_h, 1) if veh_h > 0 else None),
            "links_over_capacity": congested}


def run_network_scenario(snapshot: dict, roads_payload: dict,
                         scenario_type: str = "traffic_surge",
                         road_name: str | None = None,
                         traffic_increase_pct: float = 30) -> dict:
    if scenario_type not in ("traffic_surge", "road_closure", "combined_crisis"):
        raise ValueError(f"unknown scenario_type '{scenario_type}'; valid: traffic_surge, road_closure, combined_crisis")
    graph = build_graph(roads_payload)
    if not graph["edges"]:
        raise ValueError("no OSM road edges in payload — load roads first / widen radius")
    n_connectors = stitch_graph(graph)
    zones_raw = snapshot.get("neighborhoods") or []
    # Snap zones first (with distance guard), then keep the connected
    # component holding the most zones: OSM fragments outside it cannot
    # carry trips, and pretending otherwise would fabricate routes.
    snapped = []
    seen_nodes = set()
    dropped = []
    for z in zones_raw:
        node = _nearest_node(graph, z["lat"], z["lng"])
        if node is None:
            dropped.append({"name": z["name"], "reason": "no road graph node found"})
            continue
        (nlat, nlng) = graph["nodes"][node]
        d_km = _haversine_km(z["lat"], z["lng"], nlat, nlng)
        if d_km > 2.5:
            dropped.append({"name": z["name"], "reason": f"nearest modelled road is {d_km:.1f} km away (outside modelled area)"})
            continue
        if node in seen_nodes:
            dropped.append({"name": z["name"], "reason": "snaps to the same junction as an earlier zone"})
            continue
        seen_nodes.add(node)
        snapped.append({"name": z["name"], "node": node, "lat": z["lat"], "lng": z["lng"],
                        "snap_km": round(d_km, 2)})
    if len(snapped) < 2:
        raise ValueError("need at least 2 snapshot points that snap to the road graph within 2.5 km")
    comps: dict[tuple, int] = {}
    for start in graph["nodes"]:
        if start in comps:
            continue
        cid = len({c for c in comps.values()}) if comps else 0
        stack = [start]
        comps[start] = cid
        members = [start]
        while stack:
            u = stack.pop()
            for eid in graph["adj"].get(u, []):
                e = graph["edges"][eid]
                v = e["v"] if e["u"] == u else e["u"]
                if v not in comps:
                    comps[v] = cid
                    stack.append(v)
                    members.append(v)
    zone_comp_count: dict[int, int] = {}
    for z in snapped:
        zone_comp_count[comps[z["node"]]] = zone_comp_count.get(comps[z["node"]], 0) + 1
    main_comp = max(zone_comp_count, key=lambda c: (zone_comp_count[c], c))
    comp_nodes = {n for n, c in comps.items() if c == main_comp}
    kept_edges = []
    remap = {}
    for e in graph["edges"]:
        if e["u"] in comp_nodes and e["v"] in comp_nodes:
            ne = dict(e)
            ne["id"] = len(kept_edges)
            remap[e["id"]] = ne["id"]
            kept_edges.append(ne)
    graph = {"nodes": {n: graph["nodes"][n] for n in comp_nodes}, "edges": kept_edges, "adj": {}}
    for e in kept_edges:
        graph["adj"].setdefault(e["u"], []).append(e["id"])
        graph["adj"].setdefault(e["v"], []).append(e["id"])
    zones = []
    for z in snapped:
        if comps[z["node"]] == main_comp:
            zones.append(z)
        else:
            dropped.append({"name": z["name"], "reason": "road graph fragment disconnected from the main modelled network"})
    if len(zones) < 2:
        raise ValueError(f"only {len(zones)} snapshot zone(s) lie on the same connected road network; "
                         "widen the radius so the modelled area connects them")
    # measured baseline congestion ratio (TomTom) for OD calibration
    ts = snapshot.get("traffic_summary") or {}
    cur, ff = ts.get("mean_current_speed_kmh"), ts.get("mean_free_flow_speed_kmh")
    target_vc = None
    if cur and ff:
        target_vc = max(0.05, min(0.95, 1 - cur / ff))

    def od_matrix(scale):
        od = []
        for i, a in enumerate(zones):
            for j, b in enumerate(zones):
                if i == j:
                    continue
                d_km = _haversine_km(a["lat"], a["lng"], b["lat"], b["lng"])
                od.append((a["node"], b["node"], scale * math.exp(-d_km / 8.0)))
        return od

    def calibrate_scale():
        """Base OD volume calibrated against measured baseline ONLY.

        The scenario (surge/closure) must NOT recalibrate — that would
        silently cancel the intervention being measured."""
        scale = 100.0
        if target_vc is None:
            return scale
        for _ in range(2):
            flows, _ = _run_assignment(graph, od_matrix(scale), set(), iters=3)
            used = [f / e["capacity"] for f, e in zip(flows, graph["edges"]) if f > 0]
            if not used:
                break
            mean_vc = sum(used) / len(used)
            if mean_vc <= 0:
                break
            scale *= (target_vc / mean_vc)
            scale = max(1.0, min(scale, 1e6))
        return scale

    def assign(closed, demand_mult, scale):
        od = od_matrix(scale * demand_mult)
        flows, served = _run_assignment(graph, od, closed, iters=5)
        total = sum(t for _, _, t in od)
        return flows, (served / total if total else 0.0)

    scale = calibrate_scale()
    base_flows, base_served = assign(set(), 1.0, scale)
    base = _metrics(graph, base_flows)

    closed_ways: set[int] = set()
    closed_label = None
    surge_mult = 1.0
    if scenario_type in ("traffic_surge", "combined_crisis"):
        surge_mult = 1 + float(traffic_increase_pct or 0) / 100.0
    if scenario_type in ("road_closure", "combined_crisis"):
        if road_name:
            hits = sorted({e["way"] for e in graph["edges"] if road_name.lower() in str(e["way_name"]).lower()})
            if not hits:
                names = sorted({e["way_name"] for e in graph["edges"]})[:12]
                raise ValueError(f"no road matching '{road_name}' in graph; named roads sample: {names}")
            closed_ways = set(hits)
        else:
            # busiest NAMED way by vehicle-hours of delay in baseline
            # (unnamed segments are never auto-close candidates)
            delay_by_way: dict[int, float] = {}
            for e, f in zip(graph["edges"], base_flows):
                if f <= 0 or not e.get("named"):
                    continue
                delay_by_way[e["way"]] = delay_by_way.get(e["way"], 0.0) + f * (_bpr_time_h(e, f) - e["length_km"] / max(e["freeflow_kmh"], 1))
            if delay_by_way:
                closed_ways = {max(delay_by_way, key=delay_by_way.get)}
        if closed_ways:
            closed_label = graph["edges"][next(e["id"] for e in graph["edges"] if e["way"] in closed_ways)]["way_name"]
    if scenario_type == "road_closure" and not closed_ways:
        raise ValueError("no closable named road found in graph for baseline flows")

    scen_flows, scen_served = assign(closed_ways, surge_mult, scale)
    scen = _metrics(graph, scen_flows)

    def way_table(flows):
        # aggregate by road NAME: one real road is many OSM way fragments
        agg: dict[str, dict] = {}
        for e, f in zip(graph["edges"], flows):
            if e["way"] < 0:
                continue
            a = agg.setdefault(e["way_name"], {"name": e["way_name"], "flow_vph": 0.0,
                                               "veh_km": 0.0, "veh_h": 0.0})
            a["flow_vph"] += f
            a["veh_km"] += f * e["length_km"]
            a["veh_h"] += f * _bpr_time_h(e, f)
        return agg

    wb, ws = way_table(base_flows), way_table(scen_flows)
    affected = []
    for rname in set(wb) | set(ws):
        b, s = wb.get(rname), ws.get(rname)
        if not b or not s:
            continue
        sb = b["veh_km"] / b["veh_h"] if b["veh_h"] > 0 else None
        ss = s["veh_km"] / s["veh_h"] if s["veh_h"] > 0 else None
        affected.append({"road": b["name"], "flow_before": round(b["flow_vph"]),
                         "flow_after": round(s["flow_vph"]),
                         "speed_before_kmh": (round(sb, 1) if sb else None),
                         "speed_after_kmh": (round(ss, 1) if ss else None)})
    affected.sort(key=lambda r: -abs((r["speed_after_kmh"] or 0) - (r["speed_before_kmh"] or 0)))
    assumptions = (
        "Graph: OSM arterial ways (motorway..tertiary classes) within the modelled radius, "
        "junctions snapped to ~11 m cells plus "
        f"{n_connectors} short connector links at way endpoints (≤60 m endpoint-to-endpoint, "
        "≤30 m endpoint-to-node) where OSM fragments nearly touch; "
        "capacities/free-flow speeds by highway class (planning defaults, stated in code). "
        "Demand: gravity model between snapshot points (exp(-distance/8km)), volume calibrated "
        f"so baseline link v/c matches the measured TomTom congestion ratio ({target_vc if target_vc is None else round(target_vc,2)}); "
        "assignment by BPR functions + successive averages. "
        + (f"Closed road: {closed_label} (all its edges removed; traffic reroutes via the graph). " if closed_label else "")
        + (f"Demand surge: +{traffic_increase_pct}%. " if surge_mult != 1.0 else "")
        + "Areas with sparse OSM coverage will understate alternatives.")
    return {
        "city": snapshot.get("city"), "city_name": snapshot.get("city_name"),
        "scenario_type": scenario_type,
        "parameters": {"traffic_increase_pct": traffic_increase_pct,
                       "closed_road": closed_label, "road_name_query": road_name},
        "graph": {"ways": len({e['way'] for e in graph['edges'] if e['way'] >= 0}),
                  "edges": len(graph["edges"]), "junction_connectors": n_connectors,
                  "nodes": len(graph["nodes"]), "zones": len(zones),
                  "zones_dropped": dropped},
        "demand_served_fraction": {"baseline": round(base_served, 3), "scenario": round(scen_served, 3)},
        "baseline": base, "scenario": scen,
        "summary": {
            "vehicle_hours_delta_pct": (round(100 * (scen["vehicle_hours"] - base["vehicle_hours"]) / base["vehicle_hours"], 1)
                                        if base["vehicle_hours"] else None),
            "mean_speed_delta_kmh": (round(scen["mean_speed_kmh"] - base["mean_speed_kmh"], 1)
                                     if scen["mean_speed_kmh"] and base["mean_speed_kmh"] else None),
        },
        "top_affected_roads": affected[:8],
        "assumptions": assumptions, "label": LABEL,
        "source": "openstreetmap-overpass geometry + tomtom-traffic calibration (when configured) + snapshot zones",
    }
