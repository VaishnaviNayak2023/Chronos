"""Import the India place registry from GeoNames (dataset build).

Downloads https://download.geonames.org/export/dump/IN.zip plus the ADM1
(state) code table and writes two tiers:

* Towns (`backend/data/india_cities.json`): populated places with
  population >= 10,000 or administrative seats (PPLC/PPLA*), after quality
  cleanup (below). Sorted by population desc.
* Places (`backend/data/india_places.json`): smaller populated places
  (villages / small settlements, any population incl. 0) that are not
  towns. Census 2011 counted 640,955 villages; GeoNames carries a large
  but partial subset — the payload says so honestly.

Quality cleanup (both tiers):
* Excludes historical places (PPLH). Locality-style features (PPLL/PPLX —
  city sections like Navi Mumbai, Rohini) may enter the TOWN tier only at
  population >= 10,000, never the places tier.
* Drops names containing obvious non-settlement tokens (society, layout,
  enclave, colony, airport, "bus stand", "railway station", "market yard").
  (The word "Road" alone is NOT blocked: Abu Road / Dehu Road are real towns.)
* Towns with population 0 are kept only for top-tier seats
  (PPLC/PPLA/PPLA2); lower-tier pop=0 seats fall to the places tier.
* De-duplicates by (name, state, ~11 km grid for towns / ~1 km for
  places), keeping the highest-population entry.

Re-run any time to refresh the registry:
    python scripts/import_india_cities.py
"""
from __future__ import annotations
import gzip, io, json, os, sys, urllib.request, zipfile
from datetime import datetime, timezone

MIN_POPULATION = 10000
SEAT_CODES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5"}
TOP_SEAT_CODES = {"PPLC", "PPLA", "PPLA2"}          # pop=0 towns allowed only here
EXCLUDED_CODES = {"PPLH"}                             # historical places only
PLACE_CODES = {"PPL", "PPLA3", "PPLA4", "PPLA5", "PPLG"}
NAME_TOKENS = ("society", "layout", "enclave", "colony", "airport",
               "bus stand", "railway station", "market yard")
IN_URL = "https://download.geonames.org/export/dump/IN.zip"
ADM1_URL = "https://download.geonames.org/export/dump/admin1CodesASCII.txt"

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT_TOWNS = os.path.join(ROOT, "backend", "data", "india_cities.json")
# Places are ~hundreds of thousands of rows: slim TSV.gz (id,name,asciiname,
# state,lat,lng,pop) instead of JSON to keep repo/image size and load time sane.
OUT_PLACES = os.path.join(ROOT, "backend", "data", "india_places.tsv.gz")

def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "chronos-city-import/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()

def load_states() -> dict[str, str]:
    """admin1CodesASCII rows: code \\t name \\t name_ascii \\t geoname_id ... (India rows: IN.<idx>)."""
    states: dict[str, str] = {}
    text = fetch(ADM1_URL).decode("utf-8", "replace")
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or not parts[0].startswith("IN."):
            continue
        code, name = parts[0].strip(), parts[1].strip()
        states[code] = name
        states[code.split(".", 1)[1]] = name  # IN.txt admin1 may be bare numeric
    return states

def name_is_place(name: str) -> bool:
    low = name.lower()
    return not any(tok in low for tok in NAME_TOKENS)

