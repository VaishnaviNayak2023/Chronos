"""GTFS (General Transit Feed Specification) support.

Preview: `parse_gtfs_zip` summarizes an uploaded feed (counts + samples) so an
operator can verify a feed before using it.

Scheduled ingestion: `expand_schedule` expands one service date of a static
GTFS feed into `transit_metrics`-shaped rows (source label
`gtfs-scheduled`): vehicle_id = trip_id, route_id from trips.txt, stop
coordinates from stops.txt, time = agency-local scheduled arrival converted
to UTC (GTFS times >= 24:00 roll into the next day, per spec). Static GTFS
has no passenger counts or real-time delay, so passenger_count /
occupancy_percentage are NULL, delay_minutes is 0 (on-schedule by
definition), and speed_kmh is derived between consecutive stops of a trip.
These are SCHEDULED observations, never presented as live positions.

Bundled feeds: a small registry of downloadable real feeds (currently BMTC
Bengaluru bus, 57k+ trips, ODbL via Vonter/bmtc-gtfs). Feeds download on
first use and cache under backend/data/gtfs/ (gitignored).
"""
from __future__ import annotations
import csv, io, os, zipfile
from datetime import datetime, timedelta, timezone, date as _date, time as _time

MAX_BYTES = 20 * 1024 * 1024          # preview uploads
MAX_INGEST_BYTES = 250 * 1024 * 1024  # full real-world feeds (BMTC ~90 MB)
MAX_ROWS_DEFAULT = 400_000
SOURCE_LABEL = "gtfs-scheduled"

