# Tiger Cloud + Tiger MCP Setup (verified against Tiger CLI v0.31.0)

Commands below were checked against the installed binary in this repo’s environment (`tiger version` → 0.31.0, `tiger mcp list`, `tiger mcp get db_query/db_schema`). Sources: tigerdata.com/docs — *Get started with Tiger CLI*, *Integrate Tiger Cloud with your AI Agent (MCP and CLI)*, *Tiger CLI reference*, *Tiger MCP reference*.

## 1. Install Tiger CLI

```powershell
irm https://cli.tigerdata.com/install.ps1 | iex     # Windows PowerShell (verified here)
# macOS:  brew install --cask timescale/tap/tiger-cli
# Linux:  curl -fsSL https://cli.tigerdata.com | sh
tiger version
```

## 2. Authenticate + select project

```powershell
tiger auth login            # opens browser OAuth (or: tiger auth login --headless in containers/SSH)
tiger service list          # verify; create if empty:
tiger service create --name chronos
tiger service get <service_id>   # copy the connection string → DATABASE_URL
```

Credentials live in the OS keychain (fallback `~/.config/tiger/credentials`, 600); config in `~/.config/tiger/config.yaml`.

## 3. Harden MCP (recommended)

```powershell
tiger config set read_only all     # agent can never mutate services/data (prod|all|off)
tiger config list                  # confirm read_only=all, mcp_max_rows=100
```

## 4. Register Tiger MCP with your agent

```powershell
tiger mcp install                  # interactive client picker (claude-code, cursor, codex, vscode…)
# manual equivalent for any MCP client:
#   { "mcpServers": { "tiger": { "command": "tiger", "args": ["mcp", "start"] } } }
tiger mcp list                     # tools/prompts the server exposes
tiger mcp get db_query             # current parameter definitions (they can change per version)
```

CHRONOS does not rely on an external IDE registration: the backend itself launches `tiger mcp start` (stdio) — see `backend/agents/mcp_client.py`.

## 5. Wire CHRONOS

`.env` (see `.env.example`):

```ini
DATABASE_URL=postgresql://tsdbadmin:<password>@<host>:<port>/tsdb
TIGER_SERVICE_ID=<10-char service id from `tiger service list`>
TIGER_MCP_ENABLED=true
```

Restart backend → Settings page should show **Tiger Cloud connected** + **MCP connected**. AI answers will show `execution_source: tiger-mcp` and the SQL Inspector will display the query that `db_query` actually ran.

## Verified Tiger MCP tools used by CHRONOS

| Tool | Key parameters (verified) | CHRONOS use |
|---|---|---|
| `db_query` | `service_id*`, `query` \| `file`, `parameters[]`, `timeout_seconds`, `pooled`, `role` | Execute validated SELECT investigations |
| `db_schema` | `service_id*`, `schema`, `definitions`, `internal` | Schema discovery (status/diagnostics) |
| `service_list` | — | Auth/ connectivity probe |
| `service_get`, `service_metrics_*` | `service_id*` | Diagnostics (Settings) |
| `search_docs`, `view_skill` | varies | Available for operators via their own agent |

Also exposed: `db_extensions_list`, `get_context`, branch/service lifecycle tools (blocked for CHRONOS by read-only mode + our SQL guard).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `authentication required: not logged in` | `tiger auth login` (browser) then restart backend |
| MCP reachable, `connected=false` | Set `TIGER_SERVICE_ID`; confirm `tiger service list` works |
| `tiger: unknown flag: --version` | Use `tiger version` (newer CLI) |
| Query truncated | `mcp_max_rows` cap — aggregate in SQL instead of fetching raw rows |
| Writes refused by MCP | Expected under `read_only=all`; ingestion uses the backend’s own `DATABASE_URL` connection |