def main() -> int:
    print("Downloading ADM1 table ...")
    states = load_states()
    print(f"  {len(states) // 2} Indian states/UTs mapped")
    print(f"Downloading {IN_URL} ...")
    raw = fetch(IN_URL)
    print(f"  IN.zip: {len(raw) / 1e6:.1f} MB")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        # IN.txt is the data file (readme.txt also ships in the archive)
        name_in_zip = next((n for n in z.namelist() if n.endswith("IN.txt")),
                           max(z.namelist(), key=lambda n: z.getinfo(n).file_size))
        text = z.read(name_in_zip).decode("utf-8", "replace")

    town_cand: dict[str, dict] = {}    # geonameid -> entry
    place_cand: dict[str, dict] = {}   # geonameid -> entry
    stats = {"town_rows": 0, "place_rows": 0, "dropped_token": 0,
             "dropped_code": 0, "dropped_pop0_seat": 0, "dropped_bbox": 0}
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) < 15 or p[6] != "P":
            continue
        code = p[7].strip()
        if code in EXCLUDED_CODES:
            stats["dropped_code"] += 1
            continue
        try:
            pop = int(p[14] or 0)
            lat, lng = float(p[4]), float(p[5])
        except ValueError:
            continue
        name = p[1].strip()
        if not name_is_place(name):
            stats["dropped_token"] += 1
            continue
        if not (5.0 <= lat <= 40.0 and 67.0 <= lng <= 98.0):
            stats["dropped_bbox"] += 1
            continue
        gid = p[0].strip()
        state = states.get(p[10].strip(), states.get("IN." + p[10].strip(), p[10].strip()))
        is_town = pop >= MIN_POPULATION or code in SEAT_CODES
        if is_town and pop == 0 and code not in TOP_SEAT_CODES:
            stats["dropped_pop0_seat"] += 1
            is_town = False  # demote to places tier when code allows
        if is_town:
            stats["town_rows"] += 1
            aliases = [a.strip() for a in (p[3].split(",") if len(p) > 3 else [])
                       if a.strip() and a.strip().lower() != name.lower()][:5]
            town_cand[gid] = {
                "id": f"in{gid}", "name": name, "asciiname": p[2].strip(),
                "aliases": aliases, "state": state, "lat": lat, "lng": lng,
                "population": pop, "feature_code": code, "geonameid": gid, "tier": "town",
            }
        elif code in PLACE_CODES and gid not in town_cand:
            stats["place_rows"] += 1
            place_cand[gid] = {
                "id": f"in{gid}", "name": name, "asciiname": p[2].strip(),
                "state": state, "lat": lat, "lng": lng,
                "population": pop, "tier": "place",
            }

    def dedupe(entries, grid):
        best: dict[tuple, dict] = {}
        for e in entries:
            key = (e["name"].lower(), e["state"].lower(), round(e["lat"], grid), round(e["lng"], grid))
            if key not in best or e["population"] > best[key]["population"]:
                best[key] = e
        return sorted(best.values(), key=lambda c: (-c["population"], c["name"].lower()))

    towns = dedupe(town_cand.values(), 1)
    places = dedupe(place_cand.values(), 2)
    now = datetime.now(timezone.utc).isoformat()

    town_payload = {
        "source": "GeoNames IN.zip (https://www.geonames.org/) — towns with population>=10000 or administrative seats, quality-cleaned (see scripts/import_india_cities.py)",
        "generated_at": now,
        "min_population": MIN_POPULATION,
        "count": len(towns),
        "tier": "town",
        "cities": towns,
    }
    os.makedirs(os.path.dirname(OUT_TOWNS), exist_ok=True)
    with open(OUT_TOWNS, "w", encoding="utf-8") as f:
        json.dump(town_payload, f, ensure_ascii=False, separators=(",", ":"))
    places_meta = (f"# source=GeoNames IN.zip villages/small places below town tier "
                   f"(partial coverage: Census 2011 enumerated 640955 villages; GeoNames carries a subset) "
                   f"generated_at={now} count={len(places)}")
    with gzip.open(OUT_PLACES, "wt", encoding="utf-8", compresslevel=6) as f:
        f.write(places_meta + "\n")
        for c in places:
            f.write("\t".join([c["id"], c["name"], c["asciiname"], c["state"],
                               f"{c['lat']:.5f}", f"{c['lng']:.5f}", str(c["population"])]) + "\n")
    print(f"Stats: {stats}")
    print(f"Wrote {len(towns)} towns -> {OUT_TOWNS} ({os.path.getsize(OUT_TOWNS) / 1e6:.2f} MB)")
    print(f"Wrote {len(places)} places -> {OUT_PLACES} ({os.path.getsize(OUT_PLACES) / 1e6:.2f} MB)")
    print("Top 5 towns:")
    for c in towns[:5]:
        print(f"  {c['name']} ({c['state']}) pop={c['population']:,} @ {c['lat']},{c['lng']}")
    print("Largest 3 places (below town tier):")
    for c in places[:3]:
        print(f"  {c['name']} ({c['state']}) pop={c['population']:,} @ {c['lat']},{c['lng']}")
    print("Smallest 3 towns:")
    for c in towns[-3:]:
        print(f"  {c['name']} ({c['state']}) pop={c['population']} code={c['feature_code']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
