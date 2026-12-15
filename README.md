# CHRONOS — AI-Powered Smart City Digital Twin

**Make the city understandable across time.** CHRONOS reconstructs the past (Time Machine), monitors the present (live digital twin), simulates futures (Scenario Lab), and investigates anomalies with an evidence-based AI agent backed by **Tiger Cloud / TimescaleDB** and **Tiger MCP**.

![stack](https://img.shields.io/badge/frontend-Next.js%2014%20·%20MapLibre%20·%20Recharts-blue) ![backend](https://img.shields.io/badge/backend-FastAPI%20·%20Python-green) ![db](https://img.shields.io/badge/database-Tiger%20Cloud%20·%20TimescaleDB-orange)

> **🟢 Live now:** the app is deployed at **https://chronos-web-vahi.onrender.com** (backend API: https://chronos-backend-3sm6.onrender.com — try [`/api/status`](https://chronos-backend-3sm6.onrender.com/api/status)). It runs on Render's free tier, so after ~15 minutes idle the first visit can take ~30–60 seconds to wake up; everything else is the real Tiger Cloud data. Deployment details: [docs/DEPLOY.md](docs/DEPLOY.md).

## CHRONOS in plain words (no technical background needed)

Think of CHRONOS as a **control room for a city** — one screen where you can look at a city, travel back in time, try out "what if" situations, and ask questions in normal English. Everything below is demonstrated live in the app; the technical sections further down explain how it is built.

- **See the present:** the home screen (Overview) is a live city map with headline numbers — how bad traffic is, how clean the air is, how warm it is, how much electricity the city is using, and whether anything unusual is happening.
- **Travel into the past:** the **Time Machine** lets you drag a timeline back over the last 30 days and watch the map, numbers and charts change to match that exact moment — or press play and watch a day unfold. You can also compare "today at 8 am" with "the same time last week".
- **Try the future:** the **Scenario Lab** answers questions like *"What if this road closes for two hours?"* or *"What if it rains heavily?"* You pick a situation, press a button, and see the estimated effects on traffic, air, flooding risk and electricity — next to what would normally happen. These are clearly-labelled estimates based on simple, stated assumptions, not official forecasts.
- **Ask questions:** the **AI Intelligence** page (or the chat drawer) answers questions such as *"Which area has the worst traffic right now?"* using only numbers actually stored in the database, and shows its working — the exact query it ran, the values it found, and how confident it is. It never makes numbers up.
- **Explore real places:** the **Real Cities** page goes beyond the built-in fictional city (NOVA CITY). Search any of 5 curated cities, 5,006 Indian towns, or ~540,000 villages and see live weather, air quality, traffic speeds where available, nearby real roads, nearby air-quality measuring stations, the last 30 days of real weather/air history as a chart, real bus timetables for 11 cities, and — for Delhi, Bengaluru, Mumbai, Pune and Ahmedabad — buses moving live right now.

> **The honesty promise, in simple terms:** numbers that are simulated are always labelled "SIM". Numbers that are real say where they came from (a weather service, a traffic service, a measuring station, a bus timetable). If a real feed isn't connected, the app says "unavailable" instead of inventing data. A small pill at the top of every page shows whether the database and AI connection are genuinely live.

### Words you may hear in this app

| Word | Meaning |
|---|---|
| **Digital twin** | A living copy of a city on a map, updated with sensor readings as they arrive. |
| **Sensor** | A measuring point — e.g. a traffic counter on a road, or an air-quality station. |
| **AQI** | Air Quality Index: one number summarising air pollution (higher = worse). CHRONOS uses the US EPA scale based on fine particles (PM2.5), and says so wherever it appears. |
| **Snapshot** | A picture of a real place at one moment — its current weather, air and traffic. |
| **Scenario** | A "what if" test, such as closing a road or a heavy-rainstorm day. |
| **Crisis simulation** | A ready-made worst-case demo (rush-hour traffic + heavy rain together) so you can watch the city react and try interventions. |
| **GTFS** | The standard file format cities publish bus/train timetables in. CHRONOS can load a city's timetable and show where buses are *scheduled* to be (schedules, not live GPS). |
| **Database (Tiger Cloud)** | Where all readings are stored so the past can be replayed. Think of it as the city's long memory. |
| **SQL Inspector** | The AI assistant's working shown in the open: the exact database question it asked, so anyone can audit the answer. |

## Quick start (works with zero credentials)

```powershell
# Backend (Python 3.11+)
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000

# Frontend (Node 18+)
cd ../apps/web
npm install
npm run dev        # or: npm run build && npm start
```

Open http://localhost:3000 → redirects to the Overview command center.

> **Not a developer?** The commands above are the "developer way" (they start the two halves of the app separately). The easiest way to just *see* CHRONOS is the Docker way in the next sections: install Docker Desktop (free), run `docker compose up` inside this folder, then open http://localhost:3000 in your browser. No accounts or keys are needed — the built-in simulated city works immediately, and the top status pill will honestly say whether the cloud database is connected or running in local demo mode.

> **Honesty guarantee:** without Tiger credentials the backend runs in a clearly labelled `local-simulation-fallback` mode (status bar pill turns amber, Settings explains why). It never pretends Tiger Cloud or MCP is connected. Set `DATABASE_URL` to a Tiger Cloud service and the same code populates real hypertables and serves KPIs with SQL.

## Real cities (live snapshots)

The default dataset is the labelled simulation, but real places are served live via Open-Meteo (weather + CAMS air quality, no key; AQI = US EPA PM2.5 breakpoints):

- `GET /api/cities?q=indore` — search 5 curated cities + the India registry (**5,006 towns** with population ≥10k or administrative seats, plus **540,603 villages/small places**, imported from GeoNames by `scripts/import_india_cities.py` → `backend/data/india_cities.json` / `india_places.tsv.gz`; re-run the script to refresh). Results are disambiguated by state and ranked exact→prefix→contains, then population; villages rank after towns (tier penalty) but are fully snapshot-able by id.
- `GET /api/real/snapshot?city=<id>` — curated cities sample their neighborhoods; registry towns/villages sample a labelled **3×3 modelled grid** around their centre (`points_source=registry-grid-3x3` / `registry-place-grid-3x3`, centre first, ~10 km / ~5 km cells — model-grid resolution stated in the payload, duplicate cells called out). `?lat=..&lng=..&name=..` snapshots any coordinates. Snapshots fuse the nearest OpenAQ station with measured PM2.5 in the last 48h within 25 km as `ground_station` (measured truth, labelled with provider + observed time; otherwise modelled-only) and derive a TomTom `traffic_summary` over sampled points when traffic is configured.
- **Real history (replayable past for real places):** `POST /api/real/history/backfill?city=<id>&days=30` backfills hourly ERA5 weather + CAMS air history from the free Open-Meteo archive APIs into Tiger (`source='open-meteo-archive'`, idempotent batched inserts; archive lag ~5 days, missing hours skipped never interpolated); `GET /api/real/history` returns the merged series + stats. The Real Cities page renders an hourly AQI chart from it, and the AI agent answers archive questions ("Summarize the archived real air history…", intent `real_history`) over those rows.
- **Real-city what-if:** `POST /api/real/scenario?city=&scenario_type=traffic_surge|road_closure|heavy_rainfall|combined_crisis` applies the Scenario Lab's published formulas to *measured* snapshot baselines (TomTom speeds, Open-Meteo air) — first-order estimates with assumptions stated.
- **Road-network assignment model (real cities):** `POST /api/real/network-scenario?city=&scenario_type=traffic_surge|road_closure|combined_crisis&road_name=&traffic_increase_pct=` builds a graph from real OpenStreetMap arterial geometry (motorway…tertiary, full detail, ≤60 m junction stitching at way endpoints), snaps snapshot zones to it (zones outside the largest connected component are dropped and named in the response), calibrates a gravity OD matrix so baseline link saturation matches the measured TomTom congestion ratio, and assigns demand (BPR link performance + successive averages) — closures genuinely reroute through the real street graph. Highway-class capacities are documented planning defaults and OSM lane data is incomplete for much of India, so results stay labelled illustrative estimates; assumptions are returned in every response. Large cities take ~1 minute on first run (Overpass fetch is cached 1h afterwards).
- **Measured traffic accrual:** `POST /api/real/traffic/record?city=` persists one TomTom flow sample set into `real_traffic_samples` (migration `004_real_traffic_samples.sql`, separate from the simulation hypertables); `GET /api/real/traffic/history` returns hourly means. A background loop records hourly for `TRAFFIC_RECORD_CITIES` (default: all curated cities) while the backend runs — history accrues forward only (no free historical traffic archive exists).
- **PurpleAir (optional):** `GET /api/real/purpleair?city=` queries community PurpleAir sensors near a place when `PURPLEAIR_API_KEY` is set; without a key it honestly reports unavailable (coverage in India is sparse anyway — CPCB/OpenAQ ground fusion remains primary).
- Fetches are batched into one request per data kind and cached per point (`REAL_SNAPSHOT_TTL_S`, default 1800s, response carries a `cached` flag) to respect free-tier limits. Traffic is live only with `TOMTOM_API_KEY`; otherwise reported unavailable — never simulated as real. Snapshots are not persisted into the simulation hypertables.
- **Bundled GTFS transit:** `GET /api/real/gtfs/feeds` lists downloadable real static feeds — Bengaluru (BMTC, ODbL) plus Delhi, Mumbai, Hyderabad, Chennai, Pune, Kolkata, Ahmedabad, Kochi, Jaipur and Lucknow via reclaim.city's India_GTFS mirrors of operator feeds (each download+parse verified; default expansion date = today in the agency timezone). `POST /api/real/gtfs/ingest-bundled?city=delhi` expands one service date into `transit_metrics` rows (`source='gtfs-scheduled'`, idempotent on `(time, vehicle_id)`) — schedules, not live positions. `POST /api/real/gtfs/ingest` accepts an uploaded feed zip; `POST /api/real/gtfs/preview` summarizes without ingesting.
- **Live bus positions (GTFS-Realtime):** `GET /api/real/gtfs/realtime/feeds` lists verified-live vehicle-position feeds (Delhi, Bengaluru, Mumbai, Pune, Ahmedabad, plus the TGSRTC/APSRTC/OSRTC/Haryana statewide feeds, Gurugram and Chandigarh tricity — via reclaim.city mirrors); `POST /api/real/gtfs/realtime/ingest?feed=delhi` persists one protobuf snapshot at the feed timestamp (`source='gtfs-realtime'`, delay vs schedule NULL — never invented). An optional `GTFS_RT_API_KEY` env var is sent as `x-api-key` for operators that require one.

## Connect real Tiger Cloud (production path)

```powershell
irm https://cli.tigerdata.com/install.ps1 | iex   # Tiger CLI v0.31 verified
tiger auth login                                   # browser OAuth
tiger service list                                 # or: tiger service create --name chronos
tiger config set read_only all                     # lock MCP to read-only
tiger mcp install                                  # registers `tiger mcp start`
```

Then copy `.env.example` → `.env`, set `DATABASE_URL` (from `tiger service get <id>`) plus `TIGER_SERVICE_ID`, restart the backend. Migrations (`database/migrations/001_init.sql`, `002_continuous_aggregates.sql`, `003_metric_source.sql`) run automatically on first connect (skipped once the schema exists — replaying DDL every boot can deadlock against concurrent instances' transactions, fixed after it wedged a deploy live); `004_real_traffic_samples.sql` is applied manually (already applied to the production Tiger). The simulation engine seeds ~40k rows via batch inserts. Full detail: [docs/tiger-mcp-setup.md](docs/tiger-mcp-setup.md).

Docker alternative (local TimescaleDB mirror of the Tiger engine): `docker compose up` (db + backend + web). See [docker-compose.yml](docker-compose.yml).

**Permanent cloud deploy:** a [Render Blueprint](render.yaml) (`chronos-backend` + `chronos-web`, Docker) pointed at your Tiger Cloud `DATABASE_URL` — step-by-step runbook in [docs/DEPLOY.md](docs/DEPLOY.md).

## What to click in the demo (5 minutes)

1. **Overview** — live KPIs, MapLibre twin, trend charts, events, anomalies. Change the range (15m → 30d); everything re-queries.
2. **Digital Twin** — switch Traffic / Air / Weather / Energy / Transit modes; click any sensor for its reading + 24h history.
3. **Time Machine** — drag the timeline to any of the last 720 hours; play it; enable *Past vs Present* for 7-day deltas.
4. **Scenario Lab** — run *Road Closure* on Central Avenue, then *Launch City Crisis Simulation*, then *Simulate Intervention*. Baseline vs scenario chart + assumptions are shown; runs persist.
5. **AI Intelligence** — ask “Which neighborhood has the highest congestion right now?”, expand the **SQL Inspector**, then “Simulate closing Central Avenue for 2 hours”.
6. **Reports** — generate any report and download the PDF. **Settings** — live Tiger/MCP connection state and setup commands.

## Architecture

```
Sensor simulator ─▶ Python ingestion engine ─▶ Tiger Cloud / TimescaleDB (hypertables)
                                                      │            │
                                          continuous aggregates   Tiger MCP (db_query/db_schema)
                                                      │            │
                                                      └────FastAPI─┘
                                                           │  WebSocket ticks
                                                           ▼
                                              Next.js UI (10 pages + AI drawer)
```

Separation of concerns: the backend uses trusted read/write SQL; the AI agent uses Tiger MCP (`tiger mcp start`, stdio JSON-RPC) for discovery/analytics when connected, with a strict SQL guard (SELECT-only, table allowlist, LIMIT, timeouts). Credentials never reach the browser. Details: [docs/architecture.md](docs/architecture.md) · schema: [docs/database.md](docs/database.md) · models: [docs/simulation-models.md](docs/simulation-models.md).

## Repository layout

```
apps/web/            Next.js 14 App Router frontend (10 routes, MapLibre twin, Recharts, Framer Motion)
backend/
  main.py            FastAPI app: REST + WebSocket live ticks + crisis demo endpoints
  simulation/        NOVA CITY geography, deterministic engine, Scenario Lab math
  database/store.py  Tiger/Postgres store (hypertable SQL) + labelled local fallback
  agents/            SQL guard, Tiger MCP stdio client, evidence-based investigator
  analytics/         z-score anomaly detection
  services/          reports + PDF generation
database/migrations/ 001_init.sql (schema + hypertables), 002 continuous aggregates
docs/                architecture, database, tiger-mcp-setup, simulation-models
scripts/             setup / ingestion / smoke-test helpers
```

## Verification performed

> This section is the technical evidence log — what was actually run and tested, for reviewers who want receipts. Non-technical readers can skip it; the short version is: the database, AI agent, scenario engine, reports and every page were exercised live, automated tests pass, and a scripted browser click-through passes 25/25 steps with no errors.

- Backend imports and serves; ~40k seeded rows across 6 series (30 days hourly) persisted in Tiger Cloud hypertables.
- All 10 frontend routes return HTTP 200; APIs smoke-tested live (KPIs, map-state, series, anomalies, AI intents, crisis + intervention, scenario runs, PDF bytes).
- **Tiger Cloud verified live:** service `chronos-app` (TimescaleDB 2.32.2 / PG18) — hypertables + continuous aggregates created, KPIs served via `tiger-cloud-sql`, live ticks persist new rows (row counts and `max(time)` advance in the DB).
- **Tiger MCP verified live:** `tiger mcp start` tools (`db_query`, `db_schema`, …) answer AI questions with `execution_source=tiger-mcp` (congestion/energy/AQI/transit/road-priority/rain/co-rising/period intents). Fallbacks (direct read-only SQL, then labelled local-fallback) engage honestly when MCP is down.
- Fixes landed during live verification: hypertables created after commit (Timescale 2.32/PG18 rejects same-transaction creation), planner SQL aligned to continuous-aggregate column names, fresh read-only DB connections per query, in-memory time aligned to DB `max(time)` on restart, scenario input validation returns 400 (not 500) for unknown road/type.
- **Real-feed ingestion verified in Tiger:** migration `003_metric_source.sql` adds a `source` provenance column ('simulation' vs 'open-meteo-live'); `POST /api/real/ingest` persists live snapshots (Indore test: +1 weather/+1 air row, re-ingest idempotent at +0), `GET /api/real/ingested` reports per-table source counts. Optional poller via `REAL_INGEST_CITIES`/`REAL_INGEST_INTERVAL_S` (off unless configured).
- **OSM roads & stations:** `GET /api/real/roads` returns real OpenStreetMap geometry around any city point (verified: 400 ways within 3 km of Indore centre). `GET /api/real/stations` returns live ground stations via OpenAQ v3 (verified with key in `.env`: Indore 9 stations, Bengaluru 10, latest PM2.5 with EPA-derived AQI; parameter names mapped from each location's sensor list, search radius capped at OpenAQ's 25 km limit). Without a key the endpoint honestly reports unavailable (OpenAQ v2 was retired).
- **GTFS scheduled ingestion (verified live in Tiger):** `expand_schedule` in `services/gtfs.py` expands one service date of a static feed into `transit_metrics` rows (`source='gtfs-scheduled'`; GTFS ≥24:00 times roll to next day; passenger/occupancy NULL, delay 0 = on-schedule, speed derived between stops). Bundled BMTC Bengaluru feed downloaded and ingested: 67,343 trips / 62,794 active, ~400k rows per service day (800,000 rows across the two ingested service days, idempotent re-ingest). Upload preview (`POST /api/real/gtfs/preview`) also verified; garbage input → 400. Simulation KPIs filter `source='simulation'`, so GTFS rows never pollute the NOVA CITY twin.
- **Time-series continuity:** `scripts/backfill_sim_gaps.py` regenerates missing simulation hours tick-identically (the engine's `tick()` is time-addressed/deterministic) — verified **0 missing hours** across all sim tables after backfill. `scripts/ingest_bmtc_gtfs.py` is the CLI equivalent of the bundled-GTFS endpoint.
- **Tests:** `backend/tests/test_core.py` (32 pytest tests: AQI breakpoints, SQL guard, scenario validation, Airport Corridor traffic fix, registry/places search+cache+grid sampling, GTFS parser + schedule expansion, history row-building, GTFS-RT parsing, real what-if math, road-network assignment on a synthetic grid (surge + closure reroute), PurpleAir parser/no-key gating, traffic-recorder rows, agent real-history intent, LLM gating, OpenAQ no-key gating, KPI NULL-window fallback) all pass; `scripts/smoke_test.py` passes 21/21 against the live stack (incl. history backfill+read, real what-if, PurpleAir gating shape, recorded-traffic history endpoint); `next build` passes with all 13 routes including `/real-cities`; headless-Edge browser QA passes **25/25 steps** across all pages — zero console/page errors (see limitations).
- **Real-city history / RT / multi-city GTFS (verified live in Tiger):** Indore 30-day archive backfill = 720 weather + 720 air hours (`open-meteo-archive`; worst AQI 176 at 2026-12-09 19:00 UTC, PM2.5 avg 49.3 µg/m³) and the AI `real_history` intent answers over it via Tiger MCP. GTFS-Realtime ingested live: Delhi 6,054 vehicles, Bengaluru 5,214, Mumbai 1,745, TGSRTC statewide 8,661 positions at feed timestamps. Delhi GTFS bundled ingest defaults to today's service date (65,322 active trips); Pune verified live too (7,011 stops / 689 routes / 9,738 trips). Registry snapshot for Indore now returns 9 labelled grid points (`registry-grid-3x3`); real what-if surge on Bengaluru moved avg congestion 0.28 → 0.42 at +30% demand (measured TomTom baselines).
- **Road-network model (verified live):** Bengaluru surge +30% → vehicle-hours 1,737 → 2,286 h (+31.6%) over a 14,570-way / 130,305-link OSM arterial graph, demand served 100%; Indore closure of Jawahar Marg rerouted with +2.5% vehicle-hours detour, demand still served 100% (via `POST /api/real/network-scenario`, ~25–80 s per run depending on city size). **Traffic recorder:** migration 004 applied to production Tiger; `POST /api/real/traffic/record?city=bengaluru` inserted 6 measured TomTom points and `GET /api/real/traffic/history` serves them back. **Boot-lock fix:** schema DDL no longer replays on every startup (a zombie idle-in-transaction from a dead instance wedged all boots behind AccessExclusive locks; `pg_terminate_backend` on the blocker cleared it, and the skip-if-exists guard prevents recurrence).
- **Docker runtime-tested:** Docker Desktop installed via winget (engine 29.10.1, WSL2); full stack `docker compose up -d --build` verified end-to-end (fresh local TimescaleDB seeded by the container backend, real-ingest + GTFS + TomTom all exercised inside Docker, smoke 15/15). See limitations for the three bugs this caught.

## Known limitations (stated, not hidden)

> In short: scenario numbers are educated estimates, not official forecasts; real traffic/air/transit data only appear where a real feed is connected and covers that place; and anything unavailable is labelled unavailable rather than filled in with invented values. The details:

- Scenario outputs are **illustrative estimates** from documented assumptions (BPR-inspired congestion, emission-proxy AQI, rain×low-lying flood indicator) — not validated forecasts or hydraulic/dispersion models.
- The Docker/local-Postgres path is now runtime-tested (Docker Desktop 29.10.1 on WSL2, installed for this test): `docker compose up -d --build` brings up TimescaleDB (healthy), backend (seeds ~38k rows, KPIs via `tiger-cloud-sql`) and web (all routes 200; smoke suite 15/15 against the stack, AI via direct read-only SQL since MCP is off in compose). The test found and fixed three real bugs: missing `apps/web/Dockerfile` (created, with build-arg for `NEXT_PUBLIC_API_BASE`), a compose volume that shadowed the backend's Python `database` package (remounted to `/database`), and `python-multipart` missing from requirements (GTFS upload). First-run engine crash/corrupt image pull was an environment hiccup, recovered by `docker system prune -a -f` + clean rebuild. Migration/SQL errors still surface in `/api/status` errors instead of failing silently.
- Real traffic is verified live with TomTom (key configured in `.env` only — never commit it; compose passes it through as `${TOMTOM_API_KEY:-}`): snapshots return per-point current/free-flow speeds, travel times and closure flags, plus a derived city `traffic_summary`. Without a key, endpoints report unavailable, never fake it. Real transit: bundled static GTFS schedules are ingested for Bengaluru, Delhi, Mumbai, Hyderabad, Chennai, Pune, Kolkata, Ahmedabad, Kochi, Jaipur and Lucknow (`gtfs-scheduled`); other cities use the upload endpoints — scheduled times are never presented as live vehicle positions. Live GTFS-Realtime positions are ingested for Delhi, Bengaluru, Mumbai, Pune and Ahmedabad plus the TGSRTC/APSRTC/OSRTC/Haryana statewide feeds, Gurugram and Chandigarh tricity (reclaim.city mirrors, freshness = feed timestamp in every response); cities without a published realtime feed remain schedule-only — that is an operator data-availability limit, not a code path. Real-city history is backfillable on demand from the Open-Meteo archive (ERA5/CAMS modelled grid, ~5-day lag, centre point per place); historical *traffic* has no free archive source, so real traffic history accrues only from the hourly TomTom recorder (`real_traffic_samples`) going forward from first recording. Real places get two labelled what-if tiers: the first-order `/api/real/scenario` on measured baselines, and `/api/real/network-scenario`, an OSM-graph assignment model (gravity OD calibrated to measured congestion, BPR + successive averages; highway-class capacities are planning defaults, OSM lane data incomplete in much of India, zones outside the connected modelled area are dropped and named — illustrative estimates, not validated forecasts; first run per city takes ~1 minute while Overpass is fetched, then cached). PurpleAir is env-gated (`PURPLEAIR_API_KEY`) and reports unavailable without one. OpenAQ v3 ground-station readings are verified live (key in `.env` only, compose passthrough `${OPENAQ_API_KEY:-}`; without a key the stations endpoint reports unavailable rather than faking data) — real snapshots cover modelled weather/air quality, TomTom traffic speeds, nearest-station measured PM2.5 where a station reported within 48h, and nearby CPCB/MPPCB ground stations where OpenAQ has coverage.
- Browser-level click-through QA runs headless Edge via puppeteer-core (script kept outside the repo in `%TEMP%\chronos-qa`): the full run passes **25/25 steps** across all pages with zero console/page errors and no 4xx/5xx responses (overview KPIs, twin map, traffic/environment/energy pages, Time Machine playback, Scenario Lab run + crisis launch, MCP-backed AI answer with SQL Inspector, report PDF bytes, Real Cities search→snapshot→TomTom line→ingest→OSM roads→OpenAQ stations, Settings). Fixes landed from earlier QA failures: Overpass timeout raised with retry, an invalid `<p><div>` nesting on `/ai` removed (hydration errors), and the AI step's wait condition corrected to the rendered EVIDENCE/SQL-Inspector block (the original condition matched static page text and could never pass).
