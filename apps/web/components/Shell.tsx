"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  LayoutDashboard, Globe2, History, FlaskConical, BrainCircuit, Leaf,
  CarFront, Zap, FileText, Settings as SettingsIcon, Bell, Sparkles, X, Database, MapPin,
} from "lucide-react";
import { useStatus } from "@/hooks/useApi";
import { fmtTime, API_BASE } from "@/lib/api";
import { AiChat } from "./AiPanel";

const NAV = [
  { href: "/overview", label: "Overview", icon: LayoutDashboard },
  { href: "/twin", label: "Digital Twin", icon: Globe2 },
  { href: "/time-machine", label: "Time Machine", icon: History },
  { href: "/scenario-lab", label: "Scenario Lab", icon: FlaskConical },
  { href: "/ai", label: "AI Intelligence", icon: BrainCircuit },
  { href: "/environment", label: "Environmental Monitor", icon: Leaf },
  { href: "/real-cities", label: "Real Cities", icon: MapPin },
  { href: "/traffic", label: "Traffic Intelligence", icon: CarFront },
  { href: "/energy", label: "Energy Monitor", icon: Zap },
  { href: "/reports", label: "Reports", icon: FileText },
  { href: "/settings", label: "Settings", icon: SettingsIcon },
];

function Pill({ ok, warn, label, title }: { ok?: boolean; warn?: boolean; label: string; title?: string }) {
  const cls = ok ? "border-emerald-800 bg-emerald-950/60 text-emerald-300"
    : warn ? "border-amber-800 bg-amber-950/60 text-amber-300"
    : "border-red-800 bg-red-950/60 text-red-300";
  const dot = ok ? "bg-emerald-400" : warn ? "bg-amber-400" : "bg-red-400";
  return (
    <span title={title} className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-medium ${cls}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />{label}
    </span>
  );
}

