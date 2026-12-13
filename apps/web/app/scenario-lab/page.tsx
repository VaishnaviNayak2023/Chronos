"use client";
import { useEffect, useMemo, useState } from "react";
import { FlaskConical, Play, Siren, Ambulance, Save, GitCompareArrows } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { apiPost, fmt, fmtInt, fmtTime } from "@/lib/api";
import { Card, PanelTitle, Badge, ErrorState } from "@/components/ui";
import { CompareChart } from "@/components/Charts";
import CityMap from "@/components/CityMap";

const TEMPLATES: { key: string; name: string; desc: string }[] = [
  { key: "road_closure", name: "Road Closure", desc: "Remove road capacity; displaced demand redistributes" },
  { key: "traffic_surge", name: "Traffic Surge", desc: "Demand shock in selected neighborhoods" },
  { key: "heavy_rainfall", name: "Heavy Rainfall", desc: "Slow speeds, flood-risk indicators rise" },
  { key: "transit_expansion", name: "Transit Expansion", desc: "More frequency shifts trips off roads" },
  { key: "energy_surge", name: "Energy Demand Surge", desc: "Grid load stress test" },
  { key: "combined_crisis", name: "Combined Crisis", desc: "Closure + rain + surge + energy, compounding" },
];

export default function ScenarioLabPage() {
  const geo = useApi<any>(`/api/city/geography`);
  const [type, setType] = useState("road_closure");
  const [roadId, setRoadId] = useState("central_ave");
  const [nbrs, setNbrs] = useState<string[]>(["downtown", "riverbend"]);
  const [duration, setDuration] = useState(6);
  const [pct, setPct] = useState(80);
  const [rain, setRain] = useState(14);
  const [result, setResult] = useState<any>(null);
  const [compareWith, setCompareWith] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [crisisMsg, setCrisisMsg] = useState<any>(null);
  const saved = useApi<any>(`/api/scenarios`, [result?.id]);

  const neighborhoodsList = geo.data?.neighborhoods || [];
  const roadsList = geo.data?.roads || [];

  async function run() {
    setBusy(true); setError(null);
    const body: any = { scenario_type: type, duration_hours: duration, neighborhood_ids: nbrs };
    if (type === "road_closure" || type === "combined_crisis") { body.road_id = roadId; body.capacity_reduction_pct = pct; }
    if (type === "traffic_surge" || type === "combined_crisis") body.traffic_increase_pct = type === "combined_crisis" ? Math.max(pct, 35) : pct;
    if (type === "heavy_rainfall" || type === "combined_crisis") body.rainfall_mm_h = rain;
    if (type === "transit_expansion") body.frequency_increase_pct = pct;
    if (type === "energy_surge" || type === "combined_crisis") body.demand_increase_pct = type === "combined_crisis" ? 20 : pct;
    body.scenario_name = `${TEMPLATES.find((t) => t.key === type)?.name} — ${new Date().toLocaleTimeString("en-GB")}`;
    try {
      const r = await apiPost("/api/scenarios/run", body);
      setResult(r); setCompareWith(null);
    } catch (e: any) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  }

  async function crisis() {
    setBusy(true); setError(null);
    try {
      const r = await apiPost("/api/demo/crisis", {});
      setCrisisMsg({ kind: "crisis", data: r });
    } catch (e: any) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  }
  async function intervention(kind: string) {
    setBusy(true); setError(null);
    try {
      const r = await apiPost("/api/demo/intervention", { intervention: kind });
      setResult(r.scenario);
      setCrisisMsg({ kind: "intervention", data: r });
    } catch (e: any) { setError(String(e.message || e)); }
    finally { setBusy(false); }
  }

  const mapNbrData = useMemo(() => {
    if (!result) return geo.data?.neighborhoods || [];
    const byNbr: any = {};
    for (const row of result.results || []) {
      if (row.neighborhood_id && row.predicted_aqi !== undefined) byNbr[row.neighborhood_id] = row;
    }
    return (geo.data?.neighborhoods || []).map((n: any) => {
      const r = byNbr[n.id];
      return r ? { ...n, aqi: r.predicted_aqi, flood_risk: r.predicted_flood_risk, congestion: undefined, polygon: n.polygon } : n;
    }).map((n: any) => ({ ...n, polygon: n.polygon || [[n.lat - 0.02, n.lng - 0.024], [n.lat - 0.02, n.lng + 0.024], [n.lat + 0.02, n.lng + 0.024], [n.lat + 0.02, n.lng - 0.024], [n.lat - 0.02, n.lng - 0.024]] }));
  }, [result, geo.data]);

  const mergedSeries = useMemo(() => {
    if (!result?.series) return [];
    if (!compareWith?.series) return result.series;
    const maxLen = Math.max(result.series.length, compareWith.series.length);
    return Array.from({ length: maxLen }, (_, i) => ({
      time: result.series[i]?.time || compareWith.series[i]?.time,
      baseline_congestion: compareWith.series[i]?.baseline_congestion ?? 0,
      scenario_congestion: result.series[i]?.scenario_congestion ?? 0,
      baseline_aqi: compareWith.series[i]?.baseline_aqi ?? 0,
      scenario_aqi: result.series[i]?.scenario_aqi ?? 0,
    }));
  }, [result, compareWith]);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-bold text-slate-50">Scenario Lab</h2>
        <p className="text-[12px] text-slate-500">Deterministic future simulation (chronos-sim-v1) over persisted baselines — illustrative estimates with explicit assumptions, never LLM-invented forecasts.</p>
      </div>

      <div className="grid gap-4 xl:grid-cols-[340px_1fr]">
        <div className="space-y-4">
          <Card>
            <PanelTitle title="Scenario Templates" sub="Pick a stress test" />
            <div className="space-y-1.5 px-3 pb-3">
              {TEMPLATES.map((t) => (
                <button key={t.key} onClick={() => setType(t.key)}
                  className={`w-full rounded-md border px-3 py-2 text-left ${type === t.key ? "border-cyan-700 bg-cyan-500/10" : "border-[#141c2e] bg-black/20 hover:border-[#26314a]"}`}>
                  <span className="block text-[13px] font-medium text-slate-100">{t.name}</span>
                  <span className="block text-[11px] text-slate-500">{t.desc}</span>
                </button>
              ))}
            </div>
          </Card>

          <Card>
            <PanelTitle title="Parameters" />
            <div className="space-y-3 px-4 pb-4 text-[12px] text-slate-300">
              {(type === "road_closure" || type === "combined_crisis") && (
                <label className="block">Closed road
                  <select value={roadId} onChange={(e) => setRoadId(e.target.value)} className="mt-1 w-full rounded-md border border-[#26314a] bg-black/40 px-2 py-1.5 text-slate-100">
                    {roadsList.map((r: any) => <option key={r.id} value={r.id}>{r.road_name}</option>)}
                  </select>
                </label>
              )}
              <div>
                <p className="mb-1 text-slate-400">Affected neighborhoods</p>
                <div className="flex flex-wrap gap-1.5">
                  {neighborhoodsList.map((n: any) => {
                    const on = nbrs.includes(n.id);
                    return (
                      <button key={n.id} onClick={() => setNbrs(on ? nbrs.filter((x) => x !== n.id) : [...nbrs, n.id])}
                        className={`rounded-full border px-2.5 py-1 text-[11px] ${on ? "border-cyan-600 bg-cyan-500/15 text-cyan-200" : "border-[#26314a] text-slate-400"}`}>
                        {n.name}
                      </button>
                    );
                  })}
                </div>
              </div>
              <label className="block">Duration (hours): <span className="text-cyan-300">{duration}</span>
                <input type="range" min={1} max={48} value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="mt-1 w-full" />
              </label>
              {(type === "road_closure" || type === "combined_crisis") && (
                <label className="block">Capacity removed (%): <span className="text-cyan-300">{pct}%</span>
                  <input type="range" min={10} max={100} value={pct} onChange={(e) => setPct(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              {type === "traffic_surge" && (
                <label className="block">Traffic increase (%): <span className="text-cyan-300">{pct}%</span>
                  <input type="range" min={-30} max={150} value={pct} onChange={(e) => setPct(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              {type === "transit_expansion" && (
                <label className="block">Frequency increase (%): <span className="text-cyan-300">{pct}%</span>
                  <input type="range" min={5} max={60} value={pct} onChange={(e) => setPct(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              {type === "energy_surge" && (
                <label className="block">Demand increase (%): <span className="text-cyan-300">{pct}%</span>
                  <input type="range" min={5} max={80} value={pct} onChange={(e) => setPct(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              {(type === "heavy_rainfall" || type === "combined_crisis") && (
                <label className="block">Rainfall intensity (mm/h): <span className="text-cyan-300">{rain}</span>
                  <input type="range" min={2} max={30} value={rain} onChange={(e) => setRain(Number(e.target.value))} className="mt-1 w-full" />
                </label>
              )}
              <button onClick={run} disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-md bg-cyan-500 px-3 py-2 text-[13px] font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50">
                <Play size={15} /> {busy ? "Simulating…" : "Run Simulation"}
              </button>
              {error && <p className="rounded-md border border-red-800 bg-red-950/40 px-2.5 py-2 text-[12px] text-red-200">{error}</p>}
            </div>
          </Card>

          <Card className="border-red-900/60">
            <PanelTitle title="Demonstration Mode" sub="Hackathon crisis walkthrough" right={<Siren size={15} className="text-red-400" />} />
            <div className="space-y-2 px-4 pb-4">
              <button onClick={crisis} disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-md border border-red-700 bg-red-500/15 px-3 py-2 text-[12px] font-semibold text-red-200 hover:bg-red-500/25 disabled:opacity-50">
                <Siren size={14} /> Launch City Crisis Simulation
              </button>
              <p className="text-[11px] text-slate-500">Combined crisis profile (traffic surge + heavy rain + energy stress) is injected into live ingestion; anomalies fire and the map highlights Riverbend, Downtown Core and Lakeview.</p>
              <button onClick={() => intervention("transit_boost")} disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-md border border-emerald-700 bg-emerald-500/15 px-3 py-2 text-[12px] font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50">
                <Ambulance size={14} /> Simulate Intervention: +30% Transit
              </button>
              <div className="grid grid-cols-2 gap-2">
                <button onClick={() => intervention("signal_priority")} disabled={busy} className="rounded-md border border-[#26314a] px-2 py-1.5 text-[11px] text-slate-300 disabled:opacity-50">Signal priority</button>
                <button onClick={() => intervention("road_metering")} disabled={busy} className="rounded-md border border-[#26314a] px-2 py-1.5 text-[11px] text-slate-300 disabled:opacity-50">Meter River Road</button>
              </div>
              {crisisMsg?.kind === "crisis" && (
                <div className="rounded-md border border-red-900 bg-red-950/30 p-2.5 text-[12px] text-red-100">
                  Crisis active · {crisisMsg.data.affected_neighborhoods?.join(", ")} · {crisisMsg.data.anomalies?.length} anomalies flagged · {crisisMsg.data.events?.length} events.
                  Ask CHRONOS Intelligence: “Which roads are most vulnerable during heavy rainfall?”
                </div>
              )}
            </div>
          </Card>
        </div>

        <div className="space-y-4">
          {!result ? (
            <Card className="p-8 text-center">
              <FlaskConical size={28} className="mx-auto text-cyan-400" />
              <p className="mt-3 text-[15px] font-semibold text-slate-100">No scenario run yet</p>
              <p className="mx-auto mt-1 max-w-md text-[12px] leading-relaxed text-slate-500">
                Configure a template on the left and run it. Baselines come from the previous 14 days of persisted observations;
                results are stored with model version <span className="font-mono text-slate-300">chronos-sim-v1</span> and an uncertainty band that widens with horizon.
              </p>
            </Card>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
                {[
                  ["Peak congestion Δ", fmt(result.summary.peak_congestion_delta, 3), "#22d3ee"],
                  ["Avg congestion Δ", fmt(result.summary.avg_congestion_delta, 3), "#22d3ee"],
                  ["Avg speed Δ", `${fmt(result.summary.avg_speed_delta, 1)} km/h`, "#eab308"],
                  ["Avg AQI Δ", fmt(result.summary.avg_aqi_delta, 1), "#c026d3"],
                  ["Max flood risk", fmt(result.summary.max_flood_risk, 2), "#38bdf8"],
                  ["Horizon", `${result.series?.length || 0}h`, "#8b5cf6"],
                ].map(([l, v, c]: any) => (
                  <Card key={l} className="p-3">
                    <p className="text-[10px] uppercase tracking-wide text-slate-500">{l}</p>
                    <p className="mt-1 text-[17px] font-bold" style={{ color: c }}>{v}</p>
                  </Card>
                ))}
              </div>

              <Card>
                <PanelTitle title={`${result.scenario_name}`} sub={`${fmtTime(result.simulation_start)} → ${fmtTime(result.simulation_end)} · baseline ${fmtTime(result.baseline_start)} → ${fmtTime(result.baseline_end)}`}
                  right={<Badge tone="violet">{result.model_version}</Badge>} />
                <div className="px-3 pb-2">
                  <CompareChart data={mergedSeries} height={260} />
                  {compareWith && <p className="pb-1 text-[11px] text-slate-500">Dashed = selected comparison scenario baseline; solid cyan/magenta = current run. Pick another saved run below to re-baseline.</p>}
                </div>
                <div className="flex flex-wrap gap-1.5 px-4 pb-3">
                  {(result.summary.affected_neighborhoods || []).map((n: string) => <Badge key={n} tone="amber">{n}</Badge>)}
                  <span className="ml-auto text-[11px] text-slate-500">{result.label}</span>
                </div>
              </Card>

              <div className="grid gap-4 lg:grid-cols-2">
                <Card className="overflow-hidden">
                  <PanelTitle title="Geographic Impact (predicted AQI)" sub="Neighborhood polygons coloured by scenario AQI" />
                  <div className="px-3 pb-3">
                    <CityMap neighborhoods={mapNbrData} roads={result.results?.filter((r: any) => r.road_id).map((r: any) => ({ ...r, id: r.road_id, road_name: r.road_id, congestion_index: r.predicted_congestion, geometry: (geo.data?.roads || []).find((x: any) => x.id === r.road_id)?.geometry || [] })) || []}
                      sensors={[]} transit={[]} geography={geo.data} mode="air" height={300} showSensors={false} showTransit={false} />
                  </div>
                </Card>
                <Card>
                  <PanelTitle title="Model Assumptions" sub="Transparent, deterministic — inspect before you quote" />
                  <div className="space-y-2 px-4 pb-4 text-[12px] leading-relaxed text-slate-300">
                    <p>{result.assumptions}</p>
                    <p className="text-slate-500">Congestion responds to demand/capacity with exponent 1.5; speed with −0.45. AQI uses a traffic-emission proxy (not dispersion modelling). Flood risk is a rain × low-lying indicator (not hydraulics). Confidence band ≈ ±(8% + 1.2%/h).</p>
                    <p className="font-mono text-[11px] text-slate-500">scenario_id: {result.id} · persisted in simulation_scenarios / simulation_results</p>
                  </div>
                </Card>
              </div>
            </>
          )}

          <Card>
            <PanelTitle title="Saved Scenarios" sub="Persisted runs — load to inspect or compare" right={<Save size={15} className="text-slate-500" />} />
            <div className="scroll-thin max-h-[300px] space-y-1.5 overflow-y-auto px-3 pb-3">
              {(saved.data || []).map((s: any) => (
                <div key={s.id} className="flex flex-wrap items-center gap-2 rounded-md border border-[#141c2e] bg-black/20 px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12px] font-medium text-slate-100">{s.scenario_name}</p>
                    <p className="text-[11px] text-slate-500">{s.scenario_type} · Δcong {fmt(s.summary?.peak_congestion_delta, 3)} · {fmtTime(s.created_at)}</p>
                  </div>
                  <button onClick={async () => { try { const r = await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/api/scenarios/${s.id}`).then((x) => x.json()); setCompareWith(result || r); if (!result) setResult(r); } catch {} }}
                    className="inline-flex items-center gap-1 rounded-md border border-[#26314a] px-2 py-1 text-[11px] text-slate-300 hover:border-cyan-600">
                    <GitCompareArrows size={12} /> Compare
                  </button>
                  <button onClick={async () => { try { const r = await fetch(`${process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000"}/api/scenarios/${s.id}`).then((x) => x.json()); setResult(r); setCompareWith(null); } catch {} }}
                    className="rounded-md border border-cyan-800 bg-cyan-500/10 px-2 py-1 text-[11px] text-cyan-200">Load</button>
                </div>
              ))}
              {saved.data && saved.data.length === 0 && <p className="px-1 py-2 text-[12px] text-slate-500">No saved scenarios yet this session.</p>}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
