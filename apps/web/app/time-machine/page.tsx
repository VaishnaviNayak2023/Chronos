"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { Play, Pause, SkipBack, SkipForward, GitCompareArrows } from "lucide-react";
import { useApi } from "@/hooks/useApi";
import { apiGet } from "@/lib/api";
import { fmt, fmtInt, fmtTime, congestionColor, aqiColor } from "@/lib/api";
import { Card, PanelTitle, ErrorState, LoadingState, Badge } from "@/components/ui";
import CityMap, { MapLegend } from "@/components/CityMap";

function Delta({ label, a, b, unit = "", invert = false }: { label: string; a: number | null; b: number | null; unit?: string; invert?: boolean }) {
  const d = a !== null && a !== undefined && b !== null && b !== undefined ? a - b : null;
  const good = d === null ? null : invert ? d < 0 : d > 0;
  return (
    <div className="rounded-md border border-[#141c2e] bg-black/25 px-3 py-2.5">
      <p className="text-[11px] uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-0.5 text-[15px] font-semibold text-slate-100">
        {d === null ? "—" : <span className={good ? "text-emerald-300" : d === 0 ? "text-slate-300" : "text-red-300"}>{d > 0 ? "+" : ""}{fmt(d, 2)}{unit}</span>}
      </p>
      <p className="text-[11px] text-slate-500">{fmt(a, 2)} vs {fmt(b, 2)}{unit}</p>
    </div>
  );
}