BUNDLED_FEEDS = {
    "bengaluru": {
        "name": "BMTC Bengaluru bus",
        "url": "https://raw.githubusercontent.com/Vonter/bmtc-gtfs/main/gtfs/bmtc.zip",
        "mirror": "https://maps.reclaim.city/gtfs/bengaluru.zip",
        "license": "ODbL — unofficial dataset (Vonter/bmtc-gtfs, sourced from Namma BMTC app data; timetables known-imperfect)",
        "agency_timezone": "Asia/Kolkata",
    },
    # reclaim.city India_GTFS mirrors of operator-published feeds (download +
    # parse verified at integration time). Keys double as ingest city ids;
    # ingest is per-feed, independent of the curated snapshot city list.
    "delhi": {
        "name": "Delhi buses (DTC/cluster)",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/delhi/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/delhi.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (Open Transit Data Delhi terms)",
        "agency_timezone": "Asia/Kolkata",
    },
    "mumbai": {
        "name": "Mumbai region bus (BEST/TMT/KDMT/VVMT)",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/maharashtra/mumbai/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/mumbai.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "hyderabad": {
        "name": "Hyderabad TGSRTC city bus (official open data)",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/telangana/hyderabad/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/hyderabad.zip",
        "license": "Official open-data GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "chennai": {
        "name": "Chennai MTC bus",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/tamil-nadu/chennai/mtc-bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/mtc.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "pune": {
        "name": "Pune PMPML bus",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/maharashtra/pune/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/pune.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "kolkata": {
        "name": "Kolkata (bus/metro/suburban/ferry)",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/west-bengal/kolkata/all-modes.zip",
        "mirror": "https://maps.reclaim.city/gtfs/kolkata.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "ahmedabad": {
        "name": "Ahmedabad (AMTS/JANMARG BRTS/GTSL)",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/gujarat/ahmedabad/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/ahmedabad.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "kochi": {
        "name": "Kochi bus",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/kerala/kochi/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/kochi.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "jaipur": {
        "name": "Jaipur bus",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/rajasthan/jaipur/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/jaipur.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
    "lucknow": {
        "name": "Lucknow bus",
        "url": "https://raw.githubusercontent.com/reclaimchennai/India_GTFS/main/uttar-pradesh/lucknow/bus.zip",
        "mirror": "https://maps.reclaim.city/gtfs/lucknow.zip",
        "license": "Operator-published GTFS via reclaim.city India_GTFS (see feed_info.txt in feed)",
        "agency_timezone": "Asia/Kolkata",
    },
}

def _read_csv(z: zipfile.ZipFile, name: str) -> list[dict]:
    try:
        raw = z.read(name)
    except KeyError:
        return []
    text = raw.decode("utf-8-sig", "replace")
    reader = csv.DictReader(io.StringIO(text))
    return [{(k or "").strip(): (v or "").strip() for k, v in row.items() if k}
            for row in reader]

def parse_gtfs_zip(data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError(f"GTFS file too large ({len(data)} bytes; max {MAX_BYTES})")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError(f"not a valid zip/GTFS file: {e}") from e
    files = [n for n in z.namelist() if n.lower().endswith(".txt")]
    stops_raw = _read_csv(z, "stops.txt")
    routes_raw = _read_csv(z, "routes.txt")
    trips_raw = _read_csv(z, "trips.txt")
    stop_times_raw = _read_csv(z, "stop_times.txt") if "stop_times.txt" in z.namelist() else []

    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    stops = [{"stop_id": r.get("stop_id"), "stop_name": r.get("stop_name"),
              "lat": _f(r.get("stop_lat")), "lng": _f(r.get("stop_lon"))}
             for r in stops_raw[:50]]
    routes = [{"route_id": r.get("route_id"), "short_name": r.get("route_short_name"),
              "long_name": r.get("route_long_name"), "route_type": r.get("route_type"),
              "agency_id": r.get("agency_id")} for r in routes_raw[:100]]
    return {
        "source": "gtfs-upload-preview",
        "files": files,
        "stop_count": len(stops_raw),
        "route_count": len(routes_raw),
        "trip_count": len(trips_raw),
        "stop_time_count": len(stop_times_raw),
        "stops_sample": stops,
        "routes_sample": routes,
        "note": "Preview only — feed parsed and summarized; transit ingestion into metrics requires route mapping per city.",
    }

# ------------------------------------------------------------------ schedule expansion

def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def _locate(z: zipfile.ZipFile, name: str) -> str | None:
    names = z.namelist()
    if name in names:
        return name
    suffix = "/" + name
    for n in names:
        if n.lower().endswith(suffix.lower()):
            return n
    return None

def _iter_csv(z: zipfile.ZipFile, name: str):
    """Stream a GTFS csv (constant memory for million-row stop_times)."""
    full = _locate(z, name)
    if not full:
        return
    with z.open(full) as fh:
        text = io.TextIOWrapper(fh, encoding="utf-8-sig", newline="")
        for row in csv.DictReader(text):
            yield {(k or "").strip(): (v or "").strip() for k, v in row.items() if k}

def _parse_yyyymmdd(s: str) -> _date:
    return _date(int(s[0:4]), int(s[4:6]), int(s[6:8]))

def _gtfs_timedelta(s: str):
    """GTFS H:MM:SS where H may exceed 24 (after-midnight service)."""
    try:
        h, m, sec = (s.split(":") + ["0", "0"])[:3]
        return timedelta(hours=int(h), minutes=int(m), seconds=int(float(sec)))
    except (ValueError, AttributeError):
        return None

def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    import math
    p = math.pi / 180.0
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742.0 * math.asin(min(1.0, math.sqrt(a)))

def expand_schedule(data: bytes, service_date: str | None = None,
                    max_rows: int = MAX_ROWS_DEFAULT) -> dict:
    """Expand one service date of a static GTFS feed into transit_metrics rows."""
    if len(data) > MAX_INGEST_BYTES:
        raise ValueError(f"GTFS file too large ({len(data)} bytes; max {MAX_INGEST_BYTES})")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError(f"not a valid zip/GTFS file: {e}") from e
    if not _locate(z, "stops.txt") or not _locate(z, "stop_times.txt") or not _locate(z, "trips.txt"):
        raise ValueError("GTFS feed missing required stops.txt / trips.txt / stop_times.txt")

    # agency timezone (first agency row)
    tz_name = "Asia/Kolkata"
    for r in _iter_csv(z, "agency.txt"):
        if r.get("agency_timezone"):
            tz_name = r["agency_timezone"]
        break
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(tz_name)
    except Exception:
        tz, tz_name = timezone.utc, "UTC"

    stops: dict[str, tuple[float, float]] = {}
    for r in _iter_csv(z, "stops.txt"):
        lat, lng = _f(r.get("stop_lat")), _f(r.get("stop_lon"))
        if r.get("stop_id") and lat is not None and lng is not None:
            stops[r["stop_id"]] = (lat, lng)
    route_count = sum(1 for _ in _iter_csv(z, "routes.txt"))

    trips: dict[str, tuple[str, str]] = {}  # trip_id -> (route_id, service_id)
    for r in _iter_csv(z, "trips.txt"):
        if r.get("trip_id"):
            trips[r["trip_id"]] = (r.get("route_id", ""), r.get("service_id", ""))

    calendar: dict[str, tuple[list[bool], _date, _date]] = {}
    for r in _iter_csv(z, "calendar.txt"):
        try:
            flags = [r.get(d) == "1" for d in
                     ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")]
            calendar[r["service_id"]] = (flags, _parse_yyyymmdd(r["start_date"]), _parse_yyyymmdd(r["end_date"]))
        except Exception:
            continue
    exceptions: dict[tuple[str, _date], str] = {}
    for r in _iter_csv(z, "calendar_dates.txt"):
        try:
            exceptions[(r["service_id"], _parse_yyyymmdd(r["date"]))] = r.get("exception_type", "")
        except Exception:
            continue

    def active_services(d: _date) -> set[str]:
        out = set()
        for sid, (flags, start, end) in calendar.items():
            if start <= d <= end and flags[d.weekday()]:
                out.add(sid)
        for (sid, ed), ex in exceptions.items():
            if ed == d:
                if ex == "1":
                    out.add(sid)
                elif ex == "2":
                    out.discard(sid)
        return out

    if service_date:
        d = _parse_yyyymmdd(service_date)
    else:
        # Default: today's service in the agency timezone (walk forward, then
        # backward, within the feed's calendar window for an active date).
        today_local = datetime.now(tz).date()
        found = None
        probe = today_local
        for _ in range(370):
            if active_services(probe):
                found = probe
                break
            probe += timedelta(days=1)
        if found is None:
            probe = today_local
            for _ in range(370):
                if active_services(probe):
                    found = probe
                    break
                probe -= timedelta(days=1)
        if found is None:
            raise ValueError("GTFS feed has no active service date near today "
                             "(explicit ?date=YYYYMMDD required)")
        d = found

    active = active_services(d)
    if not active:
        raise ValueError(f"no GTFS service runs on {d.isoformat()} (feed calendar window: "
                         f"{min((v[1] for v in calendar.values()), default=None)} .. "
                         f"{max((v[2] for v in calendar.values()), default=None)})")
    active_trips = {tid: route for tid, (route, sid) in trips.items() if sid in active}

    per_trip: dict[str, list[tuple[int, timedelta, str]]] = {}
    seen = 0
    for r in _iter_csv(z, "stop_times.txt"):
        tid = r.get("trip_id")
        if tid not in active_trips:
            continue
        seen += 1
        td = _gtfs_timedelta(r.get("arrival_time") or r.get("departure_time") or "")
        if td is None:
            continue
        try:
            seq = int(r.get("stop_sequence") or 0)
        except ValueError:
            seq = 0
        per_trip.setdefault(tid, []).append((seq, td, r.get("stop_id", "")))

    rows: list[dict] = []
    skipped = 0
    truncated = False
    base = datetime.combine(d, _time.min, tzinfo=tz)
    for tid, sts in per_trip.items():
        sts.sort(key=lambda x: x[0])
        prev = None  # (lat, lng, when_utc)
        for _seq, td, stop_id in sts:
            coord = stops.get(stop_id)
            if coord is None:
                skipped += 1
                prev = None
                continue
            when = (base + td).astimezone(timezone.utc)
            speed = None
            if prev is not None:
                dt_h = (when - prev[2]).total_seconds() / 3600.0
                dist = _haversine_km(prev[0], prev[1], coord[0], coord[1])
                if dt_h > 0:
                    v = dist / dt_h
                    if 3.0 <= v <= 130.0:
                        speed = round(v, 1)
            rows.append({
                "time": when, "vehicle_id": tid, "route_id": active_trips[tid],
                "latitude": coord[0], "longitude": coord[1],
                "passenger_count": None, "delay_minutes": 0,
                "occupancy_percentage": None, "speed_kmh": speed,
                "source": SOURCE_LABEL,
            })
            if len(rows) >= max_rows:
                truncated = True
                break
            prev = (coord[0], coord[1], when)
        if truncated:
            break

    return {
        "source": SOURCE_LABEL,
        "service_date": d.isoformat(),
        "agency_timezone": tz_name,
        "rows": rows,
        "counts": {
            "stops": len(stops), "routes": route_count, "trips_total": len(trips),
            "trips_active": len(active_trips), "stop_times_active_seen": seen,
            "rows_emitted": len(rows), "rows_skipped_no_coords": skipped,
            "truncated_at_max_rows": truncated,
        },
        "note": ("Scheduled GTFS times (static feed), not real-time positions. "
                 "passenger_count/occupancy are NULL (absent from static GTFS); "
                 "delay_minutes=0 means on-schedule by definition; speed_kmh derived between consecutive stops."),
    }

def ingest_rows(database_url: str, rows: list[dict]) -> dict:
    """Insert expanded schedule rows into transit_metrics (idempotent)."""
    import psycopg
    sql = ("INSERT INTO transit_metrics(time,vehicle_id,route_id,latitude,longitude,"
           "passenger_count,delay_minutes,occupancy_percentage,speed_kmh,source) "
           "VALUES (%(time)s,%(vehicle_id)s,%(route_id)s,%(latitude)s,%(longitude)s,"
           "%(passenger_count)s,%(delay_minutes)s,%(occupancy_percentage)s,%(speed_kmh)s,%(source)s) "
           "ON CONFLICT (time, vehicle_id) DO NOTHING")
    with psycopg.connect(database_url, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM transit_metrics WHERE source=%s", (SOURCE_LABEL,))
            before = cur.fetchone()[0]
            for i in range(0, len(rows), 5000):
                cur.executemany(sql, rows[i:i + 5000])
            conn.commit()
            cur.execute("SELECT count(*) FROM transit_metrics WHERE source=%s", (SOURCE_LABEL,))
            after = cur.fetchone()[0]
    return {"source": SOURCE_LABEL, "attempted": len(rows), "inserted": after - before}

# ------------------------------------------------------------------ bundled feeds

def _feed_cache_path(city: str) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    d = os.path.normpath(os.path.join(here, "..", "data", "gtfs"))
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{city}.zip")

def download_bundled_feed(city: str) -> bytes:
    """Download (and cache) a bundled real GTFS feed by curated city id."""
    meta = BUNDLED_FEEDS.get(city)
    if not meta:
        raise ValueError(f"no bundled GTFS feed for '{city}'; bundled: {sorted(BUNDLED_FEEDS)}")
    path = _feed_cache_path(city)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        with open(path, "rb") as f:
            return f.read()
    import httpx
    last: Exception | None = None
    for url in (meta["url"], meta.get("mirror")):
        if not url:
            continue
        try:
            with httpx.Client(timeout=600, follow_redirects=True) as client:
                with client.stream("GET", url) as r:
                    r.raise_for_status()
                    with open(path, "wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            f.write(chunk)
            with open(path, "rb") as f:
                return f.read()
        except Exception as e:
            last = e
    raise RuntimeError(f"download of bundled GTFS feed for '{city}' failed: {last}")
