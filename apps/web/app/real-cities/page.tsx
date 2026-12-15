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
  const [hist, setHist] = useState<any>(null);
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
    setSnapshot(null); setSnapError(null); setMsg(null); setHist(null);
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
    if (kind === "gtfs") return `GTFS scheduled transit ingested (${r.feed || "bundled feed"}): +${fmtInt(r.inserted)} rows for ${r.service_date} (source gtfs-scheduled${r.counts?.truncated_at_max_rows ? `; capped at ${fmtInt(r.attempted)} of ${fmtInt(r.counts.stop_times_active_seen)} scheduled stop-times that day` : ""}; schedules, not live positions)`;
    if (kind === "rt") return `Live vehicle positions ingested (${r.feed_name}): +${fmtInt(r.inserted)} of ${fmtInt(r.entities)} vehicles at feed time ${fmtTime(r.feed_timestamp)} (source gtfs-realtime)`;
    if (kind === "history") return `Real history backfilled: +${fmtInt(r.inserted_weather)} weather, +${fmtInt(r.inserted_air)} air hourly rows (${r.requested_window?.start} → ${r.requested_window?.end}, covered ${r.covered_hours?.weather ?? "—"}h weather / ${r.covered_hours?.air ?? "—"}h air, source ${r.source})`;
    if (kind === "histchart") return r.available ? `History chart loaded: ${fmtInt(r.stats?.hours)} hourly points · temp avg ${fmt(r.stats?.temp_avg_c)}°C · PM2.5 avg ${fmt(r.stats?.pm25_avg_ugm3)} µg/m³${r.stats?.worst_aqi ? ` · worst AQI ${fmt(r.stats.worst_aqi.aqi, 0)}` : ""}` : `No backfilled history yet for this place (${r.reason || "run Backfill first"})`;
    if (kind === "realscn") return `Real-city what-if (${r.scenario_type}${r.parameters?.closed_point ? ` — closed point: ${r.parameters.closed_point}` : ""}): congestion ${fmt(r.summary?.avg_congestion, 2)} → ${fmt(r.summary?.avg_congestion_scenario, 2)} (Δ ${fmt(r.summary?.avg_congestion_delta, 2)}), speed ${fmt(r.summary?.avg_speed_kmh, 0)} → ${fmt(r.summary?.avg_speed_scenario_kmh, 0)} km/h, AQI ${fmt(r.summary?.avg_aqi, 0)} → ${fmt(r.summary?.avg_aqi_scenario, 0)} over ${r.parameters?.duration_hours ?? "—"}h · first-order estimate from measured baselines (see assumptions)`;
    if (kind === "trecord") return `Recorded measured TomTom flow for ${r.city_name || r.city}: ${r.points} points (+${r.inserted} new rows) at ${fmtTime(r.sample_time)} UTC · ${r.note || ""}`;
    if (kind === "thistory") return r.available ? `Recorded traffic history: ${r.stats?.hours} hourly mean(s) since ${fmtTime(r.stats?.first_hour)} · avg speed ${fmt(r.stats?.avg_speed_kmh, 1)} km/h · ${r.note || ""}` : `No recorded traffic samples for this city yet — press “Record traffic now”, then check back after the next hourly recording (history accrues forward; no free archive exists).`;
    if (kind === "netscn") {
      const top = (r.top_affected_roads || []).slice(0, 3).map((x: any) =>
        `${x.road} ${fmt(x.speed_before_kmh, 0)}→${fmt(x.speed_after_kmh, 0)} km/h`).join(" · ");
      return `Road-network what-if (${r.scenario_type}${r.parameters?.closed_road ? ` — closed: ${r.parameters.closed_road}` : ""}${r.scenario_type !== "road_closure" ? ` — demand +${r.parameters?.traffic_increase_pct ?? "—"}%` : ""}): graph ${fmtInt(r.graph?.ways)} OSM ways / ${fmtInt(r.graph?.edges)} links, ${r.graph?.zones} zones on the connected network${r.graph?.zones_dropped?.length ? ` (${r.graph.zones_dropped.length} zone(s) outside it, listed in the panel)` : ""} · vehicle-hours ${fmt(r.baseline?.vehicle_hours, 0)} → ${fmt(r.scenario?.vehicle_hours, 0)} h (Δ ${fmt(r.summary?.vehicle_hours_delta_pct, 1)}%), mean speed ${fmt(r.baseline?.mean_speed_kmh, 1)} → ${fmt(r.scenario?.mean_speed_kmh, 1)} km/h${r.demand_served_fraction && r.demand_served_fraction.scenario < 0.999 ? ` · demand served fell to ${fmt(r.demand_served_fraction.scenario * 100, 0)}% (some trips have no route in the modelled area — vehicle-hours drop partly reflects unserved trips)` : ""} · top affected: ${top || "—"} · ${r.label || ""} Assumptions: ${r.assumptions || ""}`;
    }
    if (kind === "purpleair") {
      if (!r.available) return `PurpleAir unavailable: ${r.reason}`;
      return `PurpleAir community sensors within ${r.radius_km ?? "—"} km: ${r.sensors_found} found${r.mean_pm25_ugm3 != null ? ` · mean PM2.5 ${fmt(r.mean_pm25_ugm3, 1)} µg/m³${r.sensors?.[0] ? ` · nearest: ${r.sensors[0].name || "sensor"} (${r.sensors[0].distance_km} km, PM2.5 ${fmt(r.sensors[0].pm25_ugm3, 1)} µg/m³)` : ""}` : " · none reporting PM2.5 right now"} · ${r.note || ""}`;
    }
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

  async function loadHistory() {
    if (!selected) return null;
    const r = await apiGet<any>(`/api/real/history?city=${encodeURIComponent(selected.id)}&days=30`);
    setHist(r);
    return r;
  }

  async function backfillHistory() {
    if (!selected) return;
    setBusy("history"); setMsg(null);
    try {
      const r = await apiPost<any>(`/api/real/history/backfill?city=${encodeURIComponent(selected.id)}&days=30`);
      setMsg(fmtResult("history", r));
      await loadHistory();
    } catch (e: any) { setMsg(`Failed: ${String(e.message || e)}`); }
    finally { setBusy(null); }
  }

  const GTFS_IDS = ["bengaluru", "delhi", "mumbai", "hyderabad", "chennai", "pune", "kolkata", "ahmedabad", "kochi", "jaipur", "lucknow"];
  // city id -> GTFS-Realtime feed id (Hyderabad buses publish under the TGSRTC statewide feed)
  const RT_FEED_FOR: Record<string, string> = { delhi: "delhi", bengaluru: "bengaluru", mumbai: "mumbai", pune: "pune", ahmedabad: "ahmedabad", hyderabad: "tgsrtc" };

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
        <Badge tone="slate">transit: GTFS schedules in 11 cities · live buses in 6 metros + statewide feeds</Badge>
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
            <button disabled={busy !== null} onClick={backfillHistory}
              className="inline-flex items-center gap-1.5 rounded-md border border-cyan-800 bg-cyan-950/60 px-2.5 py-1.5 text-[12px] font-medium text-cyan-100 transition hover:bg-cyan-900/50 disabled:opacity-40">
              <RefreshCw size={13} /> {busy === "history" ? "Backfilling archive…" : "Backfill 30-day real history"}
            </button>
            <button disabled={busy !== null} onClick={() => act("histchart", loadHistory)}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Thermometer size={13} /> Show history chart
            </button>
            {GTFS_IDS.includes(selected.id) && (
              <button disabled={busy !== null} onClick={() => act("gtfs", () => apiPost(`/api/real/gtfs/ingest-bundled?city=${encodeURIComponent(selected.id)}`))}
                className="inline-flex items-center gap-1.5 rounded-md border border-violet-800 bg-violet-950/60 px-2.5 py-1.5 text-[12px] font-medium text-violet-200 transition hover:bg-violet-900/50 disabled:opacity-40">
                <Bus size={13} /> {busy === "gtfs" ? "Ingesting GTFS…" : `Ingest ${selected.name} GTFS schedule`}
              </button>
            )}
            {RT_FEED_FOR[selected.id] && (
              <button disabled={busy !== null} onClick={() => act("rt", () => apiPost(`/api/real/gtfs/realtime/ingest?feed=${encodeURIComponent(RT_FEED_FOR[selected.id])}`))}
                className="inline-flex items-center gap-1.5 rounded-md border border-emerald-800 bg-emerald-950/60 px-2.5 py-1.5 text-[12px] font-medium text-emerald-100 transition hover:bg-emerald-900/50 disabled:opacity-40">
                <Bus size={13} /> {busy === "rt" ? "Fetching live buses…" : "Ingest live bus positions"}
              </button>
            )}
            <button disabled={busy !== null} onClick={() => act("realscn", () => apiPost(`/api/real/scenario?city=${encodeURIComponent(selected.id)}&scenario_type=traffic_surge&traffic_increase_pct=30&duration_hours=12`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-amber-800 bg-amber-950/60 px-2.5 py-1.5 text-[12px] font-medium text-amber-100 transition hover:bg-amber-900/50 disabled:opacity-40">
              <Gauge size={13} /> {busy === "realscn" ? "Estimating…" : "What-if: traffic +30% (real baselines)"}
            </button>
            <button disabled={busy !== null} onClick={() => act("realscn", () => apiPost(`/api/real/scenario?city=${encodeURIComponent(selected.id)}&scenario_type=road_closure&capacity_reduction_pct=80&duration_hours=12`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-amber-800 bg-amber-950/60 px-2.5 py-1.5 text-[12px] font-medium text-amber-100 transition hover:bg-amber-900/50 disabled:opacity-40">
              <Gauge size={13} /> What-if: close busiest point's road
            </button>
            <button disabled={busy !== null} onClick={() => act("trecord", () => apiPost(`/api/real/traffic/record?city=${encodeURIComponent(selected.id)}`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Gauge size={13} /> {busy === "trecord" ? "Recording…" : "Record traffic now"}
            </button>
            <button disabled={busy !== null} onClick={() => act("thistory", () => apiGet(`/api/real/traffic/history?city=${encodeURIComponent(selected.id)}&days=7`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Gauge size={13} /> Recorded traffic history
            </button>
            <button disabled={busy !== null} onClick={() => act("purpleair", () => apiGet(`/api/real/purpleair?city=${encodeURIComponent(selected.id)}&radius_km=25`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#26314a] bg-[#0b0f1a] px-2.5 py-1.5 text-[12px] text-slate-200 transition hover:border-cyan-800 disabled:opacity-40">
              <Wind size={13} /> {busy === "purpleair" ? "Checking sensors…" : "PurpleAir sensors nearby"}
            </button>
            <button disabled={busy !== null} onClick={() => act("netscn", () => apiPost(`/api/real/network-scenario?city=${encodeURIComponent(selected.id)}&scenario_type=traffic_surge&traffic_increase_pct=30`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-sky-800 bg-sky-950/60 px-2.5 py-1.5 text-[12px] font-medium text-sky-100 transition hover:bg-sky-900/50 disabled:opacity-40">
              <Navigation size={13} /> {busy === "netscn" ? "Running network model (~1 min for big cities)…" : "Network model: traffic +30% on real roads"}
            </button>
            <button disabled={busy !== null} onClick={() => act("netscn", () => apiPost(`/api/real/network-scenario?city=${encodeURIComponent(selected.id)}&scenario_type=road_closure`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-sky-800 bg-sky-950/60 px-2.5 py-1.5 text-[12px] font-medium text-sky-100 transition hover:bg-sky-900/50 disabled:opacity-40">
              <Navigation size={13} /> Network model: close busiest road (reroutes)
            </button>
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
            {hist && (
              <div className="pt-3">
                <PanelTitle title={`Real history — ${hist.city_name || selected.name} (last 30 days)`} sub="Open-Meteo archive (ERA5 + CAMS reanalysis, modelled grid) · source open-meteo-archive" />
                {hist.available ? (
                  <>
                    <p className="pb-2 text-[12px] text-slate-300">
                      {fmtInt(hist.stats?.hours)} hourly points · temperature avg {fmt(hist.stats?.temp_avg_c)}°C (min {fmt(hist.stats?.temp_min_c)}°C, max {fmt(hist.stats?.temp_max_c)}°C) · PM2.5 avg {fmt(hist.stats?.pm25_avg_ugm3)} µg/m³
                      {hist.stats?.worst_aqi ? ` · worst AQI ${fmt(hist.stats.worst_aqi.aqi, 0)} at ${fmtTime(hist.stats.worst_aqi.time)}` : ""}
                    </p>
                    {(() => {
                      const pts = (hist.points || []).filter((p: any) => p.aqi != null);
                      if (!pts.length) return <p className="text-[12px] text-slate-400">No archived air-quality hours in this window yet.</p>;
                      const W = 720, H = 150, maxA = Math.max(100, ...pts.map((p: any) => Math.min(p.aqi, 400)));
                      const path = pts.map((p: any, i: number) =>
                        `${(i / Math.max(1, pts.length - 1)) * W},${H - (Math.min(p.aqi, 400) / maxA) * (H - 12) - 4}`).join(" ");
                      return (
                        <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded-md border border-[#1e2638] bg-black/25" role="img" aria-label="Hourly AQI over the last 30 days">
                          <polyline fill="none" stroke="#22d3ee" strokeWidth="1.6" points={path} />
                          <text x="6" y="14" fill="#94a3b8" fontSize="11">hourly AQI (EPA, from PM2.5) — peak {fmt(maxA, 0)}</text>
                          <text x="6" y={H - 6} fill="#64748b" fontSize="11">{fmtTime(pts[0].time)} → {fmtTime(pts[pts.length - 1].time)}</text>
                        </svg>
                      );
                    })()}
                    <p className="pt-2 text-[11px] text-slate-500">{hist.note}</p>
                  </>
                ) : (
                  <p className="text-[12px] text-slate-400">{hist.reason || "No backfilled history yet — press “Backfill 30-day real history”."}</p>
                )}
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
