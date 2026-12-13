"""Deterministic NOVA CITY simulation engine.

Generates hourly, timestamped observations for 30+ days with rush hours,
weekend effects, rainfall episodes, heatwaves and cross-variable coupling
(traffic -> pollution, rain -> slower speeds + higher water, heat -> energy,
transit delay <-> congestion). All relationships are transparent modelling
assumptions (see docs/simulation-models.md), NOT validated causal claims.

Profiles: normal | heavy_traffic | heavy_rainfall | heatwave |
          energy_spike | combined_crisis
"""
from __future__ import annotations
import math, random
from datetime import datetime, timedelta, timezone

from simulation.city import NBR, ROAD, ROADS, TRANSIT_ROUTES

PROFILES = ["normal", "heavy_traffic", "heavy_rainfall", "heatwave", "energy_spike", "combined_crisis"]

def _rush(h: float) -> float:
    return math.exp(-((h - 8.5) ** 2) / 3.5) * 0.9 + math.exp(-((h - 18.0) ** 2) / 4.5) * 1.0

def aqi_from_pm25(pm25: float) -> float:
    """US EPA AQI for PM2.5 (disclosed standard used by CHRONOS)."""
    bp = [(0, 12, 0, 50), (12.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
          (55.5, 150.4, 151, 200), (150.5, 250.4, 201, 300), (250.5, 500.4, 301, 500)]
    for lo, hi, alo, ahi in bp:
        if pm25 <= hi:
            return alo + (ahi - alo) * (pm25 - lo) / max(hi - lo, 1e-9)
    return 500.0

class DayPlan:
    """Per-day deterministic weather/event plan derived from the RNG stream."""
    def __init__(self, rng: random.Random, profile: str):
        self.rain_day = rng.random() < (0.85 if profile in ("heavy_rainfall", "combined_crisis") else 0.28)
        self.rain_start = rng.uniform(0, 18)
        self.rain_len = rng.uniform(3, 9)
        self.rain_intensity = rng.uniform(2, 14) if profile in ("heavy_rainfall", "combined_crisis") else rng.uniform(0.5, 6)
        self.heatwave = profile == "heatwave" or rng.random() < 0.08
        self.traffic_day_boost = rng.uniform(0.85, 1.2)
        if profile == "heavy_traffic":
            self.traffic_day_boost *= 1.5
        if profile == "combined_crisis":
            self.traffic_day_boost *= 1.65

    def rain_at(self, hour: float) -> float:
        if not self.rain_day:
            return 0.0
        d = abs(hour - (self.rain_start + self.rain_len / 2))
        return max(0.0, self.rain_intensity * math.exp(-(d ** 2) / (self.rain_len ** 2 / 4 + 1)))

class Engine:
    def __init__(self, seed: int = 42):
        self.seed = seed

    def generate_hour(self, rng: random.Random, ts: datetime, plan: DayPlan, profile: str,
                      crisis_neighborhoods: set | None = None) -> dict:
        """Return one hour of observations for every series."""
        h = ts.hour + ts.minute / 60.0
        weekend = ts.weekday() >= 5
        rush = _rush(h) * (0.45 if weekend else 1.0)
        rain = plan.rain_at(h)
        temp_base = 27 + 5.5 * math.sin((h - 9) / 24 * 2 * math.pi) + (6 if plan.heatwave else 0) + rng.uniform(-1.2, 1.2)
        humidity = max(18, min(96, 62 - (temp_base - 27) * 1.6 + rain * 2.2 + rng.uniform(-4, 4)))
        wind = max(0.5, rng.gauss(9, 3.5))
        crisis = set(crisis_neighborhoods or [])

        traffic, air, weather, energy, water, transit = [], [], [], [], [], []

        # ---- roads / traffic
        nbr_congestion: dict[str, list[float]] = {}
        for r in ROADS:
            type_factor = {"expressway": 1.25, "arterial": 1.0, "collector": 0.62, "local": 0.4}[r["road_type"]]
            nbr = r["neighborhood_id"]
            crisis_boost = 1.7 if (profile == "combined_crisis" and nbr in crisis) else 1.0
            rain_speed_factor = 1 - min(0.45, rain * 0.03)
            demand = r["capacity"] * 0.62 * type_factor * (0.35 + rush) * plan.traffic_day_boost * crisis_boost
            demand *= (0.55 if weekend and r["road_type"] in ("arterial", "expressway") else 1.0)
            demand *= rng.uniform(0.88, 1.14)
            v_c = demand / r["capacity"]
            congestion = min(0.99, (v_c ** 1.7) * 0.82 + rng.uniform(0, 0.05))
            if rain > 1:
                congestion = min(0.99, congestion * (1 + rain * 0.02))
            speed = r["speed_limit"] * (1 - 0.62 * congestion) * rain_speed_factor * rng.uniform(0.92, 1.05)
            traffic.append({
                "time": ts, "sensor_id": f"traf_{r['id']}", "road_id": r["id"],
                "neighborhood_id": nbr, "latitude": r["geometry"][1][0], "longitude": r["geometry"][1][1],
                "vehicle_count": int(demand), "average_speed": round(max(3.0, speed), 1),
                "congestion_index": round(congestion, 3),
                "occupancy_percentage": round(min(98, congestion * 100 * rng.uniform(0.85, 1.05)), 1),
                "vehicle_type": "mixed", "direction": "both",
            })
            nbr_congestion.setdefault(nbr, []).append(congestion)
            for other in r["neighbors"]:
                if other != nbr:
                    nbr_congestion.setdefault(other, []).append(congestion * 0.55)

        # ---- air quality per neighborhood (traffic proxy + industrial base)
        for nid, n in NBR.items():
            cong = sum(nbr_congestion.get(nid, [0.3])) / max(1, len(nbr_congestion.get(nid, [0.3])))
            industrial = n["risk_profile"]["industrial_emissions"]
            pm25 = 14 + 55 * cong + 42 * industrial + rng.uniform(-4, 6)
            if rain > 2:  # wet deposition partially offsets traffic emissions
                pm25 *= (1 - min(0.3, rain * 0.012))
            pm25 = max(3.0, pm25)
            no2 = max(2.0, 8 + 58 * cong + 20 * industrial + rng.uniform(-3, 4))
            o3 = max(4.0, 22 + max(0, temp_base - 26) * 2.4 + rng.uniform(-4, 5) - cong * 8)
            air.append({
                "time": ts, "sensor_id": f"air_{nid}", "neighborhood_id": nid,
                "latitude": n["lat"], "longitude": n["lng"],
                "pm25": round(pm25, 1), "pm10": round(pm25 * rng.uniform(1.35, 1.6), 1),
                "no2": round(no2, 1), "co": round(rng.uniform(0.3, 0.9) + cong * 0.7, 2),
                "o3": round(o3, 1), "aqi": round(aqi_from_pm25(pm25), 0),
                "temperature": round(temp_base + rng.uniform(-0.6, 0.6), 1),
                "humidity": round(humidity + rng.uniform(-2, 2), 1),
            })

        # ---- weather (citywide plan + local noise)
        for nid in ["downtown", "north_hills", "riverbend", "industrial", "university", "airport"]:
            n = NBR[nid]
            local_rain = rain * rng.uniform(0.75, 1.3) * (1.25 if nid in crisis and profile == "combined_crisis" else 1.0)
            weather.append({
                "time": ts, "sensor_id": f"wx_{nid}", "neighborhood_id": nid,
                "latitude": n["lat"], "longitude": n["lng"],
                "temperature": round(temp_base + rng.uniform(-0.8, 0.8), 1),
                "humidity": round(max(10, min(99, humidity + rng.uniform(-3, 3))), 1),
                "rainfall_mm": round(max(0.0, local_rain), 2),
                "wind_speed": round(max(0.3, wind + rng.uniform(-1.5, 1.5)), 1),
                "wind_direction": int((h * 7 + rng.uniform(0, 40)) % 360),
                "pressure": round(rng.gauss(1013 - rain * 0.6, 1.5), 1),
                "visibility": round(max(0.5, 18 - rain * 1.4 + rng.uniform(-1, 1)), 1),
            })

        # ---- water level (rain accumulation proxy)
        for nid in ["riverbend", "lakeview", "downtown", "old_town"]:
            n = NBR[nid]
            flood_factor = n["risk_profile"]["flood"]
            level = 0.4 + rain * 0.11 * flood_factor + rng.uniform(-0.03, 0.05)
            risk = max(0.0, min(1.0, (level - 0.45) * flood_factor * 1.6))
            water.append({"time": ts, "sensor_id": f"wl_{nid}", "neighborhood_id": nid,
                          "latitude": n["lat"], "longitude": n["lng"],
                          "level_m": round(level, 2), "flood_risk": round(risk, 3)})

        # ---- energy per neighborhood
        for nid, n in NBR.items():
            heat_effect = max(0.0, temp_base - 26) * 0.045
            diurnal = 0.72 + 0.28 * math.exp(-((h - 19) ** 2) / 18) + 0.18 * math.exp(-((h - 8) ** 2) / 10)
            base = 850 * (n["population"] / 300000) * diurnal * (1 + heat_effect)
            if profile == "energy_spike" and nid in ("downtown", "industrial", "old_town"):
                base *= 1.45
            if profile == "combined_crisis" and nid in crisis:
                base *= 1.25
            solar = max(0.0, math.sin((h - 6) / 12 * math.pi)) * 210 * (n["population"] / 300000) if 6 < h < 18 else 0.0
            solar *= (1 - min(0.7, rain * 0.05))
            consumption = base * rng.uniform(0.94, 1.06)
            energy.append({
                "time": ts, "sensor_id": f"en_{nid}", "neighborhood_id": nid,
                "latitude": n["lat"], "longitude": n["lng"],
                "consumption_kwh": round(consumption, 0),
                "renewable_generation_kwh": round(solar * rng.uniform(0.85, 1.1), 0),
                "grid_load_percentage": round(min(98, consumption / (1950 * n["population"] / 300000) * 100), 1),
                "voltage": round(rng.gauss(230, 3), 1),
            })

        # ---- public transport
        for rid, _rname, stops in TRANSIT_ROUTES:
            for v in range(2):
                stop = stops[v % len(stops)]
                cong = sum(nbr_congestion.get(stop, [0.3])) / max(1, len(nbr_congestion.get(stop, [0.3])))
                delay = max(0.0, 1.2 + cong * 6.5 + rain * 0.55 + rng.uniform(-0.6, 1.4))
                if profile == "combined_crisis" and stop in crisis:
                    delay *= 1.8
                occ = min(118, 34 + rush * 52 + cong * 18 + rng.uniform(-6, 8))
                transit.append({
                    "time": ts, "vehicle_id": f"{rid}_v{v}", "route_id": rid,
                    "neighborhood_id": stop,
                    "latitude": NBR[stop]["lat"] + rng.uniform(-0.004, 0.004),
                    "longitude": NBR[stop]["lng"] + rng.uniform(-0.004, 0.004),
                    "passenger_count": int(occ * rng.uniform(0.7, 1.0)),
                    "delay_minutes": round(delay, 1),
                    "occupancy_percentage": round(occ, 1),
                    "speed_kmh": round(max(4.0, 26 - cong * 11 - rain * 0.5), 1),
                })
        return {"traffic": traffic, "air": air, "weather": weather,
                "water": water, "energy": energy, "transit": transit}

    def generate_history(self, days: int = 30, profile: str = "normal",
                         crisis_neighborhoods: set | None = None,
                         end: datetime | None = None) -> tuple[dict, datetime]:
        """Generate `days` of hourly history. Returns (tables, last_ts)."""
        rng = random.Random(self.seed)
        end = end or datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=days - 1)
        tables: dict[str, list] = {k: [] for k in ("traffic", "air", "weather", "water", "energy", "transit")}
        day_rng = random.Random(self.seed + 7)
        plan = DayPlan(day_rng, profile)
        ts = start
        last_day = None
        while ts <= end:
            if ts.day != last_day:
                # keep some multi-day weather persistence
                if day_rng.random() > 0.35:
                    plan = DayPlan(day_rng, profile)
                last_day = ts.day
            hour_rows = self.generate_hour(rng, ts, plan, profile, crisis_neighborhoods)
            for k, rows in hour_rows.items():
                tables[k].extend(rows)
            ts += timedelta(hours=1)
        return tables, end
