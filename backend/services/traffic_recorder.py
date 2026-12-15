"""TomTom flow recorder — accrues real historical traffic going forward.

TomTom sells no free historical archive, so real traffic history is built
the honest way: by recording measured flow snapshots over time. Each poll
fetches the city's snapshot (server-cached), then persists one sample per
point (current/free-flow speed, travel-time ratio, closure flag) keyed by
the snapshot's fetched_at instant — idempotent within the cache window.

Rows land in real_traffic_samples (migration 004) with
source='tomtom-flow-recorder'. The hourly background loop (main.py) records
the curated cities every TRAFFIC_RECORD_INTERVAL_MIN minutes (default 60);
any place can also be recorded on demand via POST /api/real/traffic/record.
"""
from __future__ import annotations
import logging
from datetime import datetime, timedelta, timezone

from .realdata import fetch_snapshot

log = logging.getLogger("chronos.traffic_recorder")
SOURCE_LABEL = "tomtom-flow-recorder"


def build_sample_rows(snapshot: dict) -> list[dict]:
    """Pure transform: snapshot -> recorder rows (points without TomTom skipped)."""
    try:
        t = datetime.fromisoformat((snapshot.get("fetched_at") or "").replace("Z", "+00:00"))
    except ValueError:
        t = datetime.now(timezone.utc)
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    rows = []
    for row in snapshot.get("neighborhoods", []):
        tr = row.get("traffic") or {}
        if tr.get("current_speed_kmh") is None:
            continue
        rows.append({
            "time": t, "point_id": row.get("id"), "point_name": row.get("name"),
            "lat": row.get("lat"), "lng": row.get("lng"),
            "current_speed_kmh": tr.get("current_speed_kmh"),
            "free_flow_speed_kmh": tr.get("free_flow_speed_kmh"),
            "travel_time_ratio": tr.get("travel_time_ratio"),
            "road_closure": bool(tr.get("road_closure")),
        })
    return rows


def record_city_traffic(store, city_id: str, snapshot: dict | None = None) -> dict:
    """Persist one flow sample set for a city. Tiger/Postgres only."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        raise ValueError("traffic recording requires the Tiger/Postgres store (set DATABASE_URL); "
                         "local-simulation-fallback does not persist real feeds")
    snap = snapshot if snapshot is not None else fetch_snapshot(city_id=city_id)
    rows = build_sample_rows(snap)
    if not rows:
        raise ValueError("no TomTom traffic reported for this snapshot "
                         "(TOMTOM_API_KEY unset or no coverage at sampled points)")
    cid = snap.get("city") or city_id
    inserted = 0
    with store._db_lock:
        cur = store.conn.cursor()
        try:
            cur.executemany(
                "INSERT INTO real_traffic_samples(time,city_id,point_id,point_name,latitude,longitude,"
                "current_speed_kmh,free_flow_speed_kmh,travel_time_ratio,road_closure,source) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                [(r["time"], cid, r["point_id"], r["point_name"], r["lat"], r["lng"],
                  r["current_speed_kmh"], r["free_flow_speed_kmh"], r["travel_time_ratio"],
                  r["road_closure"], SOURCE_LABEL) for r in rows])
            inserted = max(0, cur.rowcount or 0)
            store.conn.commit()
        except Exception:
            store.conn.rollback()
            raise
        finally:
            cur.close()
    return {"city": cid, "city_name": snap.get("city_name"), "source": SOURCE_LABEL,
            "sample_time": rows[0]["time"].isoformat(), "points": len(rows), "inserted": inserted,
            "note": "Measured TomTom flow at sample_time; history accrues from recordings "
                    "(no free historical archive exists)."}


def read_traffic_history(store, city_id: str, days: int = 7) -> dict:
    """Hourly average-speed series + stats from recorded samples."""
    if getattr(store, "conn", None) is None or store.mode != "tiger-cloud-postgres":
        return {"available": False, "source": SOURCE_LABEL, "points": [],
                "reason": "traffic history requires Tiger/Postgres (set DATABASE_URL)"}
    days = max(1, min(int(days or 7), 92))
    rows = store.execute_readonly(
        "SELECT time_bucket('1 hour', time) AS hour, "
        "round(avg(current_speed_kmh),1) AS avg_speed_kmh, "
        "round(avg(free_flow_speed_kmh),1) AS avg_free_flow_kmh, count(*) AS samples "
        "FROM real_traffic_samples WHERE city_id = $1 AND time > now() - ($2 || ' days')::interval "
        "GROUP BY 1 ORDER BY 1", (city_id, str(days)))
    points = [{"hour": str(r["hour"]),
               "avg_speed_kmh": (float(r["avg_speed_kmh"]) if r["avg_speed_kmh"] is not None else None),
               "avg_free_flow_kmh": (float(r["avg_free_flow_kmh"]) if r["avg_free_flow_kmh"] is not None else None),
               "samples": int(r["samples"])} for r in rows]
    speeds = [p["avg_speed_kmh"] for p in points if p["avg_speed_kmh"] is not None]
    return {"available": bool(points), "source": SOURCE_LABEL, "city": city_id,
            "points": points,
            "stats": {"hours": len(points),
                      "avg_speed_kmh": (round(sum(speeds) / len(speeds), 1) if speeds else None),
                      "first_hour": points[0]["hour"] if points else None,
                      "last_hour": points[-1]["hour"] if points else None},
            "note": "Recorded measured TomTom flow (hourly means). History starts at the first "
                    "recording — no free archive exists for earlier periods."}
