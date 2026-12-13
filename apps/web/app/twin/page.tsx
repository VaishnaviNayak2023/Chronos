"use client";
import { useMemo, useState } from "react";
import { Search, Layers, MapPin } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { fmt, fmtInt, fmtTime, congestionColor, aqiColor } from "@/lib/api";
import { Card, PanelTitle, ErrorState, LoadingState, Badge } from "@/components/ui";
import CityMap, { MapLegend, MapMode } from "@/components/CityMap";
import { Sparkline } from "@/components/Charts";

const MODES: { key: MapMode; label: string }[] = [
  { key: "traffic", label: "Traffic" },
  { key: "air", label: "Air Quality" },
  { key: "weather", label: "Weather" },
  { key: "energy", label: "Energy" },
  { key: "transit", label: "Transit" },
  { key: "overview", label: "Overview" },
];
const TYPE_KEYS: Record<string, string> = {
  traffic: "congestion_index", air_quality: "aqi", weather: "rainfall_mm",
  electricity: "consumption_kwh", water_level: "flood_risk", public_transport: "delay_minutes",
};

function readingLine(s: any): string {
  const r = s.last_reading || {};
  switch (s.sensor_type) {
    case "traffic": return `Congestion ${fmt(r.congestion_index, 2)} · ${fmt(r.average_speed, 0)} km/h · ${fmtInt(r.vehicle_count)} veh/h`;
    case "air_quality": return `AQI ${fmtInt(r.aqi)} · PM2.5 ${fmt(r.pm25, 0)} µg/m³ · NO₂ ${fmt(r.no2, 0)}`;
    case "weather": return `${fmt(r.temperature, 1)}°C · rain ${fmt(r.rainfall_mm, 1)} mm/h · humidity ${fmt(r.humidity, 0)}%`;
    case "electricity": return `${fmtInt(r.consumption_kwh)} kWh · grid ${fmt(r.grid_load_percentage, 0)}%`;
    case "water_level": return `Level ${fmt(r.level_m, 2)} m · flood risk ${fmt(r.flood_risk, 2)}`;
    case "public_transport": return `Delay ${fmt(r.delay_minutes, 1)} min · occupancy ${fmt(r.occupancy_percentage, 0)}%`;
    default: return "—";
  }
}

