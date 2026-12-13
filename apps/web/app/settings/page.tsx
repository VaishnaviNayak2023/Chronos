"use client";
import { useState } from "react";
import { Database, Plug, RefreshCw, Play, RotateCcw, Siren, CheckCircle2, XCircle, TerminalSquare } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { apiPost, fmtInt, fmtTime } from "@/lib/api";
import { Card, PanelTitle, Badge, ErrorState } from "@/components/ui";

const PROFILES = ["normal", "heavy_traffic", "heavy_rainfall", "heatwave", "energy_spike", "combined_crisis"];

function Row({ ok, warn, label, detail }: { ok?: boolean; warn?: boolean; label: string; detail?: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2.5 rounded-md border border-[#141c2e] bg-black/25 px-3 py-2.5">
      {ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-400" />
        : warn ? <Plug size={16} className="mt-0.5 shrink-0 text-amber-400" />
        : <XCircle size={16} className="mt-0.5 shrink-0 text-red-400" />}
      <div className="min-w-0">
        <p className="text-[13px] font-medium text-slate-100">{label}</p>
        {detail && <div className="mt-0.5 text-[12px] leading-relaxed text-slate-400">{detail}</div>}
      </div>
    </div>
  );
}

export default function SettingsPage() {
  const status = useApi<any>(`/api/status`, [], 8000);
  const [profile, setProfile] = useState("normal");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(fn: () => Promise<any>, label: string) {
    setBusy(true); setMsg(null);
    try { const r = await fn(); setMsg(`${label} → ${JSON.stringify(r).slice(0, 220)}`); status.reload(); }
    catch (e: any) { setMsg(`Failed: ${String(e.message || e)}`); }
    finally { setBusy(false); }
  }

  if (status.error) return <ErrorState message={status.error} onRetry={status.reload} />;
  const st = status.data;
  const mcp = st?.mcp || {};

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-bold text-slate-50">Settings &amp; Connections</h2>
        <p className="text-[12px] text-slate-500">Honest connection state — CHRONOS never pretends Tiger Cloud or MCP is connected when it is not.</p>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <PanelTitle title="Tiger Cloud / TimescaleDB" sub="Primary persistent data layer" right={<Database size={16} className="text-slate-500" />} />
          <div className="space-y-2 px-4 pb-4">
            <Row ok={st?.tiger_connected} warn={!st?.tiger_connected}
              label={st?.tiger_connected ? "Connected to Tiger Cloud (Postgres/TimescaleDB)" : "Not connected — labelled local fallback active"}
              detail={<>
                <p>Mode: <span className="font-mono text-slate-200">{st?.mode || "…"}</span> · DATABASE_URL {st?.database_url_configured ? <span className="text-emerald-300">configured</span> : <span className="text-amber-300">not set</span>}</p>
                {st?.tiger_error && <p className="text-amber-300">{st.tiger_error}</p>}
                <p className="mt-1">To connect real Tiger Cloud: create a service (<span className="font-mono">tiger service create</span>), copy its connection string into <span className="font-mono">DATABASE_URL</span>, restart the backend. Migrations in <span className="font-mono">database/migrations/001_init.sql</span> create hypertables; <span className="font-mono">002_continuous_aggregates.sql</span> adds CAGGs + refresh policies.</p>
              </>} />
            {st && (
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(st.dataset?.rows || {}).map(([k, v]: any) => <Badge key={k} tone="slate">{k}: {fmtInt(v)}</Badge>)}
                <Badge tone="cyan">total {fmtInt(st.dataset?.total_rows)}</Badge>
              </div>
            )}
            <p className="text-[11px] text-slate-500">Dataset window: {st ? `${fmtTime(st.dataset.start)} → ${fmtTime(st.dataset.end)}` : "…"}</p>
          </div>
        </Card>

        <Card>
          <PanelTitle title="Tiger MCP" sub="Bundled with Tiger CLI (`tiger mcp start`)" right={<TerminalSquare size={16} className="text-slate-500" />} />
          <div className="space-y-2 px-4 pb-4">
            <Row ok={mcp.connected} warn={!mcp.connected}
              label={mcp.connected ? "MCP connected — AI investigations run via db_query" : "MCP offline — investigations use the backend data layer (labelled per answer)"}
              detail={<>
                <p>CLI: <span className="font-mono text-slate-200">{mcp.cli_present ? mcp.cli_path : "not found"}</span> · service_id {mcp.service_id_configured ? <span className="font-mono text-emerald-300">{mcp.service_id}</span> : <span className="text-amber-300">not configured</span>}</p>
                {mcp.error && <p className="text-amber-300">{mcp.error}</p>}
                {mcp.tools?.length > 0 && <p className="mt-1 text-[11px]">Tools visible: <span className="font-mono text-slate-300">{mcp.tools.slice(0, 8).join(", ")}{mcp.tools.length > 8 ? ` … +${mcp.tools.length - 8}` : ""}</span></p>}
              </>} />
            <div className="rounded-md bg-black/40 p-3">
              <p className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400">SETUP (official Tiger CLI flow)</p>
              {(mcp.setup || []).map((s: string, i: number) => (
                <p key={i} className="font-mono text-[11px] leading-relaxed text-cyan-100/80">{s}</p>
              ))}
            </div>
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <PanelTitle title="Simulation Controls" sub="Live ingestion profile & clock" />
          <div className="space-y-3 px-4 pb-4">
            <div className="flex flex-wrap items-center gap-2">
              <select value={profile} onChange={(e) => setProfile(e.target.value)}
                className="rounded-md border border-[#26314a] bg-black/40 px-2 py-1.5 text-[12px] text-slate-200">
                {PROFILES.map((p) => <option key={p} value={p}>{p.replaceAll("_", " ")}</option>)}
              </select>
              <button disabled={busy} onClick={() => act(() => apiPost("/api/ingest/tick", { profile }), `Tick with profile ${profile}`)}
                className="inline-flex items-center gap-1.5 rounded-md bg-cyan-500 px-3 py-1.5 text-[12px] font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50">
                <Play size={13} /> Advance 1 hour
              </button>
              <button disabled={busy} onClick={() => act(() => apiPost("/api/demo/crisis", {}), "Crisis launched")}
                className="inline-flex items-center gap-1.5 rounded-md border border-red-700 bg-red-500/15 px-3 py-1.5 text-[12px] font-medium text-red-200 disabled:opacity-50">
                <Siren size={13} /> City Crisis
              </button>
              <button disabled={busy} onClick={() => act(() => apiPost("/api/ingest/reset", {}), "Dataset reset")}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] px-3 py-1.5 text-[12px] text-slate-300 disabled:opacity-50">
                <RotateCcw size={13} /> Reset dataset
              </button>
              <button disabled={busy} onClick={() => status.reload()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] px-3 py-1.5 text-[12px] text-slate-300 disabled:opacity-50">
                <RefreshCw size={13} /> Refresh status
              </button>
            </div>
            <p className="text-[12px] text-slate-500">
              Current profile: <span className="text-slate-200">{st?.profile}</span> · live ingestion: <span className="text-slate-200">{st?.live_ingestion ? "on (ticks broadcast over WebSocket)" : "off"}</span>
              {st?.crisis_active && <> · <span className="text-red-300">crisis active in {st.crisis_neighborhoods.join(", ")}</span></>}
            </p>
            {msg && <p className="break-words rounded-md bg-black/40 p-2.5 font-mono text-[11px] leading-relaxed text-cyan-100/90">{msg}</p>}
          </div>
        </Card>

        <Card>
          <PanelTitle title="Configuration Reference" sub="Environment variables (backend/.env)" />
          <div className="scroll-thin overflow-x-auto px-3 pb-4">
            <table className="w-full min-w-[420px] text-left text-[12px]">
              <thead><tr className="border-b border-[#1e2638] text-slate-500"><th className="px-2 py-1.5 font-medium">Variable</th><th className="px-2 py-1.5 font-medium">Purpose</th></tr></thead>
              <tbody className="font-mono text-[11px] text-slate-300">
                {[
                  ["DATABASE_URL", "Tiger Cloud connection string (primary data layer)"],
                  ["TIGER_SERVICE_ID", "Enables Tiger MCP db_query/db_schema calls"],
                  ["TIGER_MCP_ENABLED", "Master switch for the MCP client"],
                  ["AI_MODEL_API_KEY", "Optional LLM narrative over fetched evidence"],
                  ["WEATHER_API_KEY", "Optional external weather enrichment"],
                  ["SIM_SEED / SIM_DAYS", "Deterministic dataset regeneration"],
                  ["CORS_ORIGINS", "Allowed browser origins"],
                ].map(([k, v]) => (
                  <tr key={k} className="border-b border-[#111827]"><td className="px-2 py-1.5 text-cyan-200">{k}</td><td className="px-2 py-1.5 text-slate-400">{v}</td></tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[11px] text-slate-500">Credentials are read server-side only and never sent to the browser. See <span className="font-mono text-slate-300">.env.example</span> and <span className="font-mono text-slate-300">docs/tiger-mcp-setup.md</span>.</p>
          </div>
        </Card>
      </div>
    </div>
  );
}
