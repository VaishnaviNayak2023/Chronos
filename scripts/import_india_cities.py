"""Import the India city registry from GeoNames (one-time dataset build).

Downloads https://download.geonames.org/export/dump/IN.zip plus the ADM1
(state) code table, keeps populated places with population >= 10,000 or
administrative seats (PPLC/PPLA*), de-duplicates, and writes
backend/data/india_cities.json sorted by population (desc).

Re-run any time to refresh the registry:
    python scripts/import_india_cities.py
"""
from __future__ import annotations
import io, json, os, sys, urllib.request, zipfile
from datetime import datetime, timezone

MIN_POPULATION = 10000
SEAT_CODES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5"}
IN_URL = "https://download.geonames.org/export/dump/IN.zip"
ADM1_URL = "https://download.geonames.org/export/dump/admin1CodesASCII.txt"

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "backend", "data", "india_cities.json")

def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "chronos-city-import/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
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

def main() -> int:
    print(f"Downloading ADM1 table ...")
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

    best: dict[tuple, dict] = {}
    kept = 0
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) < 15 or p[6] != "P":
            continue
        try:
            pop = int(p[14] or 0)
            lat, lng = float(p[4]), float(p[5])
        except ValueError:
            continue
        if pop < MIN_POPULATION and p[7] not in SEAT_CODES:
            continue
        kept += 1
        state = states.get(p[10].strip(), states.get("IN." + p[10].strip(), p[10].strip()))
        aliases = [a.strip() for a in (p[3].split(",") if len(p) > 3 else [])
                   if a.strip() and a.strip().lower() != p[1].strip().lower()][:5]
        entry = {
            "id": f"in{p[0].strip()}",
            "name": p[1].strip(),
            "asciiname": p[2].strip(),
            "aliases": aliases,
            "state": state,
            "lat": lat,
            "lng": lng,
            "population": pop,
            "feature_code": p[7].strip(),
            "geonameid": p[0].strip(),
        }
        key = (entry["name"].lower(), state.lower(), round(lat, 2), round(lng, 2))
        if key not in best or pop > best[key]["population"]:
            best[key] = entry

    cities = sorted(best.values(), key=lambda c: -c["population"])
    payload = {
        "source": "GeoNames IN.zip (https://www.geonames.org/) — cities with population>=10000 or administrative seats",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "min_population": MIN_POPULATION,
        "count": len(cities),
        "cities": cities,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Parsed rows kept (pre-dedup): {kept}")
    print(f"Wrote {len(cities)} cities -> {OUT} ({os.path.getsize(OUT) / 1e6:.2f} MB)")
    print("Top 5:")
    for c in cities[:5]:
        print(f"  {c['name']} ({c['state']}) pop={c['population']:,} @ {c['lat']},{c['lng']}")
    print("Smallest 3:")
    for c in cities[-3:]:
        print(f"  {c['name']} ({c['state']}) pop={c['population']:,} @ {c['lat']},{c['lng']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
