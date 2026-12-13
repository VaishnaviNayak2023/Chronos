"use client";
import { useMemo, useState } from "react";
import { Zap, Sun, Gauge } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { fmt, fmtInt, fmtTime } from "@/lib/api";
import { Card, PanelTitle, Badge, ErrorState } from "@/components/ui";
import CityMap, { MapLegend } from "@/components/CityMap";
import { TrendChart, RankBars, Sparkline } from "@/components/Charts";

export default function EnergyPage() {
  const [range, setRange] = useState("24h");
  const map = useApi<any>(`/api/map-state?mode=energy`, [], 12000);
  const geo = useApi<any>(`/api/city/geography`);
  const en = useApi<any>(`/api/series/energy?range=${range}`, [range], 15000);
  const ren = useApi<any>(`/api/series/renewable?range=${range}`, [range], 15000);
  const grid = useApi<any>(`/api/series/grid_load?range=${range}`, [range], 15000);
  const temp = useApi<any>(`/api/series/temperature?range=${range}`, [range], 15000);

  const nbrs = useMemo(() => [...(map.data?.neighborhoods || [])].sort((a: any, b: any) => (b.energy_kwh || 0) - (a.energy_kwh || 0)), [map.data]);
  const merged = useMemo(() => {
    const m = new Map<string, any>();
    (en.data?.points || []).forEach((p: any) => m.set(p.time, { time: p.time, energy: p.value }));
    (ren.data?.points || []).forEach((p: any) => { const r = m.get(p.time) || { time: p.time }; r.renewable = p.value; m.set(p.time, r); });
    return [...m.values()].sort((a, b) => a.time.localeCompare(b.time));
  }, [en.data, ren.data]);

  if (map.error) return <ErrorState message={map.error} onRetry={map.reload} />;
  const top = nbrs[0];
  const renewableShare = nbrs.length ? Math.round(100 * (nbrs.reduce((s: number, n: any) => s + (n.energy_kwh || 0), 0) ? 0 : 0)) : 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-50">Energy Monitor</h2>
          <p className="text-[12px] text-slate-500">Neighborhood demand, renewable generation and grid load · {map.data ? fmtTime(map.data.time) : ""}</p>
        </div>
        <div className="ml-auto inline-flex rounded-md border border-[#1e2638] bg-[#0b0f1a] p-0.5">
          {["24h", "7d", "30d"].map((r) => (
            <button key={r} onClick={() => setRange(r)} className={`rounded px-2.5 py-1 text-[11px] font-medium ${range === r ? "bg-cyan-500/20 text-cyan-300" : "text-slate-400"}`}>{r}</button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card className="p-3.5"><p className="flex justify-between text-[11px] uppercase tracking-wide text-slate-500">Peak demand district<Zap size={14} className="text-violet-400" /></p>
          <p className="mt-1 truncate text-[17px] font-bold text-slate-50">{top?.name || "…"}</p><p className="text-[11px] text-slate-500">{top ? `${fmtInt(top.energy_kwh)} kWh · grid ${fmt(top.grid_load, 0)}%` : ""}</p></Card>
        <Card className="p-3.5"><p className="flex justify-between text-[11px] uppercase tracking-wide text-slate-500">City demand (mean)<Zap size={14} className="text-violet-400" /></p>
          <p className="mt-1 text-[20px] font-bold text-violet-300">{en.data?.points?.length ? fmtInt(en.data.points[en.data.points.length - 1].value) : "…"}</p><p className="text-[11px] text-slate-500">kWh per neighborhood-hour, latest</p></Card>
        <Card className="p-3.5"><p className="flex justify-between text-[11px] uppercase tracking-wide text-slate-500">Renewable output<Sun size={14} className="text-amber-400" /></p>
          <p className="mt-1 text-[20px] font-bold text-amber-300">{ren.data?.points?.length ? fmtInt(ren.data.points[ren.data.points.length - 1].value) : "…"}</p><p className="text-[11px] text-slate-500">kWh per neighborhood-hour (solar curve)</p></Card>
        <Card className="p-3.5"><p className="flex justify-between text-[11px] uppercase tracking-wide text-slate-500">Max grid load<Gauge size={14} className="text-red-400" /></p>
          <p className="mt-1 text-[20px] font-bold text-red-300">{top ? `${fmt(top.grid_load, 0)}%` : "…"}</p><p className="text-[11px] text-slate-500">{top?.name || ""}</p></Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <PanelTitle title="Energy Demand Map" sub="Neighborhoods coloured by grid load" />
          <div className="px-3 pb-3">
            {map.data && <CityMap neighborhoods={map.data.neighborhoods} roads={[]} sensors={map.data.sensors.filter((s: any) => s.sensor_type === "electricity")} transit={[]} geography={geo.data} mode="energy" height={400} showRoads={false} showTransit={false} />}
            <div className="mt-2"><MapLegend mode="energy" /></div>
          </div>
        </Card>
        <Card>
          <PanelTitle title="Demand by Neighborhood" sub="kWh at latest hour" />
          <div className="px-2 pb-2"><RankBars rows={nbrs.map((n: any) => ({ name: n.name, kwh: Math.round(n.energy_kwh || 0) }))} labelKey="name" valueKey="kwh" color="#8b5cf6" height={280} /></div>
        </Card>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Card><PanelTitle title="Demand vs Renewable" sub={`Last ${range} · per neighborhood-hour`} />
          <div className="px-2 pb-2"><TrendChart data={merged} series={[{ key: "energy", label: "Demand kWh", color: "#8b5cf6" }, { key: "renewable", label: "Renewable kWh", color: "#f59e0b" }]} height={190} /></div></Card>
        <Card><PanelTitle title="Grid Load %" sub={`Last ${range}`} />
          <div className="px-2 pb-2"><Sparkline data={grid.data?.points || []} dataKey="value" color="#ef4444" height={190} /></div></Card>
        <Card><PanelTitle title="Temperature Driver" sub="Heat raises cooling demand in the simulation assumptions" />
          <div className="px-2 pb-2"><Sparkline data={temp.data?.points || []} dataKey="value" color="#f59e0b" height={190} /></div></Card>
      </div>

      <Card>
        <PanelTitle title="District Detail" />
        <div className="grid gap-2 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-4">
          {nbrs.map((n: any) => (
            <div key={n.id} className="rounded-md border border-[#141c2e] bg-black/25 p-3">
              <p className="text-[13px] font-medium text-slate-100">{n.name}</p>
              <p className="mt-1 text-[12px] text-slate-400">{fmtInt(n.energy_kwh)} kWh · grid {fmt(n.grid_load, 0)}%</p>
              <div className="mt-2 h-1.5 overflow-hidden rounded bg-slate-800">
                <div className="h-full" style={{ width: `${Math.min(100, n.grid_load || 0)}%`, background: (n.grid_load || 0) >= 85 ? "#ef4444" : (n.grid_load || 0) >= 70 ? "#f97316" : "#8b5cf6" }} />
              </div>
              <p className="mt-1 text-[10px] text-slate-500">pop {fmtInt(n.population)} · {(n.grid_load || 0) >= 85 ? <span className="text-red-300">near capacity</span> : "within reserve"}</p>
            </div>
          ))}
        </div>
        <p className="px-4 pb-4 text-[12px] text-slate-500">Ask CHRONOS Intelligence: <span className="text-slate-300">“Explain why electricity demand increased this afternoon.”</span></p>
      </Card>
    </div>
  );
}
