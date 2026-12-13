"use client";
import { useMemo, useState } from "react";
import { Wind, Thermometer, Droplets, CloudRain } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { fmt, fmtInt, fmtTime, aqiColor, aqiLabel } from "@/lib/api";
import { Card, PanelTitle, Badge, LoadingState, ErrorState } from "@/components/ui";
import CityMap, { MapLegend } from "@/components/CityMap";
import { TrendChart, RankBars, Sparkline } from "@/components/Charts";

export default function EnvironmentPage() {
  const [range, setRange] = useState("7d");
  const map = useApi<any>(`/api/map-state?mode=air`, [], 12000);
  const geo = useApi<any>(`/api/city/geography`);
  const kpis = useApi<any>(`/api/kpis?range=${range}`, [range], 15000);
  const aqiS = useApi<any>(`/api/series/aqi?range=${range}`, [range], 15000);
  const pm25S = useApi<any>(`/api/series/pm25?range=${range}`, [range], 15000);
  const no2S = useApi<any>(`/api/series/no2?range=${range}`, [range], 15000);
  const tempS = useApi<any>(`/api/series/temperature?range=${range}`, [range], 15000);
  const rainS = useApi<any>(`/api/series/rainfall?range=${range}`, [range], 15000);
  const floodS = useApi<any>(`/api/series/flood_risk?range=${range}`, [range], 15000);
  const cong24 = useApi<any>(`/api/series/congestion?range=24h`, [], 15000);

  const nbrs = useMemo(() => [...(map.data?.neighborhoods || [])].sort((a: any, b: any) => (b.aqi || 0) - (a.aqi || 0)), [map.data]);
  const merged = useMemo(() => {
    const a = aqiS.data?.points || [], p = pm25S.data?.points || [], n = no2S.data?.points || [];
    const m = new Map<string, any>();
    a.forEach((x: any) => m.set(x.time, { time: x.time, aqi: x.value }));
    p.forEach((x: any) => { const r = m.get(x.time) || { time: x.time }; r.pm25 = x.value; m.set(x.time, r); });
    n.forEach((x: any) => { const r = m.get(x.time) || { time: x.time }; r.no2 = x.value; m.set(x.time, r); });
    return [...m.values()].sort((x, y) => x.time.localeCompare(y.time));
  }, [aqiS.data, pm25S.data, no2S.data]);

  if (map.error) return <ErrorState message={map.error} onRetry={map.reload} />;
  const k = kpis.data;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-50">Environmental Monitor</h2>
          <p className="text-[12px] text-slate-500">Citywide air, weather and flood-risk intelligence · AQI standard: <span className="text-slate-300">US EPA PM2.5 breakpoints</span></p>
        </div>
        <div className="ml-auto inline-flex rounded-md border border-[#1e2638] bg-[#0b0f1a] p-0.5">
          {["24h", "7d", "30d"].map((r) => (
            <button key={r} onClick={() => setRange(r)} className={`rounded px-2.5 py-1 text-[11px] font-medium ${range === r ? "bg-cyan-500/20 text-cyan-300" : "text-slate-400"}`}>{r}</button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        {[
          { icon: Wind, label: "Citywide AQI", value: k ? fmtInt(k.citywide_aqi) : "…", sub: k ? aqiLabel(k.citywide_aqi) : "", color: aqiColor(k?.citywide_aqi) },
          { icon: Wind, label: "PM2.5 avg", value: k ? `${fmt(k.avg_pm25, 0)} µg/m³` : "…", sub: `range ${range}`, color: "#c026d3" },
          { icon: Wind, label: "NO₂ avg", value: k ? `${fmt(k.avg_no2, 0)} µg/m³` : "…", sub: "traffic proxy pollutant", color: "#e879f9" },
          { icon: Thermometer, label: "Temperature", value: k ? `${fmt(k.avg_temperature, 1)}°C` : "…", sub: `humidity ${k ? fmt(k.avg_humidity, 0) : "—"}%`, color: "#f59e0b" },
          { icon: CloudRain, label: "Rainfall", value: k ? `${fmt(k.rainfall_mm, 1)} mm/h` : "…", sub: "mean across weather sensors", color: "#38bdf8" },
          { icon: Droplets, label: "Worst flood risk", value: nbrs[0] ? fmt(Math.max(...nbrs.map((n: any) => n.flood_risk || 0)), 2) : "…", sub: nbrs[0]?.name || "", color: "#38bdf8" },
        ].map((c: any) => (
          <Card key={c.label} className="p-3.5">
            <p className="flex items-center justify-between text-[11px] uppercase tracking-wide text-slate-500">{c.label}<c.icon size={14} style={{ color: c.color }} /></p>
            <p className="mt-1 text-[18px] font-bold" style={{ color: c.color }}>{c.value}</p>
            <p className="text-[11px] text-slate-500">{c.sub}</p>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <PanelTitle title="Pollution Heatmap" sub="Neighborhood AQI at latest persisted hour" right={<Badge tone="cyan">US EPA</Badge>} />
          <div className="px-3 pb-3">
            {map.data ? <CityMap neighborhoods={map.data.neighborhoods} roads={[]} sensors={map.data.sensors.filter((s: any) => s.sensor_type === "air_quality")} transit={[]} geography={geo.data} mode="air" height={400} showRoads={false} showTransit={false} />
              : <LoadingState />}
            <div className="mt-2"><MapLegend mode="air" /></div>
          </div>
        </Card>
        <Card>
          <PanelTitle title="Neighborhood Rankings" sub="Worst → best AQI now" />
          <div className="px-2 pb-2">
            <RankBars rows={nbrs.map((n: any) => ({ name: n.name, aqi: Math.round(n.aqi || 0) }))} labelKey="name" valueKey="aqi" color="#c026d3" height={264} />
          </div>
          <div className="scroll-thin max-h-[170px] space-y-1 overflow-y-auto px-3 pb-3">
            {nbrs.map((n: any) => (
              <div key={n.id} className="flex items-center gap-2 rounded-md border border-[#141c2e] bg-black/20 px-2.5 py-1.5 text-[12px]">
                <span className="h-2.5 w-2.5 rounded-sm" style={{ background: aqiColor(n.aqi) }} />
                <span className="text-slate-200">{n.name}</span>
                <span className="ml-auto font-mono text-slate-400">AQI {fmtInt(n.aqi)} · PM2.5 {fmt(n.pm25, 0)} · O₃ {fmt(n.o3, 0)}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Card>
          <PanelTitle title="AQI / PM2.5 / NO₂ Trend" sub={`Last ${range} · citywide hourly means`} />
          <div className="px-2 pb-2"><TrendChart data={merged} series={[
            { key: "aqi", label: "AQI", color: "#c026d3" }, { key: "pm25", label: "PM2.5 µg/m³", color: "#8b5cf6" }, { key: "no2", label: "NO₂ µg/m³", color: "#22d3ee" },
          ]} height={190} /></div>
        </Card>
        <Card>
          <PanelTitle title="Temperature" sub={`Last ${range}`} />
          <div className="px-2 pb-2"><Sparkline data={tempS.data?.points || []} dataKey="value" color="#f59e0b" height={190} /></div>
        </Card>
        <Card>
          <PanelTitle title="Rainfall & Flood-Risk Signal" sub="Rain mm/h (bars via line) and max flood-risk indicator" />
          <div className="px-2 pb-2">
            <TrendChart data={(rainS.data?.points || []).map((p: any, i: number) => ({ ...p, flood: floodS.data?.points?.[i]?.value }))} series={[
              { key: "value", label: "Rainfall mm/h", color: "#38bdf8" }, { key: "flood", label: "Flood-risk (mean)", color: "#0ea5e9" },
            ]} height={190} />
          </div>
        </Card>
      </div>

      <Card>
        <PanelTitle title="Traffic ↔ Pollution Coupling" sub="Persisted hourly means — correlation is descriptive, not causal proof" />
        <div className="grid gap-4 px-4 pb-4 md:grid-cols-2">
          <div>
            <p className="mb-1 text-[11px] text-slate-500">CONGESTION (24h)</p>
            <Sparkline data={cong24.data?.points || []} dataKey="value" color="#22d3ee" height={120} />
          </div>
          <div>
            <p className="mb-1 text-[11px] text-slate-500">AQI (24h)</p>
            <Sparkline data={aqiS.data?.points || []} dataKey="value" color="#c026d3" height={120} />
          </div>
        </div>
        <p className="px-4 pb-4 text-[12px] text-slate-500">
          Ask CHRONOS Intelligence: <span className="text-slate-300">“Which neighborhoods consistently experience poor air quality during rush hour?”</span> or{" "}
          <span className="text-slate-300">“Find neighborhoods where congestion and pollution are increasing together.”</span>
        </p>
      </Card>
    </div>
  );
}
