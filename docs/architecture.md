# CHRONOS Architecture

## System overview

```
SENSOR SIMULATOR (backend/simulation/engine.py, deterministic, seeded)
  │  hourly observations · rush hours · rain episodes · heatwaves · profiles
  ▼
INGESTION (backend/database/store.py)
  ├─ PostgresStore  ── DATABASE_URL set ──▶ Tiger Cloud / TimescaleDB
  │     migrations 001+002 · batch inserts · hypertables · CAGGs · SQL KPIs
  └─ LocalStore     ── no/unreachable URL ▶ labelled in-memory fallback
  │  live tick every ~8s (sim +1h) · crisis profiles injectable
  ▼
FASTAPI (backend/main.py) ── REST /api/* ── WebSocket /ws/live (tick summaries, not raw events)
  ▲                        │
  │                        ▼
AI AGENT (backend/agents/)        NEXT.JS UI (apps/web)
  plan → SQL guard → execute     10 routes · MapLibre twin · Recharts
  ├─ Tiger MCP db_query (preferred, when `tiger mcp start` authenticated + service_id set)
  ├─ direct read-only Postgres SQL (when DATABASE_URL connected)
  └─ local semantic equivalent (fallback, always labelled per-answer)
  optional LLM narrative over fetched evidence only (AI_MODEL_API_KEY)
```

## Key design decisions

1. **One data-layer interface, two honest modes.** `LocalStore`/`PostgresStore` share the query surface (`kpis`, `series`, `snapshot`, `neighborhood_latest`, …). The store mode is exposed in `/api/status` and rendered everywhere (status-bar pill, footer, Settings, per-answer `execution_source`). No code path claims Tiger Cloud is connected when it is not.
2. **Tiger Cloud is the primary target.** Connection string → migrations → hypertables + continuous aggregates → batch-seeded simulated observations → SQL-backed KPIs. The local TimescaleDB Docker image mirrors the same engine for credential-free development.
3. **MCP is a real subprocess protocol, not a label.** `agents/mcp_client.py` spawns `tiger mcp start` and speaks JSON-RPC (`initialize`, `tools/list`, `tools/call`). Tool names were verified against the installed CLI (`tiger mcp list`, `tiger mcp get db_query`): `db_query {service_id*, query, timeout_seconds}`, `db_schema {service_id*, …}`, `service_list`. Status probing is cached (60 s) and never blocks startup.
4. **AI never executes free-form SQL.** A deterministic planner maps intents to parameterized templates; `agents/sqlguard.py` re-validates (single SELECT, blocked keywords, table allowlist incl. CAGG views, mandatory LIMIT ≤ 200) before any execution. Failures produce an explicit error answer — never fabricated numbers. Scenario questions bypass the LLM entirely and call the deterministic engine.
5. **Simulation is a separate, documented model.** `simulation/scenarios.py` (chronos-sim-v1) computes baselines from the previous 14 persisted days and applies explicit multipliers. See `simulation-models.md`.
6. **Live updates are aggregated.** The backend tick generates one simulated hour across all series, persists it, runs anomaly checks lazily, and broadcasts a compact summary over WebSocket; the UI also polls for resilience (90 s max staleness by design, typically 8 s).
7. **Map renders offline.** MapLibre uses an inline dark style (no tile CDN dependency) with GeoJSON layers for neighborhoods/roads/sensors/transit/river/lake. Replace sources with real tiles/GeoJSON for production.

## Security posture

- Secrets (`DATABASE_URL`, API keys) read server-side from env only; never serialized to the browser (Settings shows presence booleans, not values).
- Agent SQL: SELECT-only + allowlist + LIMIT + read-only transaction / MCP read-only mode (`tiger config set read_only all` recommended).
- CORS restricted via `CORS_ORIGINS`; input validated with Pydantic; global exception handler returns structured 500s without stack leaks to clients (details in server logs).

## Failure modes (all surfaced, none silent)

| Failure | Behaviour |
|---|---|
| No `DATABASE_URL` / unreachable | Local fallback mode + amber pill + Settings explanation |
| Tiger CLI missing | MCP status: cli_present=false + install commands |
| Not logged in (`tiger auth login` pending) | MCP server reachable locally, `authenticated=false`, setup steps shown |
| MCP `db_query` error | Answer falls back to backend layer with the MCP error in `execution_note` |
| SQL guard rejection | Query blocked, reason shown in SQL Inspector |
| Backend down | Frontend ErrorState with the exact start command + Retry |
