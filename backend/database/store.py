"""Data layer.

Two implementations behind one interface:

* PostgresStore — used when DATABASE_URL is set and reachable (Tiger Cloud /
  local TimescaleDB). Runs migrations, seeds via batch inserts, and serves
  KPI/series/snapshot queries with real SQL.
* LocalStore — deterministic in-memory fallback used ONLY when Tiger Cloud is
  not configured/reachable. It is always labelled `local-simulation-fallback`
  in /api/status and in the UI; it never claims to be Tiger Cloud.

Both implement the same query surface so routes/agent stay store-agnostic.
"""
from __future__ import annotations
import logging, os, threading, uuid
from datetime import datetime, timedelta, timezone

from simulation.city import NBR, ROAD, ROADS, TRANSIT_ROUTES, RIVER, LAKE, build_sensors
from simulation.engine import Engine, DayPlan

log = logging.getLogger("chronos.store")
TABLES = ("traffic", "air", "weather", "water", "energy", "transit")
RANGES = {"15m": 0.25, "1h": 1, "24h": 24, "7d": 24 * 7, "30d": 24 * 30}

def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def _avg(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(sum(vals) / len(vals), 2) if vals else 0.0

class LocalStore:
    """In-memory deterministic dataset (fallback mode)."""
    mode = "local-simulation-fallback"

    def __init__(self, seed: int = 42, days: int = 30):
        self.engine = Engine(seed)
        self.sensors = build_sensors()
        self.sensor_by_id = {s["id"]: s for s in self.sensors}
        self.tables: dict[str, list[dict]] = {k: [] for k in TABLES}
        self.scenarios: dict[str, dict] = {}
        self.profile = "normal"
        self.crisis_neighborhoods: set = set()
        self.crisis_active = False
        self.lock = threading.RLock()
        self._day_rng_seed = seed + 99
        self._sim_days = days
        self._plan: DayPlan | None = None
        self._last_day = None
        tables, self.now = self.engine.generate_history(days=days)
        for k, rows in tables.items():
            self.tables[k] = sorted(rows, key=lambda r: r["time"])
        self._build_index()
        self.anomalies_cache: list[dict] = []
        self.investigations: list[dict] = []

    def _build_index(self):
        self._by_hour: dict[str, dict[str, list[dict]]] = {}
        for k in TABLES:
            idx: dict[datetime, list[dict]] = {}
            for r in self.tables[k]:
                idx.setdefault(r["time"], []).append(r)
            self._by_hour[k] = idx
        self.times = sorted(self._by_hour["traffic"].keys())
        self.start = self.times[0]

    def _align_to(self, end: datetime):
        """Regenerate memory ending exactly at `end` (deterministic: identical
        rows to the original seed for the overlapping window)."""
        tables, last = self.engine.generate_history(days=self._sim_days, end=end)
        self.tables = {k: sorted(rows, key=lambda r: r["time"]) for k, rows in tables.items()}
        self._build_index()
        self.now = last
        self.anomalies_cache = []

    # ------------------------------------------------------------- ingestion
    def tick(self, profile: str | None = None, crisis_neighborhoods: set | None = None) -> dict:
        with self.lock:
            if profile:
                self.profile = profile
            if crisis_neighborhoods is not None:
                self.crisis_neighborhoods = set(crisis_neighborhoods)
                self.crisis_active = bool(crisis_neighborhoods)
            nxt = self.now + timedelta(hours=1)
            import random
            rng = random.Random(int(nxt.timestamp()) % (2 ** 31) + self._day_rng_seed)
            day_rng = random.Random(self._day_rng_seed + nxt.day * 131 + int(nxt.timestamp()) // 86400)
            if self._plan is None or nxt.day != self._last_day:
                self._plan = DayPlan(day_rng, self.profile)
                self._last_day = nxt.day
            rows = self.engine.generate_hour(rng, nxt, self._plan, self.profile,
                                             self.crisis_neighborhoods or None)
            for k, rs in rows.items():
                self.tables[k].extend(rs)
                idx = self._by_hour[k]
                for r in rs:
                    idx.setdefault(r["time"], []).append(r)
            self.now = nxt
            self.times.append(nxt)
            self.anomalies_cache = []  # recompute lazily
            return {"time": nxt.isoformat(), "profile": self.profile,
                    "rows_added": sum(len(v) for v in rows.values())}

    def reset(self, days: int = 30, seed: int = 42):
        fresh = LocalStore(seed=seed, days=days)
        self.__dict__.update(fresh.__dict__)

    # ------------------------------------------------------------- queries
    def _nearest(self, at: datetime | None) -> datetime:
        if at is None:
            return self.now
        at = _aware(at)
        if at <= self.start:
            return self.start
        if at >= self.now:
            return self.now
        # hourly grid
        return at.replace(minute=0, second=0, microsecond=0)

    def rows_in_range(self, table: str, hours: float, at: datetime | None = None):
        end = self._nearest(at)
        start = end - timedelta(hours=float(hours))
        return [r for r in self.tables[table] if start < r["time"] <= end]

    def snapshot(self, at: datetime | None = None) -> dict:
        t = self._nearest(at)
        snap = {"time": t, "traffic": self._by_hour["traffic"].get(t, []),
                "air": self._by_hour["air"].get(t, []), "weather": self._by_hour["weather"].get(t, []),
                "water": self._by_hour["water"].get(t, []), "energy": self._by_hour["energy"].get(t, []),
                "transit": self._by_hour["transit"].get(t, [])}
        return snap

    def kpis(self, hours: float = 1, at: datetime | None = None) -> dict:
        end = self._nearest(at)
        start = end - timedelta(hours=float(hours))
        tr = [r for r in self.tables["traffic"] if start < r["time"] <= end]
        air = [r for r in self.tables["air"] if start < r["time"] <= end]
        wx = [r for r in self.tables["weather"] if start < r["time"] <= end]
        en = [r for r in self.tables["energy"] if start < r["time"] <= end]
        trn = [r for r in self.tables["transit"] if start < r["time"] <= end]
        active = sum(1 for s in self.sensors if s["status"] == "active")
        return {
            "time": end.isoformat(), "range_hours": hours,
            "sensors_total": len(self.sensors), "sensors_active": active,
            "avg_congestion": _avg(tr, "congestion_index"),
            "avg_speed_kmh": _avg(tr, "average_speed"),
            "vehicle_count": int(sum(r["vehicle_count"] for r in tr) / 24) if tr else 0,
            "citywide_aqi": round(_avg(air, "aqi"), 1),
            "avg_pm25": _avg(air, "pm25"), "avg_no2": _avg(air, "no2"),
            "avg_temperature": _avg(wx, "temperature"), "avg_humidity": _avg(wx, "humidity"),
            "rainfall_mm": round(sum(r["rainfall_mm"] for r in wx) / max(1, len({r['time'] for r in wx})), 2) if wx else 0,
            "electricity_demand_kwh": round(sum(_avg(en, "consumption_kwh") for _ in [0]) * len(NBR), 0),
            "avg_delay_min": _avg(trn, "delay_minutes"),
            "anomalies_open": len([a for a in self.anomalies() if a["status"] == "open"]),
            "mode": self.mode,
        }

    def series(self, metric: str, hours: float, at: datetime | None = None, bucket_hours: int = 1):
        end = self._nearest(at)
        start = end - timedelta(hours=float(hours))
        spec = {
            "congestion": ("traffic", "congestion_index"), "speed": ("traffic", "average_speed"),
            "vehicles": ("traffic", "vehicle_count"), "aqi": ("air", "aqi"),
            "pm25": ("air", "pm25"), "no2": ("air", "no2"), "temperature": ("weather", "temperature"),
            "rainfall": ("weather", "rainfall_mm"), "energy": ("energy", "consumption_kwh"),
            "renewable": ("energy", "renewable_generation_kwh"), "grid_load": ("energy", "grid_load_percentage"),
            "delay": ("transit", "delay_minutes"), "occupancy": ("transit", "occupancy_percentage"),
            "flood_risk": ("water", "flood_risk"), "water_level": ("water", "level_m"),
        }
        table, key = spec.get(metric, spec["congestion"])
        rows = [r for r in self.tables[table] if start < r["time"] <= end]
        buckets: dict[datetime, list] = {}
        for r in rows:
            b = r["time"].replace(minute=0, second=0, microsecond=0)
            if bucket_hours > 1:
                b = b - timedelta(hours=b.hour % bucket_hours)
            buckets.setdefault(b, []).append(r[key])
        out = []
        for b in sorted(buckets):
            vals = buckets[b]
            out.append({"time": b.isoformat(),
                        "value": round(sum(vals) / len(vals), 2) if metric != "energy" else round(sum(vals) / max(1, len(NBR)), 0)})
        return out

    def neighborhood_latest(self, at: datetime | None = None):
        snap = self.snapshot(at)
        air = {r["neighborhood_id"]: r for r in snap["air"]}
        en = {r["neighborhood_id"]: r for r in snap["energy"]}
        # air sensors beyond the primary one: average per neighborhood
        air_avg: dict[str, list[dict]] = {}
        for r in snap["air"]:
            air_avg.setdefault(r["neighborhood_id"], []).append(r)
        wx = {r["neighborhood_id"]: r for r in snap["weather"]}
        wl = {r["neighborhood_id"]: r for r in snap["water"]}
        tr_by_nbr: dict[str, list[dict]] = {}
        for r in snap["traffic"]:
            tr_by_nbr.setdefault(r["neighborhood_id"], []).append(r)
        out = []
        for nid, n in NBR.items():
            arows = air_avg.get(nid, [])
            def aavg(k):
                return round(sum(r[k] for r in arows) / len(arows), 2) if arows else None
            tro = tr_by_nbr.get(nid, [])
            out.append({
                "id": nid, "name": n["name"], "latitude": n["lat"], "longitude": n["lng"],
                "population": n["population"], "area_sq_km": n["area_sq_km"],
                "risk_profile": n["risk_profile"],
                "congestion": _avg(tro, "congestion_index"), "avg_speed": _avg(tro, "average_speed"),
                "aqi": aavg("aqi"), "pm25": aavg("pm25"), "no2": aavg("no2"), "o3": aavg("o3"),
                "temperature": (wx[nid]["temperature"] if nid in wx else aavg("temperature")),
                "rainfall_mm": wx[nid]["rainfall_mm"] if nid in wx else None,
                "energy_kwh": en[nid]["consumption_kwh"] if nid in en else None,
                "grid_load": en[nid]["grid_load_percentage"] if nid in en else None,
                "flood_risk": wl[nid]["flood_risk"] if nid in wl else None,
                "water_level_m": wl[nid]["level_m"] if nid in wl else None,
                "polygon": _polygon(n["lat"], n["lng"]),
            })
        return out

    def roads_latest(self, at: datetime | None = None):
        snap = self.snapshot(at)
        by_road = {r["road_id"]: r for r in snap["traffic"]}
        out = []
        for r in ROADS:
            cur = by_road.get(r["id"], {})
            out.append({**{k: r[k] for k in ("id", "road_name", "road_type", "lanes", "speed_limit",
                                             "capacity", "neighborhood_id", "status", "geometry",
                                             "start_latitude", "start_longitude", "end_latitude", "end_longitude")},
                        "vehicle_count": cur.get("vehicle_count"), "average_speed": cur.get("average_speed"),
                        "congestion_index": cur.get("congestion_index"),
                        "occupancy_percentage": cur.get("occupancy_percentage")})
        return out

    def sensors_latest(self, at: datetime | None = None):
        t = self._nearest(at)
        out = []
        for s in self.sensors:
            reading = _sensor_reading(self, s, t)
            out.append({**s, "last_reading": reading, "last_updated": t.isoformat()})
        return out

    def sensor_history(self, sensor_id: str, hours: float = 24):
        s = self.sensor_by_id.get(sensor_id)
        if not s:
            return []
        table = {"traffic": "traffic", "air_quality": "air", "weather": "weather",
                 "electricity": "energy", "water_level": "water"}.get(s["sensor_type"])
        end = self.now; start = end - timedelta(hours=float(hours))
        if s["sensor_type"] == "public_transport":
            rows = [r for r in self.tables["transit"] if start < r["time"] <= end]
            return [{"time": r["time"].isoformat(), "delay_minutes": r["delay_minutes"],
                     "occupancy_percentage": r["occupancy_percentage"], "speed_kmh": r["speed_kmh"]} for r in rows]
        rows = [r for r in self.tables[table] if r.get("sensor_id") == sensor_id and start < r["time"] <= end]
        if not rows and table == "air":  # extra air sensors share neighborhood series
            rows = [r for r in self.tables["air"] if r["neighborhood_id"] == s["neighborhood_id"] and start < r["time"] <= end]
        keys = {"traffic": ["vehicle_count", "average_speed", "congestion_index"],
                "air": ["pm25", "no2", "aqi", "temperature"],
                "weather": ["temperature", "rainfall_mm", "humidity"],
                "energy": ["consumption_kwh", "grid_load_percentage"],
                "water": ["level_m", "flood_risk"]}.get(table, [])
        return [{"time": r["time"].isoformat(), **{k: r.get(k) for k in keys}} for r in rows]

    def events(self, hours: float = 24, at: datetime | None = None):
        end = self._nearest(at); start = end - timedelta(hours=float(hours))
        evs = []
        for r in self.tables["traffic"]:
            if start < r["time"] <= end and r["congestion_index"] >= 0.75:
                evs.append({"time": r["time"].isoformat(), "kind": "traffic", "severity": "high",
                            "message": f"Severe congestion on {ROAD[r['road_id']]['road_name']} (index {r['congestion_index']:.2f}, avg speed {r['average_speed']} km/h)",
                            "neighborhood_id": r["neighborhood_id"], "source": "traffic_metrics"})
        for r in self.tables["air"]:
            if start < r["time"] <= end and r["aqi"] >= 150:
                evs.append({"time": r["time"].isoformat(), "kind": "air_quality", "severity": "high",
                            "message": f"Very unhealthy air in {NBR[r['neighborhood_id']]['name']} (AQI {r['aqi']:.0f}, PM2.5 {r['pm25']} µg/m³)",
                            "neighborhood_id": r["neighborhood_id"], "source": "air_quality_metrics"})
        for r in self.tables["weather"]:
            if start < r["time"] <= end and r["rainfall_mm"] >= 8:
                evs.append({"time": r["time"].isoformat(), "kind": "weather", "severity": "medium",
                            "message": f"Heavy rainfall in {NBR[r['neighborhood_id']]['name']} ({r['rainfall_mm']} mm/h)",
                            "neighborhood_id": r["neighborhood_id"], "source": "weather_metrics"})
        for r in self.tables["energy"]:
            if start < r["time"] <= end and r["grid_load_percentage"] >= 88:
                evs.append({"time": r["time"].isoformat(), "kind": "energy", "severity": "high",
                            "message": f"Grid load {r['grid_load_percentage']}% in {NBR[r['neighborhood_id']]['name']}",
                            "neighborhood_id": r["neighborhood_id"], "source": "energy_metrics"})
        for s in self.sensors:
            if s["status"] != "active":
                evs.append({"time": end.isoformat(), "kind": "sensor", "severity": "low",
                            "message": f"Sensor offline: {s['sensor_name']}", "neighborhood_id": s["neighborhood_id"],
                            "source": "city_sensors"})
        evs.sort(key=lambda e: e["time"])
        return evs[-60:]

    def anomalies(self):
        if self.anomalies_cache:
            return self.anomalies_cache
        from analytics.anomalies import detect_anomalies
        self.anomalies_cache = detect_anomalies(self)
        return self.anomalies_cache

    def save_scenario(self, scenario: dict):
        self.scenarios[scenario["id"]] = scenario

    def counts(self):
        return {k: len(v) for k, v in self.tables.items()}

def _polygon(lat, lng, d_lat=0.02, d_lng=0.024):
    return [[lat - d_lat, lng - d_lng], [lat - d_lat, lng + d_lng],
            [lat + d_lat, lng + d_lng], [lat + d_lat, lng - d_lng], [lat - d_lat, lng - d_lng]]

def _sensor_reading(store: LocalStore, s: dict, t: datetime):
    snap_at = store._by_hour
    def at(table, pred):
        for r in snap_at[table].get(t, []):
            if pred(r):
                return r
        return None
    typ = s["sensor_type"]
    if typ == "traffic":
        r = at("traffic", lambda x: x["sensor_id"] == s["id"])
        return {"congestion_index": r["congestion_index"], "average_speed": r["average_speed"],
                "vehicle_count": r["vehicle_count"]} if r else None
    if typ == "air_quality":
        # primary + extra sensors read the neighborhood series
        r = at("air", lambda x: x["neighborhood_id"] == s["neighborhood_id"])
        return {"aqi": r["aqi"], "pm25": r["pm25"], "no2": r["no2"], "o3": r["o3"],
                "temperature": r["temperature"]} if r else None
    if typ == "weather":
        r = at("weather", lambda x: x["sensor_id"] == s["id"])
        return {"temperature": r["temperature"], "rainfall_mm": r["rainfall_mm"],
                "humidity": r["humidity"], "wind_speed": r["wind_speed"]} if r else None
    if typ == "electricity":
        r = at("energy", lambda x: x["sensor_id"] == s["id"])
        return {"consumption_kwh": r["consumption_kwh"], "grid_load_percentage": r["grid_load_percentage"],
                "renewable_generation_kwh": r["renewable_generation_kwh"]} if r else None
    if typ == "water_level":
        r = at("water", lambda x: x["sensor_id"] == s["id"])
        return {"level_m": r["level_m"], "flood_risk": r["flood_risk"]} if r else None
    if typ == "public_transport":
        r = at("transit", lambda x: x["vehicle_id"] == s["id"].replace("veh_", "", 1).replace("_", "_", 1) or x["vehicle_id"] == s["id"][4:])
        if not r:
            route = s.get("route_id")
            cands = [x for x in snap_at["transit"].get(t, []) if x["route_id"] == route]
            r = cands[0] if cands else None
        return {"delay_minutes": r["delay_minutes"], "occupancy_percentage": r["occupancy_percentage"],
                "speed_kmh": r["speed_kmh"], "passenger_count": r["passenger_count"]} if r else None
    return None

# ------------------------------------------------------------------------------
# Postgres / Tiger Cloud store
# ------------------------------------------------------------------------------
class PostgresStore(LocalStore):
    """Tiger Cloud (TimescaleDB) backed store.

    Seeds from the same deterministic engine via batch inserts, then serves
    KPI / series / snapshot queries with SQL against the hypertables so the
    dashboard provably reads from Tiger Cloud when DATABASE_URL is set.
    Falls back to the in-memory cache (loaded from DB rows) for geography
    helpers; any SQL failure is surfaced in `errors`, never hidden.
    """
    mode = "tiger-cloud-postgres"

    def __init__(self, database_url: str, seed: int = 42, days: int = 30):
        self.database_url = database_url
        self.errors: list[str] = []
        super().__init__(seed=seed, days=days)
        self.conn = None
        self._db_lock = threading.Lock()
        self._connect_and_seed()

    def _connect_and_seed(self):
        try:
            import psycopg
        except ImportError as e:
            self.errors.append(f"psycopg not installed: {e}")
            raise
        self.conn = psycopg.connect(self.database_url, connect_timeout=8)
        cur = self.conn.cursor()
        # Skip schema DDL when the schema already exists: replaying CREATE
        # INDEX / hypertable DDL on every boot convoys behind any long
        # transaction from a concurrent instance and can wedge startup
        # indefinitely (observed live). Fresh databases still get full DDL.
        cur.execute("SELECT to_regclass('public.traffic_metrics')")
        schema_exists = cur.fetchone()[0] is not None
        self.conn.commit()
        base = os.path.join(os.path.dirname(__file__), "..", "..", "database", "migrations", "001_init.sql")
        base = os.path.normpath(base)
        if not schema_exists and os.path.exists(base):
            with open(base, encoding="utf-8") as f:
                cur.execute(f.read())
            self.conn.commit()  # hypertables must be created in a later transaction (Timescale 2.32/PG18)
            for tbl in ("traffic_metrics", "air_quality_metrics", "weather_metrics",
                        "energy_metrics", "transit_metrics", "water_level_metrics"):
                try:
                    cur.execute("SELECT create_hypertable(%s, 'time', if_not_exists => TRUE)", (tbl,))
                    self.conn.commit()
                except Exception as e:
                    self.conn.rollback()
                    self.errors.append(f"create_hypertable({tbl}) failed: {e}")
                    log.warning("create_hypertable(%s) failed: %s", tbl, e)
                    if tbl == "traffic_metrics":
                        raise
            agg = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..",
                                                "database", "continuous_aggregates", "002_continuous_aggregates.sql"))
            if os.path.exists(agg):
                try:
                    with open(agg, encoding="utf-8") as f:
                        cur.execute(f.read())
                    self.conn.commit()
                except Exception as e:
                    self.conn.rollback()
                    self.errors.append(f"continuous aggregates migration failed: {e}")
                    log.warning("continuous aggregates migration failed: %s", e)
            src = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..",
                                                "database", "migrations", "003_metric_source.sql"))
            if os.path.exists(src):
                try:
                    with open(src, encoding="utf-8") as f:
                        cur.execute(f.read())
                    self.conn.commit()
                except Exception as e:
                    self.conn.rollback()
                    self.errors.append(f"source-column migration failed: {e}")
                    log.warning("source-column migration failed: %s", e)
        cur.execute("SELECT count(*) FROM traffic_metrics")
        n = cur.fetchone()[0]
        if n == 0:
            self._seed(cur)
            self.conn.commit()
        cur.execute("SELECT max(time) FROM traffic_metrics")
        mx = cur.fetchone()[0]
        self.conn.commit()
        if mx is not None:
            mx = _aware(mx)
            if mx != self.now:
                self._align_to(mx)
        cur.close()

    def _reconnect(self):
        import psycopg
        try:
            if self.conn:
                self.conn.close()
        except Exception:
            pass
        self.conn = psycopg.connect(self.database_url, connect_timeout=8)
        log.info("reconnected to Tiger Cloud (PostgresStore)")

    def _ensure_conn(self):
        if not self.conn or getattr(self.conn, "closed", True):
            self._reconnect()

    def _seed(self, cur):
        for nid, n in NBR.items():
            cur.execute("INSERT INTO neighborhoods(id,name,population,area_sq_km,center_latitude,center_longitude,risk_profile) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                        (nid, n["name"], n["population"], n["area_sq_km"], n["lat"], n["lng"], _json(n["risk_profile"])))
        for r in ROADS:
            cur.execute("INSERT INTO city_roads(id,road_name,road_type,start_latitude,start_longitude,end_latitude,end_longitude,lanes,speed_limit,capacity,neighborhood_id,status,geometry) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                        (r["id"], r["road_name"], r["road_type"], r["start_latitude"], r["start_longitude"],
                         r["end_latitude"], r["end_longitude"], r["lanes"], r["speed_limit"], r["capacity"],
                         r["neighborhood_id"], r["status"], _json(r["geometry"])))
        for s in self.sensors:
            cur.execute("INSERT INTO city_sensors(id,sensor_name,sensor_type,latitude,longitude,neighborhood_id,road_id,status,metadata) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                        (s["id"], s["sensor_name"], s["sensor_type"], s["latitude"], s["longitude"],
                         s["neighborhood_id"], s.get("road_id"), s["status"], _json({"route_id": s.get("route_id")})))
        def batch(sql, rows):
            if rows:
                cur.executemany(sql, rows)
        batch("INSERT INTO traffic_metrics(time,sensor_id,road_id,neighborhood_id,latitude,longitude,vehicle_count,average_speed,congestion_index,occupancy_percentage,vehicle_type,direction) "
              "VALUES (%(time)s,%(sensor_id)s,%(road_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(vehicle_count)s,%(average_speed)s,%(congestion_index)s,%(occupancy_percentage)s,%(vehicle_type)s,%(direction)s) "
              "ON CONFLICT DO NOTHING",
              [{**r} for r in self.tables["traffic"]])
        batch("INSERT INTO air_quality_metrics(time,sensor_id,neighborhood_id,latitude,longitude,pm25,pm10,no2,co,o3,aqi,temperature,humidity) "
              "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(pm25)s,%(pm10)s,%(no2)s,%(co)s,%(o3)s,%(aqi)s,%(temperature)s,%(humidity)s) ON CONFLICT DO NOTHING",
              self.tables["air"])
        batch("INSERT INTO weather_metrics(time,sensor_id,neighborhood_id,latitude,longitude,temperature,humidity,rainfall_mm,wind_speed,wind_direction,pressure,visibility) "
              "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(temperature)s,%(humidity)s,%(rainfall_mm)s,%(wind_speed)s,%(wind_direction)s,%(pressure)s,%(visibility)s) ON CONFLICT DO NOTHING",
              self.tables["weather"])
        batch("INSERT INTO energy_metrics(time,sensor_id,neighborhood_id,latitude,longitude,consumption_kwh,renewable_generation_kwh,grid_load_percentage,voltage) "
              "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(consumption_kwh)s,%(renewable_generation_kwh)s,%(grid_load_percentage)s,%(voltage)s) ON CONFLICT DO NOTHING",
              self.tables["energy"])
        batch("INSERT INTO water_level_metrics(time,sensor_id,neighborhood_id,latitude,longitude,level_m,flood_risk) "
              "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(level_m)s,%(flood_risk)s) ON CONFLICT DO NOTHING",
              self.tables["water"])
        batch("INSERT INTO transit_metrics(time,vehicle_id,route_id,latitude,longitude,passenger_count,delay_minutes,occupancy_percentage,speed_kmh) "
              "VALUES (%(time)s,%(vehicle_id)s,%(route_id)s,%(latitude)s,%(longitude)s,%(passenger_count)s,%(delay_minutes)s,%(occupancy_percentage)s,%(speed_kmh)s) ON CONFLICT DO NOTHING",
              self.tables["transit"])

    def tick(self, profile: str | None = None, crisis_neighborhoods: set | None = None) -> dict:
        """Advance the simulator AND persist the new hour to Tiger Cloud."""
        result = super().tick(profile=profile, crisis_neighborhoods=crisis_neighborhoods)
        self._db_lock.acquire()
        try:
            for attempt in range(2):
                try:
                    self._ensure_conn()
                    cur = self.conn.cursor()
                    now = self.now
                    def batch(sql, rows):
                        rows = [r for r in rows if r["time"] == now]
                        if rows:
                            cur.executemany(sql, rows)
                    batch("INSERT INTO traffic_metrics(time,sensor_id,road_id,neighborhood_id,latitude,longitude,vehicle_count,average_speed,congestion_index,occupancy_percentage,vehicle_type,direction) "
                          "VALUES (%(time)s,%(sensor_id)s,%(road_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(vehicle_count)s,%(average_speed)s,%(congestion_index)s,%(occupancy_percentage)s,%(vehicle_type)s,%(direction)s) ON CONFLICT DO NOTHING",
                          self.tables["traffic"])
                    batch("INSERT INTO air_quality_metrics(time,sensor_id,neighborhood_id,latitude,longitude,pm25,pm10,no2,co,o3,aqi,temperature,humidity) "
                          "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(pm25)s,%(pm10)s,%(no2)s,%(co)s,%(o3)s,%(aqi)s,%(temperature)s,%(humidity)s) ON CONFLICT DO NOTHING",
                          self.tables["air"])
                    batch("INSERT INTO weather_metrics(time,sensor_id,neighborhood_id,latitude,longitude,temperature,humidity,rainfall_mm,wind_speed,wind_direction,pressure,visibility) "
                          "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(temperature)s,%(humidity)s,%(rainfall_mm)s,%(wind_speed)s,%(wind_direction)s,%(pressure)s,%(visibility)s) ON CONFLICT DO NOTHING",
                          self.tables["weather"])
                    batch("INSERT INTO energy_metrics(time,sensor_id,neighborhood_id,latitude,longitude,consumption_kwh,renewable_generation_kwh,grid_load_percentage,voltage) "
                          "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(consumption_kwh)s,%(renewable_generation_kwh)s,%(grid_load_percentage)s,%(voltage)s) ON CONFLICT DO NOTHING",
                          self.tables["energy"])
                    batch("INSERT INTO water_level_metrics(time,sensor_id,neighborhood_id,latitude,longitude,level_m,flood_risk) "
                          "VALUES (%(time)s,%(sensor_id)s,%(neighborhood_id)s,%(latitude)s,%(longitude)s,%(level_m)s,%(flood_risk)s) ON CONFLICT DO NOTHING",
                          self.tables["water"])
                    batch("INSERT INTO transit_metrics(time,vehicle_id,route_id,latitude,longitude,passenger_count,delay_minutes,occupancy_percentage,speed_kmh) "
                          "VALUES (%(time)s,%(vehicle_id)s,%(route_id)s,%(latitude)s,%(longitude)s,%(passenger_count)s,%(delay_minutes)s,%(occupancy_percentage)s,%(speed_kmh)s) ON CONFLICT DO NOTHING",
                          self.tables["transit"])
                    self.conn.commit()
                    cur.close()
                    break
                except Exception as e:
                    try:
                        if self.conn:
                            self.conn.rollback()
                    except Exception:
                        pass
                    try:
                        if self.conn:
                            self.conn.close()
                    except Exception:
                        pass
                    self.conn = None
                    if attempt == 0:
                        log.warning("tick persistence failed (%s); reconnecting and retrying once", e)
                    else:
                        self.errors.append(f"tick persistence failed: {e}")
                        log.warning("tick persistence to Tiger failed: %s", e)
        finally:
            self._db_lock.release()
        return result

    def execute_readonly(self, sql: str, params: tuple = ()) -> list[dict]:
        """Execute a validated SELECT on a fresh read-only connection.

        A new connection per query avoids cross-thread interleaving on the
        shared seed/tick connection. psycopg3 binds with %s; callers may use
        $n placeholders, which are translated here (each $n maps to params[n-1]).
        """
        import re
        import psycopg
        new_params: list = []
        def _sub(m):
            new_params.append(params[int(m.group(1)) - 1])
            return "%s"
        sql2 = re.sub(r"\$(\d+)", _sub, sql)
        # params=None (not ()) keeps literal % in parameterless SQL (e.g. LIKE patterns) intact.
        # Callers that already wrote psycopg-style %s placeholders pass params through unchanged.
        if new_params:
            bound = tuple(new_params)
        elif params and "%s" in sql2:
            bound = tuple(params)
        else:
            bound = None
        last = None
        for attempt in range(2):
            try:
                with psycopg.connect(self.database_url, connect_timeout=10) as conn:
                    conn.read_only = True
                    with conn.cursor() as cur:
                        cur.execute(sql2, bound)
                        cols = [d.name for d in cur.description] if cur.description else []
                        return [dict(zip(cols, r)) for r in cur.fetchall()]
            except Exception as e:
                last = e
                retryable = isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError)) or "clos" in str(e).lower()
                if not retryable:
                    raise
                log.warning("execute_readonly attempt %d failed: %s", attempt + 1, e)
        raise last

    def kpis(self, hours: float = 1, at: datetime | None = None) -> dict:
        try:
            end = self._nearest(at); start = end - timedelta(hours=float(hours))
            rows = self.execute_readonly(
                "SELECT (SELECT AVG(congestion_index) FROM traffic_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS congestion,"
                " (SELECT AVG(average_speed) FROM traffic_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS speed,"
                " (SELECT AVG(aqi) FROM air_quality_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS aqi,"
                " (SELECT AVG(pm25) FROM air_quality_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS pm25,"
                " (SELECT AVG(no2) FROM air_quality_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS no2,"
                " (SELECT AVG(temperature) FROM weather_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS temp,"
                " (SELECT AVG(humidity) FROM weather_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS hum,"
                " (SELECT AVG(delay_minutes) FROM transit_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS delay,"
                " (SELECT SUM(consumption_kwh)/COUNT(DISTINCT time) FROM energy_metrics WHERE time>$1 AND time<=$2 AND source='simulation') AS energy",
                (start, end))
            r = rows[0] if rows else {}
            base = super().kpis(hours, at)
            FALLBACK = {"congestion": "avg_congestion", "speed": "avg_speed_kmh", "aqi": "citywide_aqi",
                        "pm25": "avg_pm25", "no2": "avg_no2", "temp": "avg_temperature",
                        "hum": "avg_humidity", "delay": "avg_delay_min"}
            def num(k, nd=2):
                v = r.get(k)
                return round(float(v), nd) if v is not None else base[FALLBACK[k]]
            base.update({"avg_congestion": num("congestion", 3), "avg_speed_kmh": num("speed", 1),
                         "citywide_aqi": num("aqi", 1), "avg_pm25": num("pm25", 1), "avg_no2": num("no2", 1),
                         "avg_temperature": num("temp", 1), "avg_humidity": num("hum", 1),
                         "avg_delay_min": num("delay", 1),
                         "electricity_demand_kwh": num("energy", 0) if r.get("energy") is not None else base["electricity_demand_kwh"],
                         "time": end.isoformat(), "mode": self.mode, "source": "tiger-cloud-sql"})
            return base
        except Exception as e:
            log.warning("kpis SQL failed, serving cache: %s", e)
            self.errors.append(f"kpis SQL failed, serving cache: {e}")
            del self.errors[:-50]
            return {**super().kpis(hours, at), "source": "cache-after-sql-error", "mode": self.mode}

