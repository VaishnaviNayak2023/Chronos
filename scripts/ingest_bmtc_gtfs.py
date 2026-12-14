"""Ingest a bundled real GTFS feed (BMTC Bengaluru bus) into Tiger Cloud.

Downloads the Vonter/bmtc-gtfs feed on first use (cached at
backend/data/gtfs/bengaluru.zip), expands ONE service date of scheduled
stop_times into transit_metrics rows labelled source='gtfs-scheduled', and
prints the resulting per-source counts. Scheduled times only — static GTFS
carries no live positions, passenger counts, or delays (see services/gtfs.py).

Usage (from repo root):
    python scripts/ingest_bmtc_gtfs.py [--city bengaluru] [--date 20261207] [--max-rows 400000]
"""
from __future__ import annotations
import argparse, os, sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from database.store import get_store
from services.gtfs import download_bundled_feed, expand_schedule, ingest_rows, BUNDLED_FEEDS
from services.real_ingest import source_summary

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="bengaluru")
    ap.add_argument("--date", default=None, help="service date YYYYMMDD (default: earliest in feed)")
    ap.add_argument("--max-rows", type=int, default=400_000)
    args = ap.parse_args()

    store = get_store()
    url = getattr(store, "database_url", None)
    if not url:
        print("ERROR: no DATABASE_URL configured (local fallback store) — nothing to ingest into.", file=sys.stderr)
        return 2
    print(f"Downloading/caching bundled GTFS feed for '{args.city}' ({BUNDLED_FEEDS[args.city]['name']}) ...")
    data = download_bundled_feed(args.city)
    print(f"Feed zip: {len(data) / 1e6:.1f} MB — expanding service date {args.date or '(earliest)'} ...")
    expanded = expand_schedule(data, service_date=args.date, max_rows=args.max_rows)
    print(f"Service date {expanded['service_date']} ({expanded['agency_timezone']}): {expanded['counts']}")
    res = ingest_rows(url, expanded["rows"])
    print(f"Ingest result: {res}")
    summary = source_summary(store)
    print(f"transit_metrics by source: {summary['tables'].get('transit_metrics')}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