export default function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { data: status } = useStatus(6000);
  const [aiOpen, setAiOpen] = useState(false);
  const [liveDot, setLiveDot] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(API_BASE.replace("http", "ws") + "/ws/live");
      ws.onopen = () => setLiveDot(true);
      ws.onmessage = () => setLiveDot(true);
      ws.onclose = () => setLiveDot(false);
      ws.onerror = () => setLiveDot(false);
    } catch {}
    return () => { try { ws?.close(); } catch {} };
  }, []);

  const tigerOk = !!status?.tiger_connected;
  const mcp = status?.mcp || {};
  const clock = status?.sim_time ? new Date(status.sim_time) : null;

  return (
    <div className="flex min-h-screen bg-[#05070d] text-slate-200">
      {/* sidebar */}
      <aside className="sticky top-0 hidden h-screen w-[212px] shrink-0 flex-col border-r border-[#141c2e] bg-[#070a12] md:flex">
        <div className="flex items-center gap-2.5 px-4 pt-4 pb-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-md bg-gradient-to-br from-cyan-500/30 to-violet-500/30 border border-cyan-800/60">
            <Globe2 size={18} className="text-cyan-300" />
          </div>
          <div>
            <p className="text-[15px] font-bold tracking-[0.18em] text-slate-50">CHRONOS</p>
            <p className="text-[10px] tracking-wide text-slate-500">URBAN INTELLIGENCE</p>
          </div>
        </div>
        <nav className="scroll-thin flex-1 space-y-0.5 overflow-y-auto px-2.5 py-2">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname?.startsWith(href + "/");
            return (
              <Link key={href} href={href}
                className={`flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[13px] transition ${
                  active ? "bg-cyan-500/12 text-cyan-200 border border-cyan-800/50" : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-100 border border-transparent"
                }`}>
                <Icon size={16} className={active ? "text-cyan-300" : "text-slate-500"} />{label}
              </Link>
            );
          })}
        </nav>
        <div className="border-t border-[#141c2e] p-3">
          <button onClick={() => setAiOpen(true)}
            className="flex w-full items-center justify-center gap-2 rounded-md border border-cyan-800/70 bg-cyan-500/15 px-3 py-2 text-[12px] font-medium text-cyan-200 transition hover:bg-cyan-500/25">
            <Sparkles size={14} /> Ask CHRONOS Intelligence
          </button>
          <p className="mt-2 text-center text-[10px] text-slate-600">NOVA CITY DIGITAL TWIN</p>
        </div>
      </aside>

      {/* main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-[#141c2e] bg-[#070a12]/95 backdrop-blur">
          <div className="flex flex-wrap items-center gap-2 px-3 py-2.5 sm:px-5">
            <div className="mr-1 md:hidden">
              <span className="text-sm font-bold tracking-[0.16em]">CHRONOS</span>
            </div>
            <h1 className="text-[13px] font-semibold tracking-wide text-slate-100">NOVA CITY</h1>
            <span className="font-mono text-[12px] text-slate-400">
              {clock ? clock.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—"}
              <span className="ml-1 text-slate-600">SIM</span>
            </span>
            <span title="WebSocket live ingestion" className={`h-2 w-2 rounded-full ${liveDot ? "bg-emerald-400" : "bg-slate-600"}`} />
            <div className="ml-auto flex flex-wrap items-center gap-1.5">
              <Pill ok={tigerOk} warn={!tigerOk && !!status}
                label={status ? (tigerOk ? "Tiger Cloud connected" : "Tiger fallback") : "Tiger: …"}
                title={status?.tiger_error || (tigerOk ? "DATABASE_URL reachable (TimescaleDB hypertables)" : "Set DATABASE_URL to a Tiger Cloud service. See Settings.")} />
              <Pill ok={mcp.connected} warn={!mcp.connected && !!status}
                label={status ? (mcp.connected ? "MCP connected" : "MCP offline") : "MCP: …"}
                title={mcp.error || "Tiger MCP via `tiger mcp start`"} />
              <span className="hidden rounded-md border border-[#1e2638] bg-[#0b0f1a] px-2 py-1 text-[11px] text-slate-400 lg:inline">
                {status ? `${status.sensors_active}/${status.sensors_total} sensors` : "sensors …"}
              </span>
              <Link href="/overview" title="Anomalies & events" className="relative rounded-md border border-[#1e2638] bg-[#0b0f1a] p-1.5 text-slate-300 hover:text-cyan-200">
                <Bell size={15} />
              </Link>
              <div className="flex h-8 w-8 items-center justify-center rounded-full border border-violet-700 bg-violet-500/20 text-[11px] font-bold text-violet-200" title="Operator">OP</div>
              <button onClick={() => setAiOpen(true)} className="rounded-md bg-cyan-500 px-2.5 py-1.5 text-[12px] font-semibold text-slate-950 hover:bg-cyan-400 md:hidden">
                AI
              </button>
            </div>
          </div>
          {/* mobile nav */}
          <nav className="scroll-thin flex gap-1 overflow-x-auto px-3 pb-2 md:hidden">
            {NAV.map(({ href, label }) => {
              const active = pathname === href;
              return (
                <Link key={href} href={href} className={`shrink-0 rounded-md px-2.5 py-1 text-[12px] ${active ? "bg-cyan-500/15 text-cyan-200" : "text-slate-400"}`}>{label}</Link>
              );
            })}
          </nav>
        </header>

        <main className="min-w-0 flex-1 p-3 sm:p-5">{children}</main>
        <footer className="border-t border-[#101624] px-5 py-3 text-[11px] text-slate-600">
          CHRONOS · model chronos-sim-v1 · AQI: US EPA PM2.5 breakpoints · Simulated sensor data — every number is persisted &amp; queryable · Mode:{" "}
          <span className="font-mono text-slate-400">{status?.mode || "…"}</span>
        </footer>
      </div>

      {/* AI drawer */}
      {aiOpen && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div className="absolute inset-0 bg-black/60" onClick={() => setAiOpen(false)} />
          <div className="relative flex w-full max-w-[520px] flex-col border-l border-[#26314a] bg-[#080c15] shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#1e2638] px-4 py-3">
              <div>
                <p className="flex items-center gap-1.5 text-[13px] font-semibold text-slate-100"><Sparkles size={15} className="text-cyan-300" /> CHRONOS INTELLIGENCE</p>
                <p className="text-[11px] text-slate-500">Evidence-based · read-only SQL · {mcp.connected ? "via Tiger MCP" : "via backend data layer"}</p>
              </div>
              <button onClick={() => setAiOpen(false)} className="rounded-md border border-[#26314a] p-1.5 text-slate-400 hover:text-slate-100"><X size={15} /></button>
            </div>
            <div className="min-h-0 flex-1"><AiChat compact /></div>
          </div>
        </div>
      )}
    </div>
  );
}