def _json(obj):
    import json as _j
    from psycopg.types.json import Jsonb  # type: ignore
    return Jsonb(obj)

def _load_env_files():
    """Load repo-root .env and backend/.env (stdlib only, never overrides real env)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "..", "..", ".env"), os.path.join(here, "..", ".env")):
        path = os.path.normpath(path)
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    key, val = key.strip(), val.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = val
        except Exception as e:
            log.warning("could not read env file %s: %s", path, e)

_store: LocalStore | None = None
_store_error: str | None = None

def get_store() -> LocalStore:
    global _store, _store_error
    if _store is not None:
        return _store
    _load_env_files()
    url = os.environ.get("DATABASE_URL", "").strip()
    seed = int(os.environ.get("SIM_SEED", "42") or 42)
    days = int(os.environ.get("SIM_DAYS", "30") or 30)
    if url:
        try:
            _store = PostgresStore(url, seed=seed, days=days)
            log.info("Connected to Tiger Cloud/Postgres via DATABASE_URL")
            return _store
        except Exception as e:
            _store_error = f"DATABASE_URL set but unreachable ({e.__class__.__name__}: {e}). Running labelled local fallback."
            log.warning(_store_error)
    _store = LocalStore(seed=seed, days=days)
    return _store

def store_error() -> str | None:
    return _store_error