export default function TimeMachinePage() {
  const meta = useApi<any>(`/api/time-machine/meta`);
  const geo = useApi<any>(`/api/city/geography`);
  const [times, setTimes] = useState<string[]>([]);
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [compare, setCompare] = useState(false);
  const [snapshot, setSnapshot] = useState<any>(null);
  const [compareSnap, setCompareSnap] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const timer = useRef<any>(null);

  useEffect(() => {
    if (!meta.data?.start || !meta.data?.end) return;
    const all: string[] = [];
    let t = new Date(meta.data.start).getTime();
    const end = new Date(meta.data.end).getTime();
    while (t <= end) { all.push(new Date(t).toISOString()); t += 3600_000; }
    setTimes(all);
    setIdx(all.length - 1);
  }, [meta.data]);

  const at = times[idx];
  useEffect(() => {
    if (!at) return;
    let alive = true;
    apiGet(`/api/map-state?at=${encodeURIComponent(at)}`).then((d) => { if (alive) { setSnapshot(d); setErr(null); } })
      .catch((e) => alive && setErr(String(e.message || e)));
    return () => { alive = false; };
  }, [at]);

  const compareAt = useMemo(() => {
    if (!at) return null;
    return new Date(new Date(at).getTime() - 7 * 24 * 3600_000).toISOString();
  }, [at]);
  useEffect(() => {
    if (!compare || !compareAt) { setCompareSnap(null); return; }
    let alive = true;
    apiGet(`/api/map-state?at=${encodeURIComponent(compareAt)}`).then((d) => { if (alive) setCompareSnap(d); }).catch(() => {});
    return () => { alive = false; };
  }, [compare, compareAt]);

  useEffect(() => {
    if (!playing) return;
    timer.current = setInterval(() => {
      setIdx((i) => {
        if (i >= times.length - 1) { setPlaying(false); return i; }
        return i + 1;
      });
    }, 900 / speed);
    return () => clearInterval(timer.current);
  }, [playing, speed, times.length]);

  if (meta.error) return <ErrorState message={meta.error} onRetry={meta.reload} />;
  const k = snapshot?.kpis;
  const ck = compareSnap?.kpis;

  const sliderLabel = at ? fmtTime(at) : "…";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-50">CHRONOS Time Machine</h2>
          <p className="text-[12px] text-slate-500">
            Reconstruct the city at any persisted hour · {meta.data ? `${meta.data.total_hours} hours · ${fmtTime(meta.data.start)} → ${fmtTime(meta.data.end)}` : "loading dataset…"}
          </p>
        </div>
        <button onClick={() => setCompare(!compare)}
          className={`ml-auto inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-[12px] font-medium ${compare ? "border-violet-700 bg-violet-500/20 text-violet-200" : "border-[#26314a] text-slate-300 hover:border-violet-700"}`}>
          <GitCompareArrows size={14} /> Past vs Present (7 days)
        </button>
      </div>

      <Card className="p-4">
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => setIdx((i) => Math.max(0, i - 6))} className="rounded-md border border-[#26314a] p-1.5 text-slate-300 hover:border-cyan-700" title="Back 6 hours"><SkipBack size={15} /></button>
          <button onClick={() => { if (idx >= times.length - 1) setIdx(0); setPlaying(!playing); }}
            className="flex h-9 w-9 items-center justify-center rounded-md bg-cyan-500 text-slate-950 hover:bg-cyan-400" title={playing ? "Pause" : "Play"}>
            {playing ? <Pause size={16} /> : <Play size={16} />}
          </button>
          <button onClick={() => setIdx((i) => Math.min(times.length - 1, i + 6))} className="rounded-md border border-[#26314a] p-1.5 text-slate-300 hover:border-cyan-700" title="Forward 6 hours"><SkipForward size={15} /></button>
          <input type="range" min={0} max={Math.max(0, times.length - 1)} value={idx}
            onChange={(e) => { setIdx(Number(e.target.value)); setPlaying(false); }}
            className="min-w-[180px] flex-1" />
          <span className="min-w-[150px] text-right font-mono text-[13px] text-cyan-200">{sliderLabel}</span>
          <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}
            className="rounded-md border border-[#26314a] bg-black/40 px-2 py-1.5 text-[12px] text-slate-200">
            <option value={1}>1×</option><option value={2}>2×</option><option value={4}>4×</option><option value={8}>8×</option>
          </select>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] text-slate-500">
          {["now", "-1h", "-6h", "-24h", "-7d", "-30d"].map((lbl) => {
            const back = lbl === "now" ? 0 : lbl === "-1h" ? 1 : lbl === "-6h" ? 6 : lbl === "-24h" ? 24 : lbl === "-7d" ? 168 : 720;
            return (
              <button key={lbl} onClick={() => setIdx(Math.max(0, times.length - 1 - back))}
                className="rounded border border-[#1e2638] px-2 py-0.5 text-slate-400 hover:border-cyan-700 hover:text-cyan-200">{lbl}</button>
            );
          })}
          <span className="ml-auto">Every slider position re-queries persisted observations — the map, KPIs and overlays are rebuilt for that hour.</span>
        </div>
      </Card>

      {err && <ErrorState message={err} />}
      {!snapshot ? <LoadingState label="Reconstructing historical state…" /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            {[
              ["Congestion", fmt(k.avg_congestion, 2), congestionColor(k.avg_congestion)],
              ["Avg speed", `${fmt(k.avg_speed_kmh, 0)} km/h`, "#22d3ee"],
              ["Citywide AQI", fmtInt(k.citywide_aqi), aqiColor(k.citywide_aqi)],
              ["Temperature", `${fmt(k.avg_temperature, 1)}°C`, "#f59e0b"],
              ["Energy / nbr·h", `${fmtInt(k.electricity_demand_kwh)} kWh`, "#8b5cf6"],
              ["Transit delay", `${fmt(k.avg_delay_min, 1)} min`, "#eab308"],
            ].map(([label, val, color]: any) => (
              <Card key={label} className="p-3.5">
                <p className="text-[11px] uppercase tracking-wide text-slate-500">{label}</p>
                <p className="mt-1 text-[19px] font-bold" style={{ color }}>{val}</p>
                <p className="text-[10px] text-slate-600">at {fmtTime(snapshot.time)}</p>
              </Card>
            ))}
          </div>

          {compare && ck && (
            <Card>
              <PanelTitle title="Past vs Present" sub={`${fmtTime(compareAt!)} (baseline) → ${fmtTime(snapshot.time)} (selected)`} right={<Badge tone="violet">Δ selected − baseline</Badge>} />
              <div className="grid grid-cols-2 gap-2 px-4 pb-4 md:grid-cols-4">
                <Delta label="Congestion Δ" a={k.avg_congestion} b={ck.avg_congestion} invert />
                <Delta label="AQI Δ" a={k.citywide_aqi} b={ck.citywide_aqi} invert />
                <Delta label="Energy Δ (kWh)" a={k.electricity_demand_kwh} b={ck.electricity_demand_kwh} invert />
                <Delta label="Transit delay Δ (min)" a={k.avg_delay_min} b={ck.avg_delay_min} unit="" invert />
              </div>
            </Card>
          )}

          <Card className="overflow-hidden">
            <PanelTitle title={`Historical Reconstruction — ${fmtTime(snapshot.time)}`} sub="Traffic, air, weather, energy and transit overlays at the selected hour"
              right={<Badge tone="cyan">{snapshot.mode || "historical"}</Badge>} />
            <div className="px-3 pb-3">
              <CityMap neighborhoods={snapshot.neighborhoods} roads={snapshot.roads} sensors={snapshot.sensors}
                transit={snapshot.transit} geography={geo.data} mode="traffic" height={440} />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <MapLegend mode="traffic" />
                <span className="ml-auto text-[11px] text-slate-500">{snapshot.roads?.length} roads · {snapshot.sensors?.length} sensors reconstructed</span>
              </div>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
