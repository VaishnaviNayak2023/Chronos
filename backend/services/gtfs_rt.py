"""Live GTFS-Realtime vehicle positions -> transit_metrics (source='gtfs-realtime').

Some Indian operators publish live bus positions; reclaim.city mirrors
several of them as public GTFS-RT protobuf feeds (verified live at
integration time: Delhi ~5,950 vehicles, Bengaluru ~5,100, Mumbai ~1,760,
Pune ~1,380, Ahmedabad ~750). A poll fetches one protobuf snapshot and
persists each vehicle's position at its feed timestamp — real measured
positions at that instant, labelled with the feed's own header timestamp
so consumers can see freshness. Delay vs schedule is NOT computed here
(no schedule join), so delay_minutes is NULL — never invented.
"""
from __future__ import annotations
import hashlib, logging, os
from datetime import datetime, timezone

import httpx
from google.transit import gtfs_realtime_pb2 as gtfs_rt

log = logging.getLogger("chronos.gtfs_rt")
SOURCE_LABEL = "gtfs-realtime"

# Verified-live mirrors (reclaim.city India_GTFS GTFS-Realtime). An optional
# GTFS_RT_API_KEY env var is sent as x-api-key when an operator requires it.
RT_FEEDS = {
    "delhi": {"name": "Delhi buses (DTC/cluster) — live vehicle positions",
              "url": "https://maps.reclaim.city/delhi/rt/vehicle_positions.pb"},
    "bengaluru": {"name": "Bengaluru BMTC — live vehicle positions",
                  "url": "https://maps.reclaim.city/bengaluru/rt/vehicle_positions.pb"},
    "mumbai": {"name": "Mumbai region bus (BEST/TMT/KDMT/VVMT) — live vehicle positions",
               "url": "https://maps.reclaim.city/mumbai/rt/vehicle_positions.pb"},
    "pune": {"name": "Pune PMPML — live vehicle positions",
             "url": "https://maps.reclaim.city/pune/rt/vehicle_positions.pb"},
    "ahmedabad": {"name": "Ahmedabad AMTS/JANMARG — live vehicle positions (feed id: amts)",
                  "url": "https://maps.reclaim.city/amts/rt/vehicle_positions.pb"},
    "tgsrtc": {"name": "TGSRTC Telangana statewide (incl. Hyderabad) — live vehicle positions",
               "url": "https://maps.reclaim.city/tgsrtc/rt/vehicle_positions.pb"},
    "apsrtc": {"name": "APSRTC Andhra Pradesh statewide — live vehicle positions",
               "url": "https://maps.reclaim.city/apsrtc/rt/vehicle_positions.pb"},
    "osrtc": {"name": "OSRTC Odisha statewide — live vehicle positions",
              "url": "https://maps.reclaim.city/osrtc/rt/vehicle_positions.pb"},
    "haryana": {"name": "Haryana Roadways statewide — live vehicle positions",
                "url": "https://maps.reclaim.city/hr/rt/vehicle_positions.pb"},
    "gurugram": {"name": "Gurugram GMCBL — live vehicle positions",
                 "url": "https://maps.reclaim.city/gurugram/rt/vehicle_positions.pb"},
    "tricity": {"name": "Chandigarh tricity CTU (Chandigarh/Mohali/Panchkula) — live vehicle positions",
                "url": "https://maps.reclaim.city/tricity/rt/vehicle_positions.pb"},
}


def parse_vehicle_positions(data: bytes):
    """Pure GTFS-RT VehiclePositions parse -> (rows, header_timestamp|None)."""
    fm = gtfs_rt.FeedMessage()
    fm.ParseFromString(data)
    header_ts = fm.header.timestamp or None
    rows = []
    for e in fm.entity:
        if not e.HasField("vehicle"):
            continue
        v = e.vehicle
        if not v.HasField("position"):
            continue
        ts = v.timestamp or header_ts
        if not ts:
            continue
        vid = (v.vehicle.id if v.HasField("vehicle") and v.vehicle.id else "") or e.id
        speed = None
        if v.position.HasField("speed"):
            speed = round(v.position.speed * 3.6, 1) or None
        rows.append({
            "time": datetime.fromtimestamp(int(ts), tz=timezone.utc),
            "vehicle_id": str(vid),
            "route_id": str(v.trip.route_id) if v.HasField("trip") else "",
            "lat": v.position.latitude, "lng": v.position.longitude,
            "speed_kmh": speed,
        })
    return rows, (datetime.fromtimestamp(int(header_ts), tz=timezone.utc) if header_ts else None)


def _stored_vehicle_id(feed_id: str, raw: str) -> str:
    vid = f"rt-{feed_id}-{raw}"
    if len(vid) > 64:
        vid = vid[:53] + "-" + hashlib.sha1(raw.encode()).hexdigest()[:10]
    return vid


def ingest_realtime(store, feed_id: str) -> dict:
    """Fetch one RT snapshot for a registered feed and persist positions."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        raise ValueError("GTFS-Realtime ingestion requires the Tiger/Postgres store "
                         "(set DATABASE_URL); local-simulation-fallback does not persist real feeds")
    meta = RT_FEEDS.get(feed_id)
    if not meta:
        raise ValueError(f"unknown realtime feed '{feed_id}'; available: {sorted(RT_FEEDS)}")
    headers = {"User-Agent": "chronos-gtfs-rt/1.0"}
    api_key = os.environ.get("GTFS_RT_API_KEY") or None
    if api_key:
        headers["x-api-key"] = api_key
    with httpx.Client(timeout=60, headers=headers) as client:
        r = client.get(meta["url"])
        r.raise_for_status()
        data = r.content
    rows, header_ts = parse_vehicle_positions(data)
    inserted = 0
    if rows:
        params = [(_stored_vehicle_id(feed_id, row["vehicle_id"]), row) for row in rows]
        with store._db_lock:
            cur = store.conn.cursor()
            try:
                cur.executemany(
                    "INSERT INTO transit_metrics(time,vehicle_id,route_id,latitude,longitude,"
                    "passenger_count,delay_minutes,occupancy_percentage,speed_kmh,source) "
                    "VALUES (%s,%s,%s,%s,%s,NULL,NULL,NULL,%s,%s) "
                    "ON CONFLICT (time,vehicle_id) DO NOTHING",
                    [(row["time"], vid, row["route_id"], row["lat"], row["lng"],
                      row["speed_kmh"], SOURCE_LABEL) for vid, row in params])
                inserted = max(0, cur.rowcount or 0)
                store.conn.commit()
            except Exception:
                store.conn.rollback()
                raise
            finally:
                cur.close()
    return {"feed": feed_id, "feed_name": meta["name"], "source": SOURCE_LABEL,
            "entities": len(rows), "inserted": inserted,
            "feed_timestamp": header_ts.isoformat() if header_ts else None,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "note": "Live vehicle positions at the feed timestamp (delay vs schedule not "
                    "computed — delay_minutes NULL). Mirrored via reclaim.city; freshness "
                    "is the feed_timestamp above."}
