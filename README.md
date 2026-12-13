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

- Backend imports and serves; ~40k seeded rows across 6 series (30 days hourly) persisted in Tiger Cloud hypertables.
- All 10 frontend routes return HTTP 200; APIs smoke-tested live (KPIs, map-state, series, anomalies, AI intents, crisis + intervention, scenario runs, PDF bytes).
- **Tiger Cloud verified live:** service `chronos-app` (TimescaleDB 2.32.2 / PG18) — hypertables + continuous aggregates created, KPIs served via `tiger-cloud-sql`, live ticks persist new rows (row counts and `max(time)` advance in the DB).
- **Tiger MCP verified live:** `tiger mcp start` tools (`db_query`, `db_schema`, …) answer AI questions with `execution_source=tiger-mcp` (congestion/energy/AQI/transit/road-priority/rain/co-rising/period intents). Fallbacks (direct read-only SQL, then labelled local-fallback) engage honestly when MCP is down.
- Fixes landed during live verification: hypertables created after commit (Timescale 2.32/PG18 rejects same-transaction creation), planner SQL aligned to continuous-aggregate column names, fresh read-only DB connections per query, in-memory time aligned to DB `max(time)` on restart, scenario input validation returns 400 (not 500) for unknown road/type.

## Known limitations (stated, not hidden)

- Scenario outputs are **illustrative estimates** from documented assumptions (BPR-inspired congestion, emission-proxy AQI, rain×low-lying flood indicator) — not validated forecasts or hydraulic/dispersion models.
- The Docker/local-Postgres path is code-complete but untested here (no Docker/`psql` in this environment); the Tiger-hosted Postgres path above is the verified one. First-run migration/SQL errors surface in `/api/status` errors instead of failing silently.
- Airport Corridor has air/weather sensors but no mapped roads in the city model, so traffic-correlation intents report "no traffic observations" for it rather than inventing data.
- Sensor data is simulated by design (deterministic, persisted, queryable); external weather/AQI APIs can be wired via `WEATHER_API_KEY` later.
