# CHRONOS — AI-Powered Smart City Digital Twin

**Make the city understandable across time.** CHRONOS reconstructs the past (Time Machine), monitors the present (live digital twin), simulates futures (Scenario Lab), and investigates anomalies with an evidence-based AI agent backed by **Tiger Cloud / TimescaleDB** and **Tiger MCP**.

![stack](https://img.shields.io/badge/frontend-Next.js%2014%20·%20MapLibre%20·%20Recharts-blue) ![backend](https://img.shields.io/badge/backend-FastAPI%20·%20Python-green) ![db](https://img.shields.io/badge/database-Tiger%20Cloud%20·%20TimescaleDB-orange)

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

> **Honesty guarantee:** without Tiger credentials the backend runs in a clearly labelled `local-simulation-fallback` mode (status bar pill turns amber, Settings explains why). It never pretends Tiger Cloud or MCP is connected. Set `DATABASE_URL` to a Tiger Cloud service and the same code populates real hypertables and serves KPIs with SQL.

## Real cities (live snapshots)

The default dataset is the labelled simulation, but real places are served live via Open-Meteo (weather + CAMS air quality, no key; AQI = US EPA PM2.5 breakpoints):

- `GET /api/cities?q=indore` — search 5 curated cities + the India registry (**5,017 towns** with population ≥10k or administrative seats, imported from GeoNames by `scripts/import_india_cities.py` → `backend/data/india_cities.json`; re-run the script to refresh). Results are disambiguated by state and ranked exact→prefix→contains, then population.
- `GET /api/real/snapshot?city=<id>` — curated cities sample their neighborhoods; registry cities sample the town centre (`points_source=registry-center`, honest grid resolution). `?lat=..&lng=..&name=..` snapshots any coordinates.
- Fetches are batched into one request per data kind and cached per point (`REAL_SNAPSHOT_TTL_S`, default 1800s, response carries a `cached` flag) to respect free-tier limits. Traffic is live only with `TOMTOM_API_KEY`; otherwise reported unavailable — never simulated as real. Snapshots are not persisted into the simulation hypertables.

## Connect real Tiger Cloud (production path)

```powershell
irm https://cli.tigerdata.com/install.ps1 | iex   # Tiger CLI v0.31 verified
tiger auth login                                   # browser OAuth
tiger service list                                 # or: tiger service create --name chronos
tiger config set read_only all                     # lock MCP to read-only
tiger mcp install                                  # registers `tiger mcp start`
```

Then copy `.env.example` → `.env`, set `DATABASE_URL` (from `tiger service get <id>`) plus `TIGER_SERVICE_ID`, restart the backend. Migrations (`database/migrations/001_init.sql`, `002_continuous_aggregates.sql`, `003_metric_source.sql`) run automatically on first connect; the simulation engine seeds ~40k rows via batch inserts. Full detail: [docs/tiger-mcp-setup.md](docs/tiger-mcp-setup.md).

Docker alternative (local TimescaleDB mirror of the Tiger engine): `docker compose up` (db + backend + web). See [docker-compose.yml](docker-compose.yml).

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

- Backend imports and serves; ~40k seeded rows across 6 series (30 days hourly) persisted in Tiger Cloud hypertables.
- All 10 frontend routes return HTTP 200; APIs smoke-tested live (KPIs, map-state, series, anomalies, AI intents, crisis + intervention, scenario runs, PDF bytes).
- **Tiger Cloud verified live:** service `chronos-app` (TimescaleDB 2.32.2 / PG18) — hypertables + continuous aggregates created, KPIs served via `tiger-cloud-sql`, live ticks persist new rows (row counts and `max(time)` advance in the DB).
- **Tiger MCP verified live:** `tiger mcp start` tools (`db_query`, `db_schema`, …) answer AI questions with `execution_source=tiger-mcp` (congestion/energy/AQI/transit/road-priority/rain/co-rising/period intents). Fallbacks (direct read-only SQL, then labelled local-fallback) engage honestly when MCP is down.
- Fixes landed during live verification: hypertables created after commit (Timescale 2.32/PG18 rejects same-transaction creation), planner SQL aligned to continuous-aggregate column names, fresh read-only DB connections per query, in-memory time aligned to DB `max(time)` on restart, scenario input validation returns 400 (not 500) for unknown road/type.
- **Real-feed ingestion verified in Tiger:** migration `003_metric_source.sql` adds a `source` provenance column ('simulation' vs 'open-meteo-live'); `POST /api/real/ingest` persists live snapshots (Indore test: +1 weather/+1 air row, re-ingest idempotent at +0), `GET /api/real/ingested` reports per-table source counts. Optional poller via `REAL_INGEST_CITIES`/`REAL_INGEST_INTERVAL_S` (off unless configured).
- **OSM roads & stations:** `GET /api/real/roads` returns real OpenStreetMap geometry around any city point (verified: 400 ways within 3 km of Indore centre). `GET /api/real/stations` returns live ground stations via OpenAQ v3 (verified with key in `.env`: Indore 9 stations, Bengaluru 10, latest PM2.5 with EPA-derived AQI; parameter names mapped from each location's sensor list, search radius capped at OpenAQ's 25 km limit). Without a key the endpoint honestly reports unavailable (OpenAQ v2 was retired).
- **GTFS preview:** `POST /api/real/gtfs/preview` parses an uploaded GTFS zip (stops/routes/trips/stop_times counts + samples); garbage input → 400. No feed is bundled — transit ingestion per city remains future work.
- **Tests:** `backend/tests/test_core.py` (19 pytest tests: AQI breakpoints, SQL guard, scenario validation, Airport Corridor traffic fix, registry search/cache, GTFS parser, LLM gating, OpenAQ no-key gating, KPI NULL-window fallback) all pass; `scripts/smoke_test.py` passes 15/15 against the live stack; `next build` passes with all 11 routes including `/real-cities`.
- **Docker runtime-tested:** Docker Desktop installed via winget (engine 29.10.1, WSL2); full stack `docker compose up -d --build` verified end-to-end (fresh local TimescaleDB seeded by the container backend, real-ingest + GTFS + TomTom all exercised inside Docker, smoke 15/15). See limitations for the three bugs this caught.

## Known limitations (stated, not hidden)

- Scenario outputs are **illustrative estimates** from documented assumptions (BPR-inspired congestion, emission-proxy AQI, rain×low-lying flood indicator) — not validated forecasts or hydraulic/dispersion models.
- The Docker/local-Postgres path is now runtime-tested (Docker Desktop 29.10.1 on WSL2, installed for this test): `docker compose up -d --build` brings up TimescaleDB (healthy), backend (seeds ~38k rows, KPIs via `tiger-cloud-sql`) and web (all routes 200; smoke suite 15/15 against the stack, AI via direct read-only SQL since MCP is off in compose). The test found and fixed three real bugs: missing `apps/web/Dockerfile` (created, with build-arg for `NEXT_PUBLIC_API_BASE`), a compose volume that shadowed the backend's Python `database` package (remounted to `/database`), and `python-multipart` missing from requirements (GTFS upload). First-run engine crash/corrupt image pull was an environment hiccup, recovered by `docker system prune -a -f` + clean rebuild. Migration/SQL errors still surface in `/api/status` errors instead of failing silently.
- Real traffic is verified live with TomTom (key configured in `.env` only — never commit it; compose passes it through as `${TOMTOM_API_KEY:-}`): snapshots return per-point current/free-flow speeds, travel times and closure flags. Without a key, endpoints report unavailable, never fake it. Real transit still needs per-city GTFS feeds (preview parser exists, no bundled feed); OpenAQ v3 ground-station readings are verified live (key in `.env` only, compose passthrough `${OPENAQ_API_KEY:-}`; without a key the stations endpoint reports unavailable rather than faking data) — real snapshots cover modelled weather/air quality, TomTom traffic speeds, and nearby CPCB/MPPCB ground stations where OpenAQ has coverage.
- Browser-level click-through QA runs headless Edge via puppeteer-core (script kept outside the repo in `%TEMP%\chronos-qa`): first full pass 21/23 across all 11 routes (AI answer flow + OSM-roads timeout failed); after fixes (Overpass 45s→90s client timeout with retry, and removing an invalid `<p><div>` nesting on `/ai` that caused React hydration errors #418/#423) the targeted rerun passes 8/8 with zero console/page errors and no 4xx/5xx responses.