export default function TwinPage() {
  const [mode, setMode] = useState<MapMode>("traffic");
  const [layers, setLayers] = useState({ sensors: true, roads: true, transit: true, neighborhoods: true });
  const [selected, setSelected] = useState<any>(null);
  const [query, setQuery] = useState("");
  const geo = useApi<any>(`/api/city/geography`);
  const map = useApi<any>(`/api/map-state?mode=${mode}`, [mode], 9000);
  const hist = useApi<any>(selected ? `/api/sensors/${selected.id}/history?hours=24` : null, [selected?.id]);

  const filteredSensors = useMemo(() => {
    const all = map.data?.sensors || [];
    if (!query) return all;
    const q = query.toLowerCase();
    return all.filter((s: any) => s.sensor_name.toLowerCase().includes(q) || s.sensor_type.includes(q));
  }, [map.data, query]);

  if (map.error) return <ErrorState message={map.error} onRetry={map.reload} />;

  const metricKey = selected ? TYPE_KEYS[selected.sensor_type] : null;
  const sparkColor = selected?.sensor_type === "traffic" ? congestionColor(selected.last_reading?.congestion_index)
    : selected?.sensor_type === "air_quality" ? aqiColor(selected.last_reading?.aqi) : "#22d3ee";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-50">Digital Twin</h2>
          <p className="text-[12px] text-slate-500">Interactive MapLibre twin of NOVA CITY · {map.data ? fmtTime(map.data.time) : "…"}</p>
        </div>
        <div className="ml-auto inline-flex flex-wrap rounded-md border border-[#1e2638] bg-[#0b0f1a] p-0.5">
          {MODES.map((m) => (
            <button key={m.key} onClick={() => setMode(m.key)}
              className={`rounded px-2.5 py-1 text-[11px] font-medium ${mode === m.key ? "bg-cyan-500/20 text-cyan-300" : "text-slate-400 hover:text-slate-200"}`}>
              {m.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[300px_1fr_320px]">
        {/* controls */}
        <Card className="h-fit">
          <PanelTitle title="Layers & Sensors" sub="Filter the twin" right={<Layers size={15} className="text-slate-500" />} />
          <div className="space-y-2 px-4 pb-3">
            {([
              ["neighborhoods", "Neighborhoods"], ["roads", "Roads (congestion)"],
              ["sensors", "Sensors"], ["transit", "Transit vehicles"],
            ] as const).map(([k, label]) => (
              <label key={k} className="flex cursor-pointer items-center gap-2 text-[13px] text-slate-300">
                <input type="checkbox" checked={(layers as any)[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} className="h-3.5 w-3.5 accent-cyan-400" />
                {label}
              </label>
            ))}
            <div className="relative pt-1">
              <Search size={14} className="absolute left-2.5 top-[18px] text-slate-500" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search sensors…"
                className="w-full rounded-md border border-[#26314a] bg-black/40 py-2 pl-8 pr-2 text-[12px] text-slate-100 placeholder:text-slate-600 focus:border-cyan-600 focus:outline-none" />
            </div>
            <div className="scroll-thin max-h-[340px] space-y-1 overflow-y-auto pt-1">
              {filteredSensors.map((s: any) => (
                <button key={s.id} onClick={() => setSelected(s)}
                  className={`block w-full rounded-md border px-2.5 py-1.5 text-left ${selected?.id === s.id ? "border-cyan-700 bg-cyan-500/10" : "border-[#141c2e] bg-black/20 hover:border-[#26314a]"}`}>
                  <span className="block truncate text-[12px] text-slate-200">{s.sensor_name}</span>
                  <span className="block truncate text-[11px] text-slate-500">{readingLine(s)}</span>
                </button>
              ))}
              {map.data && filteredSensors.length === 0 && <p className="px-1 py-2 text-[12px] text-slate-500">No sensors match.</p>}
            </div>
          </div>
        </Card>

        {/* map */}
        <Card className="overflow-hidden">
          {!map.data ? <div className="p-4"><LoadingState label="Loading twin state…" /></div> : (
            <>
              <CityMap neighborhoods={map.data.neighborhoods} roads={map.data.roads} sensors={map.data.sensors}
                transit={map.data.transit} geography={geo.data} mode={mode} height={520}
                showSensors={layers.sensors} showRoads={layers.roads} showTransit={layers.transit}
                showNeighborhoods={layers.neighborhoods} onSensorClick={(s: any) => setSelected(s)} />
              <div className="flex flex-wrap items-center gap-2 px-3 py-2.5">
                <MapLegend mode={mode} />
                <span className="ml-auto text-[11px] text-slate-500">Click a sensor marker for details · {filteredSensors.length} sensors shown</span>
              </div>
            </>
          )}
        </Card>

        {/* detail */}
        <Card className="h-fit">
          <PanelTitle title="Sensor Detail" sub={selected ? selected.sensor_type.replace("_", " ") : "Select a sensor on the map"} />
          {selected ? (
            <div className="space-y-3 px-4 pb-4">
              <div>
                <p className="flex items-center gap-1.5 text-[14px] font-semibold text-slate-100"><MapPin size={14} className="text-cyan-300" />{selected.sensor_name}</p>
                <p className="mt-0.5 font-mono text-[11px] text-slate-500">{selected.latitude.toFixed(4)}, {selected.longitude.toFixed(4)} · updated {fmtTime(selected.last_updated)}</p>
                <div className="mt-1.5 flex gap-1.5">
                  <Badge tone={selected.status === "active" ? "green" : "red"}>{selected.status}</Badge>
                  <Badge tone="cyan">{selected.sensor_type}</Badge>
                </div>
              </div>
              <div className="rounded-md bg-black/30 p-2.5 text-[12px] leading-relaxed text-slate-200">{readingLine(selected)}</div>
              {metricKey && (
                <div>
                  <p className="mb-1 text-[11px] font-medium tracking-wide text-slate-500 uppercase">Last 24h · {metricKey}</p>
                  <Sparkline data={hist.data?.points || []} dataKey={metricKey} color={sparkColor} height={110} />
                </div>
              )}
              <div className="text-[11px] text-slate-500">
                Neighborhood: <span className="text-slate-300">{selected.neighborhood_id || "—"}</span>
                {selected.road_id && <> · Road: <span className="text-slate-300">{selected.road_id}</span></>}
              </div>
            </div>
          ) : (
            <p className="px-4 pb-4 text-[12px] leading-relaxed text-slate-500">
              Click any sensor marker — or pick one from the list — to inspect its live reading, status, and 24-hour history from the database.
            </p>
          )}
        </Card>
      </div>
    </div>
  );
}
