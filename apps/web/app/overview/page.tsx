"use client";
import { useState } from "react";
import { CarFront, Wind, Thermometer, Zap, Activity, Radio, AlertTriangle, Siren } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { fmt, fmtInt, fmtTime, congestionColor, aqiColor, aqiLabel } from "@/lib/api";
import { Card, PanelTitle, RangeSelector, ErrorState, LoadingState, Badge, SeverityBadge } from "@/components/ui";
import CityMap, { MapLegend } from "@/components/CityMap";
import { TrendChart } from "@/components/Charts";

function Kpi({ icon: Icon, label, value, unit, sub, color }: any) {
  return (
    <Card className="p-3.5">
      <div className="flex items-center justify-between">
        <p className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</p>
        <Icon size={15} style={{ color }} />
      </div>
      <p className="mt-1.5 text-[22px] font-bold leading-none text-slate-50">
        {value}<span className="ml-1 text-[12px] font-normal text-slate-500">{unit}</span>
      </p>
      {sub && <p className="mt-1.5 text-[11px] text-slate-500">{sub}</p>}
    </Card>
  );
}

export default function OverviewPage() {
  const [range, setRange] = useState("24h");
  const kpis = useApi<any>(`/api/kpis?range=${range}`, [range], 9000);
  const map = useApi<any>(`/api/map-state?mode=traffic`, [], 9000);
  const geo = useApi<any>(`/api/city/geography`);
  const cong = useApi<any>(`/api/series/congestion?range=${range}`, [range], 15000);
  const aqi = useApi<any>(`/api/series/aqi?range=${range}`, [range], 15000);
  const energy = useApi<any>(`/api/series/energy?range=${range}`, [range], 15000);
  const delay = useApi<any>(`/api/series/delay?range=${range}`, [range], 15000);
  const events = useApi<any>(`/api/events?range=${range === "15m" || range === "1h" ? "24h" : range}`, [range], 15000);
  const anomalies = useApi<any>(`/api/anomalies`, [], 20000);

  const k = kpis.data;
  if (kpis.error) return <ErrorState message={kpis.error} onRetry={kpis.reload} />;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-50">City Overview</h2>
          <p className="text-[12px] text-slate-500">
            Live digital twin of NOVA CITY · {k ? `${fmtTime(k.time)} · ${k.mode}` : "connecting…"}
          </p>
        </div>
        <div className="ml-auto"><RangeSelector value={range} onChange={setRange} /></div>
      </div>

      {!k ? <LoadingState /> : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
          <Kpi icon={Radio} label="Monitored sensors" value={`${k.sensors_active}`} unit={`/ ${k.sensors_total} active`} color="#22d3ee" />
          <Kpi icon={CarFront} label="Avg congestion" value={fmt(k.avg_congestion, 2)} unit="index" sub={`Avg speed ${fmt(k.avg_speed_kmh, 0)} km/h`} color={congestionColor(k.avg_congestion)} />
          <Kpi icon={Wind} label="Citywide AQI" value={fmtInt(k.citywide_aqi)} unit={aqiLabel(k.citywide_aqi)} sub={`PM2.5 ${fmt(k.avg_pm25, 0)} µg/m³ · NO₂ ${fmt(k.avg_no2, 0)}`} color={aqiColor(k.citywide_aqi)} />
          <Kpi icon={Thermometer} label="Temperature" value={fmt(k.avg_temperature, 1)} unit="°C" sub={`Humidity ${fmt(k.avg_humidity, 0)}% · rain ${fmt(k.rainfall_mm, 1)} mm`} color="#f59e0b" />
          <Kpi icon={Zap} label="Electricity demand" value={fmtInt(k.electricity_demand_kwh)} unit="kWh / nbr·h" sub={`Transit delay ${fmt(k.avg_delay_min, 1)} min`} color="#8b5cf6" />
          <Kpi icon={Activity} label="Active anomalies" value={fmtInt(k.anomalies_open)} unit="open" sub={<span className="text-amber-400">z-score &gt; 2.5 vs same-hour baseline</span>} color={k.anomalies_open ? "#f59e0b" : "#22c55e"} />
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <PanelTitle title="Live City Map — Traffic Mode" sub="Neighborhood congestion · road sensors · transit vehicles"
            right={<Badge tone="cyan"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-cyan-300" /> LIVE</Badge>} />
          <div className="px-3 pb-3">
            {map.data ? (
              <CityMap neighborhoods={map.data.neighborhoods} roads={map.data.roads} sensors={map.data.sensors}
                transit={map.data.transit} geography={geo.data} mode="traffic" height={380} />
            ) : <LoadingState label="Loading map state…" />}
            <div className="mt-2"><MapLegend mode="traffic" /></div>
          </div>
        </Card>

        <Card>
          <PanelTitle title="Recent Events" sub="Threshold-triggered from persisted observations" />
          <div className="scroll-thin max-h-[400px] space-y-1 overflow-y-auto px-3 pb-3">
            {(events.data || []).slice(-14).reverse().map((e: any, i: number) => (
              <div key={i} className="flex gap-2 rounded-md border border-[#141c2e] bg-black/20 px-2.5 py-2">
                <AlertTriangle size={13} className={e.severity === "high" ? "mt-0.5 shrink-0 text-red-400" : "mt-0.5 shrink-0 text-amber-400"} />
                <div className="min-w-0">
                  <p className="text-[12px] leading-snug text-slate-200">{e.message}</p>
                  <p className="mt-0.5 font-mono text-[10px] text-slate-500">{fmtTime(e.time)} · {e.source}</p>
                </div>
              </div>
            ))}
            {events.data && events.data.length === 0 && <p className="px-1 py-3 text-[12px] text-slate-500">No threshold events in this window.</p>}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {[
          { title: "Traffic congestion", data: cong.data?.points, series: [{ key: "value", label: "Congestion index", color: "#22d3ee" }] },
          { title: "Air quality (AQI)", data: aqi.data?.points, series: [{ key: "value", label: "AQI", color: "#c026d3" }] },
          { title: "Electricity demand", data: energy.data?.points, series: [{ key: "value", label: "kWh / neighborhood-hour", color: "#8b5cf6" }] },
          { title: "Transit delays", data: delay.data?.points, series: [{ key: "value", label: "Delay (min)", color: "#eab308" }] },
        ].map((c) => (
          <Card key={c.title}>
            <PanelTitle title={c.title} sub={`Range: ${range}`} />
            <div className="px-2 pb-2">
              <TrendChart data={c.data || []} series={c.series} height={150} />
            </div>
          </Card>
        ))}
      </div>

      <Card>
        <PanelTitle title="Anomaly Detection" sub="Rolling same-hour baselines · z-scores · severity is graded, not binary"
          right={<Badge tone={anomalies.data?.length ? "amber" : "green"}>{anomalies.data ? `${anomalies.data.length} in last 72h` : "…"}</Badge>} />
        <div className="scroll-thin overflow-x-auto px-3 pb-3">
          <table className="w-full min-w-[720px] text-left text-[12px]">
            <thead><tr className="border-b border-[#1e2638] text-slate-500">
              <th className="px-2 py-1.5 font-medium">Severity</th><th className="px-2 py-1.5 font-medium">Metric</th>
              <th className="px-2 py-1.5 font-medium">Observed</th><th className="px-2 py-1.5 font-medium">Expected range</th>
              <th className="px-2 py-1.5 font-medium">z-score</th><th className="px-2 py-1.5 font-medium">Detected</th>
            </tr></thead>
            <tbody>
              {(anomalies.data || []).slice(0, 10).map((a: any) => (
                <tr key={a.id} className="border-b border-[#111827] text-slate-300">
                  <td className="px-2 py-1.5"><SeverityBadge severity={a.severity} /></td>
                  <td className="px-2 py-1.5 font-mono text-[11px]">{a.metric_type}</td>
                  <td className="px-2 py-1.5">{fmt(a.observed_value, 2)}{a.unit}</td>
                  <td className="px-2 py-1.5 text-slate-500">{fmt(a.expected_low, 1)} – {fmt(a.expected_high, 1)}</td>
                  <td className="px-2 py-1.5 font-mono">{fmt(a.z_score, 2)}</td>
                  <td className="px-2 py-1.5 text-slate-500">{fmtTime(a.detected_at)}</td>
                </tr>
              ))}
              {anomalies.data && anomalies.data.length === 0 && (
                <tr><td colSpan={6} className="px-2 py-3 text-slate-500"><Siren size={13} className="mr-1 inline" />No anomalies above threshold in the last 72 hours.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
