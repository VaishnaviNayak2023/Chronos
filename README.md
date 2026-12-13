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

## Connect real Tiger Cloud (production path)

```powershell
irm https://cli.tigerdata.com/install.ps1 | iex   # Tiger CLI v0.31 verified
tiger auth login                                   # browser OAuth
tiger service list                                 # or: tiger service create --name chronos
tiger config set read_only all                     # lock MCP to read-only
tiger mcp install                                  # registers `tiger mcp start`
```

Then copy `.env.example` → `.env`, set `DATABASE_URL` (from `tiger service get <id>`) plus `TIGER_SERVICE_ID`, restart the backend. Migrations (`database/migrations/001_init.sql`, `database/continuous_aggregates/002_continuous_aggregates.sql`) run automatically on first connect; the simulation engine seeds ~40k rows via batch inserts. Full detail: [docs/tiger-mcp-setup.md](docs/tiger-mcp-setup.md).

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

- Backend imports and serves; ~38.6k seeded rows across 6 series (30 days hourly).
- All 10 frontend routes build (`next build` ✓) and return HTTP 200; APIs smoke-tested (KPIs, map-state, AI intents incl. rain/energy/co-rising/scenario routing, crisis + intervention, PDF bytes, anomaly detection).
- Tiger CLI v0.31.0 installed from the official installer; `tiger mcp list/get` verified real tool names (`db_query`, `db_schema`, `service_list`). Auth requires the operator's browser OAuth — until `tiger auth login` is run, the UI honestly shows **Tiger fallback / MCP offline**.

## Known limitations (stated, not hidden)

- Scenario outputs are **illustrative estimates** from documented assumptions (BPR-inspired congestion, emission-proxy AQI, rain×low-lying flood indicator) — not validated forecasts or hydraulic/dispersion models.
- The Postgres/Tiger path is code-complete but was exercised only against the local fallback in this sandbox (no Tiger credentials/Docker available); first-run migration logs surface any SQL errors in Settings instead of failing silently.
- Sensor data is simulated by design (deterministic, persisted, queryable); external weather/AQI APIs can be wired via `WEATHER_API_KEY` later.
