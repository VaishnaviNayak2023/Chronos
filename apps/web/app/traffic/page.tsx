"use client";
import { useMemo } from "react";
import { CarFront, Gauge, TrendingUp } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { fmt, fmtInt, fmtTime, congestionColor } from "@/lib/api";
import { Card, PanelTitle, Badge, ErrorState, SeverityBadge } from "@/components/ui";
import CityMap, { MapLegend } from "@/components/CityMap";
import { TrendChart, RankBars, Sparkline } from "@/components/Charts";

export default function TrafficPage() {
  const map = useApi<any>(`/api/map-state?mode=traffic`, [], 10000);
  const geo = useApi<any>(`/api/city/geography`);
  const cong24 = useApi<any>(`/api/series/congestion?range=24h`, [], 15000);
  const speed24 = useApi<any>(`/api/series/speed?range=24h`, [], 15000);
  const veh24 = useApi<any>(`/api/series/vehicles?range=24h`, [], 15000);
  const anomalies = useApi<any>(`/api/anomalies`, [], 20000);

  const roads = useMemo(() => [...(map.data?.roads || [])].sort((a: any, b: any) => (b.congestion_index || 0) - (a.congestion_index || 0)), [map.data]);
  const nbrs = useMemo(() => [...(map.data?.neighborhoods || [])].sort((a: any, b: any) => (b.congestion || 0) - (a.congestion || 0)), [map.data]);
  const trafficAnom = (anomalies.data || []).filter((a: any) => a.metric_type.includes("congestion") || a.metric_type.includes("delay"));

  if (map.error) return <ErrorState message={map.error} onRetry={map.reload} />;
  const k = map.data?.kpis;

  const rushRows = (cong24.data?.points || []).map((p: any) => ({ ...p, _h: new Date(p.time).getHours() })).reduce((acc: any, p: any) => {
    const slot = p._h < 6 ? "00–06" : p._h < 10 ? "07–10 rush" : p._h < 16 ? "10–16" : p._h < 20 ? "17–20 rush" : "20–24";
    const cur = acc.find((x: any) => x.slot === slot);
    if (cur) { cur.sum += p.value; cur.n += 1; } else acc.push({ slot, sum: p.value, n: 1 });
    return acc;
  }, [] as any[]).map((x: any) => ({ slot: x.slot, congestion: Number((x.sum / x.n).toFixed(3)) }));

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-bold text-slate-50">Traffic Intelligence</h2>
        <p className="text-[12px] text-slate-500">Road-level congestion, speed and peak identification from persisted traffic observations · {map.data ? fmtTime(map.data.time) : ""}</p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: "Avg congestion", value: k ? fmt(k.avg_congestion, 2) : "…", color: congestionColor(k?.avg_congestion), icon: CarFront },
          { label: "Avg speed", value: k ? `${fmt(k.avg_speed_kmh, 0)} km/h` : "…", color: "#22d3ee", icon: Gauge },
          { label: "Worst road", value: roads[0]?.road_name || "…", small: true, color: "#ef4444", icon: TrendingUp },
          { label: "Traffic anomalies (72h)", value: String(trafficAnom.length), color: trafficAnom.length ? "#f59e0b" : "#22c55e", icon: CarFront },
        ].map((c: any) => (
          <Card key={c.label} className="p-3.5">
            <p className="flex items-center justify-between text-[11px] uppercase tracking-wide text-slate-500">{c.label}<c.icon size={14} style={{ color: c.color }} /></p>
            <p className={`${c.small ? "truncate text-[16px]" : "text-[20px]"} mt-1 font-bold`} style={{ color: c.color }}>{c.value}</p>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <PanelTitle title="Congestion Heatmap" sub="Roads coloured by live congestion index" />
          <div className="px-3 pb-3">
            {map.data && <CityMap neighborhoods={map.data.neighborhoods} roads={map.data.roads} sensors={map.data.sensors} transit={[]} geography={geo.data} mode="traffic" height={400} showTransit={false} />}
            <div className="mt-2"><MapLegend mode="traffic" /></div>
          </div>
        </Card>
        <Card>
          <PanelTitle title="Neighborhood Congestion" sub="Mean road index per district" />
          <div className="px-2 pb-2"><RankBars rows={nbrs.map((n: any) => ({ name: n.name, congestion: Number((n.congestion || 0).toFixed(2)) }))} labelKey="name" valueKey="congestion" height={264} /></div>
          <div className="px-3 pb-3">
            <p className="mb-1 text-[11px] text-slate-500">PEAK WINDOWS (24H)</p>
            <RankBars rows={rushRows} labelKey="slot" valueKey="congestion" color="#eab308" height={120} />
          </div>
        </Card>
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <Card><PanelTitle title="Congestion (24h)" /><div className="px-2 pb-2"><Sparkline data={cong24.data?.points || []} dataKey="value" color="#22d3ee" height={140} /></div></Card>
        <Card><PanelTitle title="Average Speed (24h)" /><div className="px-2 pb-2"><Sparkline data={speed24.data?.points || []} dataKey="value" color="#22c55e" height={140} /></div></Card>
        <Card><PanelTitle title="Vehicle Volume (24h)" sub="Mean vehicles/hour per road" /><div className="px-2 pb-2"><Sparkline data={veh24.data?.points || []} dataKey="value" color="#8b5cf6" height={140} /></div></Card>
      </div>

      <Card>
        <PanelTitle title="Road-Level Analytics" sub="Priority score = congestion × speed deficit × capacity — assumptions stated, weights inspectable"
          right={<span className="text-[11px] text-slate-500">Ask AI: “Which roads should be prioritized for congestion reduction?”</span>} />
        <div className="scroll-thin overflow-x-auto px-3 pb-3">
          <table className="w-full min-w-[760px] text-left text-[12px]">
            <thead><tr className="border-b border-[#1e2638] text-slate-500">
              <th className="px-2 py-1.5 font-medium">Road</th><th className="px-2 py-1.5 font-medium">Type</th>
              <th className="px-2 py-1.5 font-medium">Congestion</th><th className="px-2 py-1.5 font-medium">Avg speed</th>
              <th className="px-2 py-1.5 font-medium">Limit</th><th className="px-2 py-1.5 font-medium">Capacity</th>
              <th className="px-2 py-1.5 font-medium">Vehicles/h</th><th className="px-2 py-1.5 font-medium">Utilisation</th>
            </tr></thead>
            <tbody>
              {roads.map((r: any) => (
                <tr key={r.id} className="border-b border-[#111827] text-slate-300">
                  <td className="px-2 py-1.5 font-medium text-slate-100">{r.road_name}</td>
                  <td className="px-2 py-1.5"><Badge tone="slate">{r.road_type}</Badge></td>
                  <td className="px-2 py-1.5">
                    <span className="mr-2 inline-block h-2 w-8 rounded-sm align-middle" style={{ background: congestionColor(r.congestion_index) }} />
                    <span className="font-mono">{fmt(r.congestion_index, 2)}</span>
                  </td>
                  <td className="px-2 py-1.5">{fmt(r.average_speed, 0)} km/h</td>
                  <td className="px-2 py-1.5 text-slate-500">{r.speed_limit} km/h</td>
                  <td className="px-2 py-1.5 text-slate-500">{fmtInt(r.capacity)} vph</td>
                  <td className="px-2 py-1.5">{fmtInt(r.vehicle_count)}</td>
                  <td className="px-2 py-1.5 font-mono">{r.capacity ? fmt((r.vehicle_count || 0) / r.capacity * 100, 0) + "%" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {trafficAnom.length > 0 && (
        <Card>
          <PanelTitle title="Traffic Anomaly Alerts" sub="z-score vs same-hour baseline" />
          <div className="space-y-1 px-3 pb-3">
            {trafficAnom.slice(0, 6).map((a: any) => (
              <div key={a.id} className="flex flex-wrap items-center gap-2 rounded-md border border-[#141c2e] bg-black/20 px-2.5 py-2 text-[12px] text-slate-300">
                <SeverityBadge severity={a.severity} />
                <span className="font-mono text-[11px]">{a.sensor_id}</span>
                <span>{a.explanation}</span>
                <span className="ml-auto text-slate-500">{fmtTime(a.detected_at)}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
