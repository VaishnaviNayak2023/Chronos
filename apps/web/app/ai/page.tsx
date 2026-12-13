"use client";
import { useEffect, useState } from "react";
import { BrainCircuit, Database, FileSearch, History } from "lucide-react";
import { AiChat } from "@/components/AiPanel";
import { Card, PanelTitle, Badge } from "@/components/ui";
import { useApi } from "@/hooks/useApi";
import { apiGet, fmtTime } from "@/lib/api";
import { AiMessage } from "@/components/AiPanel";

export default function AiPage() {
  const status = useApi<any>(`/api/status`, [], 15000);
  const [history, setHistory] = useState<any[] | null>(null);
  useEffect(() => { apiGet("/api/ai/investigations").then((d) => setHistory(d)).catch(() => setHistory([])); }, []);
  const mcp = status.data?.mcp || {};

  return (
    <div className="space-y-4">
      <div>
        <h2 className="flex items-center gap-2 text-lg font-bold text-slate-50"><BrainCircuit size={20} className="text-cyan-300" /> AI Intelligence</h2>
        <p className="text-[12px] text-slate-500">
          Schema-aware investigations: the agent plans read-only SQL, executes it {mcp.connected ? "through Tiger MCP (`db_query`)" : "through the backend data layer (Tiger MCP offline — see status)"}, and answers only from returned evidence.
        </p>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1fr_360px]">
        <Card className="flex h-[620px] flex-col overflow-hidden">
          <AiChat />
        </Card>

        <div className="space-y-4">
          <Card>
            <PanelTitle title="Agent Execution Path" sub="How every answer is produced" />
            <ol className="list-decimal space-y-1 px-5 pb-4 text-[12px] leading-relaxed text-slate-300">
              <li>Parse intent against the documented city schema.</li>
              <li>Generate a SELECT-only analytical query (allowlisted tables, LIMIT, timeout).</li>
              <li>Execute via Tiger MCP <span className="font-mono text-slate-100">db_query</span> when connected; otherwise backend read-only/fallback (labelled in each answer).</li>
              <li>Validate results; never invent numbers on failure.</li>
              <li>Scenario requests call the deterministic simulation engine.</li>
            </ol>
            <div className="flex flex-wrap gap-1.5 px-4 pb-4">
              <Badge tone={mcp.connected ? "green" : "amber"}>{mcp.connected ? "Tiger MCP connected" : "Tiger MCP offline"}</Badge>
              <Badge tone="cyan">tools: {(mcp.tools || []).slice(0, 4).join(", ") || "—"}</Badge>
            </div>
          </Card>

          <Card>
            <PanelTitle title="Queryable Sources" sub="Schema the agent may read" right={<Database size={15} className="text-slate-500" />} />
            <div className="flex flex-wrap gap-1.5 px-4 pb-4">
              {["traffic_metrics", "air_quality_metrics", "weather_metrics", "energy_metrics", "transit_metrics", "water_level_metrics", "city_sensors", "city_roads", "neighborhoods", "traffic_hourly", "air_hourly", "energy_hourly", "anomaly_events"].map((t) => (
                <Badge key={t} tone="slate">{t}</Badge>
              ))}
            </div>
            <p className="px-4 pb-4 text-[11px] leading-relaxed text-slate-500">
              <FileSearch size={12} className="mr-1 inline" />
              Destructive SQL is blocked by the guard (SELECT-only, allowlist, row cap). Open any answer&apos;s SQL Inspector to audit the exact query and its execution source.
            </p>
          </Card>

          <Card>
            <PanelTitle title="Session Investigations" sub="This backend session" right={<History size={15} className="text-slate-500" />} />
            <div className="scroll-thin max-h-[220px] space-y-1.5 overflow-y-auto px-3 pb-3">
              {(history || []).slice(0, 8).map((h: any) => (
                <div key={h.id} className="rounded-md border border-[#141c2e] bg-black/20 px-2.5 py-2">
                  <p className="text-[12px] text-slate-200">{h.question}</p>
                  <p className="mt-0.5 text-[10px] text-slate-500">{h.intent} · {h.execution_source} · {fmtTime(h.created_at)}</p>
                </div>
              ))}
              {history && history.length === 0 && <p className="px-1 py-2 text-[12px] text-slate-500">No investigations yet — ask something on the left.</p>}
              {!history && <p className="px-1 py-2 text-[12px] text-slate-500">Loading…</p>}
            </div>
          </Card>
        </div>
      </div>

      <p className="hidden"><AiMessage msg={{ role: "user", q: "" }} /></p>
    </div>
  );
}
