"""GTFS feed preview parser.

Real transit needs a per-city GTFS zip (stops/routes/trips/stop_times).
This module parses an uploaded feed into a compact summary so an operator
can verify a feed loads before any transit ingestion is built on it.
It does not invent transit data: with no feed, there is no transit layer.
"""
from __future__ import annotations
import csv, io, zipfile

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 5000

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
