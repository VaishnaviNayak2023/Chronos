"use client";
import { useEffect, useRef, useState } from "react";
import { Search, RefreshCw, Database, MapPin, Wind, Droplets, Thermometer, Gauge, Navigation, Bus } from "lucide-react";
import { apiGet, apiPost, fmt, fmtInt, fmtTime, aqiColor, aqiLabel } from "@/lib/api";
import { Card, PanelTitle, Badge } from "@/components/ui";

type CityEntry = {
  id: string; name: string; country?: string; state?: string | null;
  population?: number | null; source: string; has_neighborhoods?: boolean;
  tier?: string; lat?: number; lng?: number; neighborhood_count?: number;
};

function AqiBadge({ aqi }: { aqi: number | null | undefined }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-semibold text-slate-950"
      style={{ background: aqiColor(aqi) }}>
      AQI {aqi === null || aqi === undefined ? "—" : fmt(aqi, 0)} · {aqiLabel(aqi)}
    </span>
  );
}

export default function RealCitiesPage() {
  const [curated, setCurated] = useState<CityEntry[]>([]);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<CityEntry[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [searching, setSearching] = useState(false);
  const [selected, setSelected] = useState<CityEntry | null>(null);
  const [snapshot, setSnapshot] = useState<any>(null);
  const [snapLoading, setSnapLoading] = useState(false);
  const [snapError, setSnapError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const debounce = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    apiGet<any[]>("/api/cities")
      .then((d) => setCurated(d.map((c: any) => ({ ...c, source: "curated", has_neighborhoods: true }))))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (debounce.current) clearTimeout(debounce.current);
    const q = query.trim();
    if (q.length < 2) { setResults([]); setTotal(null); return; }
    debounce.current = setTimeout(async () => {
      setSearching(true);
      try {
        const r = await apiGet<any>(`/api/cities?q=${encodeURIComponent(q)}&limit=15`);
        setResults(r.results || []);
        setTotal(typeof r.total === "number" ? r.total : null);
      } catch (e: any) {
        setResults([]); setTotal(null); setMsg(`Search failed: ${String(e.message || e)}`);
      } finally { setSearching(false); }
    }, 350);
    return () => { if (debounce.current) clearTimeout(debounce.current); };
  }, [query]);

  async function loadSnapshot(entry: CityEntry) {
    setSelected(entry);
    setSnapshot(null); setSnapError(null); setMsg(null);
    setSnapLoading(true);
    try {
      const s = await apiGet<any>(`/api/real/snapshot?city=${encodeURIComponent(entry.id)}`);
      setSnapshot(s);
    } catch (e: any) {
      setSnapError(String(e.message || e));
    } finally { setSnapLoading(false); }
  }

  function fmtResult(kind: string, r: any): string {
    if (kind === "ingest") return `Ingested into Tiger Cloud: +${r.inserted_weather} weather, +${r.inserted_air} air rows · source ${r.source} · ${fmtTime(r.ingested_at)}`;
    if (kind === "roads") return `OpenStreetMap roads within ${fmtInt(r.radius_m)} m: ${fmtInt(r.count)} ways. Top: ${((r.roads || []).slice(0, 8).map((x: any) => x.name || x.highway_type).join(", ") || "—")}`;
    if (kind === "gtfs") return `BMTC GTFS scheduled transit ingested: +${fmtInt(r.inserted)} rows for ${r.service_date} (source gtfs-scheduled${r.counts?.truncated_at_max_rows ? `; capped at ${fmtInt(r.attempted)} of ${fmtInt(r.counts.stop_times_active_seen)} scheduled stop-times that day` : ""}; schedules, not live positions)`;
    if (kind === "stations") {
      if (!r.available) return `Ground stations unavailable: ${r.reason}`;
      return `OpenAQ ground stations (${r.count}): ${(r.stations || []).slice(0, 5).map((s: any) => {
        const parts = [`PM2.5 ${s.latest?.pm25?.value ?? "—"} (AQI ${s.aqi ?? "—"})`];
        if (s.latest?.pm10?.value != null) parts.push(`PM10 ${s.latest.pm10.value}`);
        if (s.latest?.no2?.value != null) parts.push(`NO₂ ${s.latest.no2.value}`);
        if (s.latest?.o3?.value != null) parts.push(`O₃ ${s.latest.o3.value}`);
        return `${s.name} — ${parts.join(" · ")}`;
      }).join(" · ")}`;
    }
    return JSON.stringify(r).slice(0, 300);
  }

  async function act(kind: string, fn: () => Promise<any>) {
    setBusy(kind); setMsg(null);
    try { const r = await fn(); setMsg(fmtResult(kind, r)); }
    catch (e: any) { setMsg(`Failed: ${String(e.message || e)}`); }
    finally { setBusy(null); }
  }

  const points: any[] = snapshot?.neighborhoods || [];

  return (
    <div className="space-y-4">
      <div>
        <h2 className="flex items-center gap-2 text-lg font-bold text-slate-50">
          <MapPin size={18} className="text-cyan-300" /> Real Cities — Live Snapshots
        </h2>
        <p className="text-[12px] text-slate-500">
          Real weather &amp; air quality (Open-Meteo, live, no key) for curated cities and 5,000+ Indian towns plus ~540k villages/small places (GeoNames registry).
          Snapshot points are neighbourhoods for curated cities, town centre for registry places — labelled, never disguised as simulation.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <Badge tone="green">LIVE · open-meteo</Badge>
        <Badge tone="cyan">India registry · GeoNames</Badge>
        {snapshot?.sources?.traffic?.startsWith("tomtom-traffic")
          ? <Badge tone="green">traffic: TomTom live</Badge>
          : snapshot
            ? <Badge tone="amber">traffic: needs TOMTOM_API_KEY</Badge>
            : <Badge tone="slate">traffic: TomTom when configured</Badge>}
        <Badge tone="slate">transit: GTFS per city · bundled BMTC Bengaluru</Badge>
      </div>

      <Card>
        <PanelTitle title="Find a city" sub="Curated cities sample real neighbourhoods; registry towns sample the town centre point."
          right={searching ? <RefreshCw size={15} className="animate-spin text-cyan-300" /> : <Search size={15} className="text-slate-500" />} />
        <div className="px-4 pb-4">
          <div className="flex flex-wrap gap-1.5 pb-3">
            {curated.map((c) => (
              <button key={c.id} onClick={() => loadSnapshot(c)}
                className={`rounded-md border px-2.5 py-1.5 text-[12px] font-medium transition ${selected?.id === c.id ? "border-cyan-600 bg-cyan-500/20 text-cyan-200" : "border-[#26314a] bg-[#0b0f1a] text-slate-300 hover:border-cyan-800"}`}>
                {c.name}
              </button>
            ))}
          </div>
          <input value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Search Indian towns — e.g. indore, rampur, kochi…"
            className="w-full rounded-md border border-[#26314a] bg-[#05070d] px-3 py-2 text-[13px] text-slate-100 outline-none placeholder:text-slate-600 focus:border-cyan-700" />
          {total !== null && (
            <p className="pt-2 text-[11px] text-slate-500">{total} match{total === 1 ? "" : "es"} · showing {results.length}</p>
          )}
          <div className="mt-2 divide-y divide-[#141c2e]">
            {results.map((r) => (
              <button key={r.id} onClick={() => loadSnapshot(r)}
                className={`flex w-full items-center justify-between gap-3 px-2 py-2 text-left transition hover:bg-white/[0.03] ${selected?.id === r.id ? "bg-cyan-500/10" : ""}`}>
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium text-slate-100">
                    {r.name} <span className="text-slate-500">· {r.state || r.country || ""}</span>
                  </span>
                  <span className="block text-[11px] text-slate-500">
                    {r.population ? `pop ${fmtInt(r.population)}` : r.tier === "place" ? "village · pop n/a in GeoNames" : "pop n/a"} · {fmt(r.lat, 4)}, {fmt(r.lng, 4)} · id {r.id}
                  </span>
                </span>
                <Badge tone={r.source === "curated" ? "cyan" : "slate"}>{r.source === "curated" ? "curated" : r.tier === "place" ? "village" : "GeoNames"}</Badge>
              </button>
            ))}
            {query.trim().length >= 2 && !searching && results.length === 0 && (
              <p className="px-2 py-3 text-[12px] text-slate-500">No matches — try a larger town or a different spelling.</p>
            )}
          </div>
        </div>
      </Card>

      {selected && (
        <Card>
          <PanelTitle
            title={`${snapshot?.city_name || selected.name}${snapshot?.state ? `, ${snapshot.state}` : ""}`}
            sub={snapshot ? `${snapshot.points_source} · fetched ${fmtTime(snapshot.fetched_at)} UTC · mode ${snapshot.mode}` : "Loading live snapshot…"}
            right={snapLoading ? <RefreshCw size={16} className="animate-spin text-cyan-300" /> : <Thermometer size={16} className="text-slate-500" />} />
          <div className="flex flex-wrap gap-2 px-4 pb-3">
            <button disabled={busy !== null || snapLoading} onClick={() => act("ingest", () => apiPost(`/api/real/ingest?city=${encodeURIComponent(selected.id)}`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-emerald-800 bg-emerald-950/60 px-2.5 py-1.5 text-[12px] font-medium text-emerald-200 transition hover:bg-emerald-900/50 disabled:opacity-40">
              <Database size={13} /> {busy === "ingest" ? "Ingesting…" : "Ingest into Tiger Cloud"}
            </button>
            <button disabled={busy !== null} onClick={() => act("roads", () => apiGet(`/api/real/roads?city=${encodeURIComponent(selected.id)}&radius=3000&limit=30`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Navigation size={13} /> {busy === "roads" ? "Querying OSM…" : "Loading roads"}
            </button>
            <button disabled={busy !== null} onClick={() => act("stations", () => apiGet(`/api/real/stations?city=${encodeURIComponent(selected.id)}`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Gauge size={13} /> {busy === "stations" ? "Checking stations…" : "Ground stations"}
            </button>
            {selected.id === "bengaluru" && (
              <button disabled={busy !== null} onClick={() => act("gtfs", () => apiPost(`/api/real/gtfs/ingest-bundled?city=bengaluru`))}
                className="inline-flex items-center gap-1.5 rounded-md border border-violet-800 bg-violet-950/60 px-2.5 py-1.5 text-[12px] font-medium text-violet-200 transition hover:bg-violet-900/50 disabled:opacity-40">
                <Bus size={13} /> {busy === "gtfs" ? "Ingesting BMTC GTFS…" : "Ingest BMTC GTFS schedule"}
              </button>
            )}
          </div>
          {msg && <p className="mx-4 mb-3 break-all rounded-md border border-[#26314a] bg-black/30 px-3 py-2 font-mono text-[11px] text-slate-300">{msg}</p>}
          <div className="px-4 pb-4">
            {snapshot?.traffic_summary && (
              <p className="pb-2 text-[12px] text-slate-300">
                TomTom city traffic (derived over {snapshot.traffic_summary.points_reporting} sampled points): mean {fmt(snapshot.traffic_summary.mean_current_speed_kmh, 0)} km/h vs free-flow {fmt(snapshot.traffic_summary.mean_free_flow_speed_kmh, 0)} km/h · slowest near {snapshot.traffic_summary.slowest_point} ({fmt(snapshot.traffic_summary.min_current_speed_kmh, 0)} km/h) · travel-time ratio {fmt(snapshot.traffic_summary.mean_travel_time_ratio, 2)}×{snapshot.traffic_summary.road_closures ? ` · ${snapshot.traffic_summary.road_closures} road closure(s)` : ""}
              </p>
            )}
            {snapshot?.ground_station && (
              <p className="pb-2 text-[12px] text-emerald-200/90">
                Measured ground truth — nearest reporting OpenAQ station: {snapshot.ground_station.name} ({snapshot.ground_station.provider || "OpenAQ"}, {fmtInt(snapshot.ground_station.distance_m)} m away): PM2.5 {fmt(snapshot.ground_station.pm25_ugm3)} µg/m³ → AQI {fmt(snapshot.ground_station.aqi, 0)} (EPA){snapshot.ground_station.pm10_ugm3 != null ? ` · PM10 ${fmt(snapshot.ground_station.pm10_ugm3)} µg/m³` : ""}{snapshot.ground_station.no2_ugm3 != null ? ` · NO₂ ${fmt(snapshot.ground_station.no2_ugm3)} µg/m³` : ""} · observed {fmtTime(snapshot.ground_station.observed_utc)} UTC
              </p>
            )}
            {snapshot?.model_note && <p className="pb-3 text-[11px] text-slate-500">{snapshot.model_note}</p>}
            {snapError && <p className="text-[12px] text-red-300">Snapshot failed: {snapError}</p>}
            {snapLoading && <p className="text-[12px] text-slate-400">Fetching live Open-Meteo weather + air quality…</p>}
            {!snapLoading && points.length > 0 && (
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                {points.map((p: any) => (
                  <div key={p.id} className="rounded-md border border-[#1e2638] bg-black/25 p-3">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-[13px] font-semibold text-slate-100">{p.name}</p>
                      {p.cached && <Badge tone="violet">cached</Badge>}
                    </div>
                    <div className="mt-2 flex items-baseline gap-2">
                      <span className="text-2xl font-bold text-slate-50">{fmt(p.weather?.temperature_c)}°C</span>
                      <AqiBadge aqi={p.air?.aqi} />
                    </div>
                    <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-slate-400">
                      <span className="flex items-center gap-1"><Droplets size={11} /> humidity {fmt(p.weather?.["humidity_%"], 0)}%</span>
                      <span className="flex items-center gap-1"><Wind size={11} /> wind {fmt(p.weather?.wind_speed_kmh)} km/h</span>
                      <span>rain {fmt(p.weather?.precipitation_mm, 2)} mm</span>
                      <span>pressure {fmt(p.weather?.pressure_hpa, 0)} hPa</span>
                      <span>PM2.5 {fmt(p.air?.pm25_ugm3)} µg/m³</span>
                      <span>PM10 {fmt(p.air?.pm10_ugm3)} µg/m³</span>
                      <span>NO₂ {fmt(p.air?.no2_ugm3)} µg/m³</span>
                      <span>O₃ {fmt(p.air?.o3_ugm3)} µg/m³</span>
                      <span className="col-span-2">
                        traffic: {p.traffic ? `${fmt(p.traffic.current_speed_kmh, 0)} km/h · free-flow ${fmt(p.traffic.free_flow_speed_kmh, 0)} km/h${p.traffic.road_closure ? " · ROAD CLOSED" : ""} (TomTom)` : "not configured — set TOMTOM_API_KEY"}
                      </span>
                      <span className="col-span-2 text-slate-500">
                        observed {p.weather?.observed_at || p.air?.observed_at || "—"} local · {p.weather?.source || "open-meteo"}
                        {p.error ? ` · ${p.error}` : ""}
                      </span>
                    </dl>
                  </div>
                ))}
              </div>
            )}
            {snapshot?.sources && (
              <p className="pt-3 text-[11px] text-slate-500">
                Sources — weather/air: {snapshot.sources.weather_air} · ground air: {snapshot.sources.ground_air} · traffic: {snapshot.sources.traffic} · transit: {snapshot.sources.transit}
              </p>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
