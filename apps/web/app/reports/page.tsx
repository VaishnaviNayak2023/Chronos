"use client";
import { useState } from "react";
import { FileText, Download, Eye, Loader2 } from "lucide-react";
import { apiGet, API_BASE, fmt, fmtInt, fmtTime } from "@/lib/api";
import { Card, PanelTitle, Badge, ErrorState } from "@/components/ui";

const REPORTS = [
  { kind: "daily", name: "Daily City Health Report", desc: "24h executive summary across all systems" },
  { kind: "weekly_traffic", name: "Weekly Traffic Report", desc: "7-day congestion, speed & road rankings" },
  { kind: "environmental", name: "Environmental Quality Report", desc: "AQI, pollutants, weather & flood-risk signals" },
  { kind: "energy", name: "Energy Consumption Report", desc: "Demand, renewable share & grid stress" },
  { kind: "anomaly", name: "Anomaly Report", desc: "z-score deviations with observed vs expected ranges" },
  { kind: "scenario", name: "Scenario Impact Report", desc: "Latest simulation runs + current city state" },
];

export default function ReportsPage() {
  const [view, setView] = useState<any>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [kind, setKind] = useState("daily");
  const [err, setErr] = useState<string | null>(null);

  async function load(k: string) {
    setBusy(k); setErr(null); setKind(k);
    try { setView(await apiGet(`/api/reports/${k}`)); }
    catch (e: any) { setErr(String(e.message || e)); }
    finally { setBusy(null); }
  }

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-bold text-slate-50">Reports &amp; Insights</h2>
        <p className="text-[12px] text-slate-500">Evidence-backed reports generated from persisted data — view inline or download as PDF.</p>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {REPORTS.map((r) => (
          <Card key={r.kind} className="p-4">
            <p className="flex items-center gap-2 text-[14px] font-semibold text-slate-100"><FileText size={16} className="text-cyan-300" />{r.name}</p>
            <p className="mt-1 text-[12px] text-slate-500">{r.desc}</p>
            <div className="mt-3 flex gap-2">
              <button onClick={() => load(r.kind)} disabled={busy === r.kind}
                className="inline-flex items-center gap-1.5 rounded-md border border-cyan-800 bg-cyan-500/10 px-3 py-1.5 text-[12px] font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50">
                {busy === r.kind ? <Loader2 size={13} className="animate-spin" /> : <Eye size={13} />} View
              </button>
              <a href={`${API_BASE}/api/reports/${r.kind}/pdf`} target="_blank" rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] px-3 py-1.5 text-[12px] font-medium text-slate-300 hover:border-cyan-700">
                <Download size={13} /> PDF
              </a>
            </div>
          </Card>
        ))}
      </div>

      {err && <ErrorState message={err} onRetry={() => load(kind)} />}

      {view && (
        <Card>
          <PanelTitle title={view.title} sub={`Generated ${fmtTime(view.generated_at)} · data mode ${view.mode}`}
            right={<a href={`${API_BASE}/api/reports/${view.kind}/pdf`} className="inline-flex items-center gap-1 rounded-md border border-cyan-800 bg-cyan-500/10 px-2.5 py-1 text-[11px] text-cyan-200"><Download size={12} /> Download PDF</a>} />
          <div className="space-y-4 px-4 pb-5">
            <p className="text-[13px] leading-relaxed text-slate-200">{view.summary}</p>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {[
                ["Sensors active", `${view.kpis.sensors_active}/${view.kpis.sensors_total}`],
                ["Avg congestion", fmt(view.kpis.avg_congestion, 2)],
                ["Citywide AQI", fmtInt(view.kpis.citywide_aqi)],
                ["Temperature", `${fmt(view.kpis.avg_temperature, 1)}°C`],
                ["Electricity demand", `${fmtInt(view.kpis.electricity_demand_kwh)} kWh`],
                ["Transit delay", `${fmt(view.kpis.avg_delay_min, 1)} min`],
                ["Open anomalies", fmtInt(view.kpis.anomalies_open)],
                ["Rainfall (mean)", `${fmt(view.kpis.rainfall_mm, 2)} mm/h`],
              ].map(([l, v]) => (
                <div key={l as string} className="rounded-md border border-[#141c2e] bg-black/25 px-3 py-2">
                  <p className="text-[10px] uppercase tracking-wide text-slate-500">{l}</p>
                  <p className="mt-0.5 text-[15px] font-semibold text-slate-100">{v}</p>
                </div>
              ))}
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <p className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400">TOP CONGESTED ROADS</p>
                {(view.top_congested_roads || []).slice(0, 5).map((r: any) => (
                  <p key={r.id} className="flex justify-between border-b border-[#111827] py-1 text-[12px] text-slate-300"><span>{r.road_name}</span><span className="font-mono">{fmt(r.congestion_index, 2)} · {fmt(r.average_speed, 0)} km/h</span></p>
                ))}
              </div>
              <div>
                <p className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400">WORST AIR NEIGHBORHOODS</p>
                {[...(view.neighborhoods || [])].sort((a: any, b: any) => (b.aqi || 0) - (a.aqi || 0)).slice(0, 5).map((n: any) => (
                  <p key={n.id} className="flex justify-between border-b border-[#111827] py-1 text-[12px] text-slate-300"><span>{n.name}</span><span className="font-mono">AQI {fmtInt(n.aqi)} · PM2.5 {fmt(n.pm25, 0)}</span></p>
                ))}
              </div>
            </div>
            {(view.anomalies || []).length > 0 && (
              <div>
                <p className="mb-1.5 text-[11px] font-semibold tracking-wider text-slate-400">SIGNIFICANT ANOMALIES</p>
                {view.anomalies.slice(0, 5).map((a: any) => (
                  <p key={a.id} className="py-0.5 text-[12px] text-slate-300"><Badge tone={a.severity === "critical" || a.severity === "high" ? "red" : "amber"}>{a.severity}</Badge>{" "}
                    <span className="font-mono text-[11px]">{a.metric_type}</span> observed {fmt(a.observed_value, 2)} (expected {fmt(a.expected_low, 1)}–{fmt(a.expected_high, 1)}) · {fmtTime(a.detected_at)}</p>
                ))}
              </div>
            )}
            <div>
              <p className="mb-1 text-[11px] font-semibold tracking-wider text-slate-400">RECOMMENDATIONS</p>
              <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-slate-300">{(view.recommendations || []).map((r: string, i: number) => <li key={i}>{r}</li>)}</ul>
            </div>
            <p className="rounded-md bg-black/30 p-2.5 text-[11px] leading-relaxed text-slate-500">{view.assumptions}</p>
          </div>
        </Card>
      )}
    </div>
  );
}
