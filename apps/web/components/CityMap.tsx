"use client";
import { useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { congestionColor, aqiColor } from "@/lib/api";

export type MapMode = "traffic" | "air" | "weather" | "energy" | "transit" | "overview";

const STYLE: maplibregl.StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#070b14" } }],
};

function nbrColor(n: any, mode: MapMode): string {
  if (mode === "air") return aqiColor(n.aqi);
  if (mode === "energy") {
    const g = n.grid_load ?? 0;
    return g >= 85 ? "#ef4444" : g >= 70 ? "#f97316" : g >= 50 ? "#8b5cf6" : "#38bdf8";
  }
  if (mode === "weather") {
    const r = n.rainfall_mm ?? 0;
    return r >= 8 ? "#38bdf8" : r >= 2 ? "#0ea5e9" : r >= 0.2 ? "#6366f1" : "#1e293b";
  }
  if (mode === "transit") return "#8b5cf6";
  return congestionColor(n.congestion);
}

export default function CityMap({
  neighborhoods = [], roads = [], sensors = [], transit = [], geography,
  mode = "traffic", height = 420, showSensors = true, showRoads = true,
  showTransit = true, showNeighborhoods = true, onSensorClick, highlightNeighborhoods = [],
}: {
  neighborhoods?: any[]; roads?: any[]; sensors?: any[]; transit?: any[]; geography?: any;
  mode?: MapMode; height?: number; showSensors?: boolean; showRoads?: boolean;
  showTransit?: boolean; showNeighborhoods?: boolean; onSensorClick?: (s: any) => void;
  highlightNeighborhoods?: string[];
}) {
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const readyRef = useRef(false);
  const propsRef = useRef<any>({});
  propsRef.current = { neighborhoods, roads, sensors, transit, geography, mode, showSensors, showRoads, showTransit, showNeighborhoods, highlightNeighborhoods, onSensorClick };

  function buildSources(p: any) {
    const nbrFeatures = (p.neighborhoods || []).map((n: any) => ({
      type: "Feature" as const,
      properties: { id: n.id, name: n.name, color: nbrColor(n, p.mode), critical: (n.flood_risk ?? 0) >= 0.6 || (n.congestion ?? 0) >= 0.75 },
      geometry: { type: "Polygon" as const, coordinates: [(n.polygon || []).map((c: number[]) => [c[1], c[0]])] },
    }));
    const roadFeatures = (p.roads || []).map((r: any) => ({
      type: "Feature" as const,
      properties: { id: r.id, name: r.road_name, color: congestionColor(r.congestion_index), congestion: r.congestion_index ?? -1 },
      geometry: { type: "LineString" as const, coordinates: (r.geometry || []).map((c: number[]) => [c[1], c[0]]) },
    }));
    const sensorFeatures = (p.sensors || []).map((s: any) => ({
      type: "Feature" as const,
      properties: {
        id: s.id, name: s.sensor_name, type: s.sensor_type,
        color: s.sensor_type === "traffic" ? congestionColor(s.last_reading?.congestion_index)
          : s.sensor_type === "air_quality" ? aqiColor(s.last_reading?.aqi)
          : s.sensor_type === "water_level" ? ((s.last_reading?.flood_risk ?? 0) >= 0.6 ? "#ef4444" : "#38bdf8")
          : s.sensor_type === "electricity" ? ((s.last_reading?.grid_load_percentage ?? 0) >= 85 ? "#ef4444" : "#8b5cf6")
          : s.sensor_type === "weather" ? "#22d3ee" : "#a78bfa",
        active: s.status === "active" ? 1 : 0,
      },
      geometry: { type: "Point" as const, coordinates: [s.longitude, s.latitude] },
    }));
    const transitFeatures = (p.transit || []).map((t: any) => ({
      type: "Feature" as const,
      properties: { id: `${t.vehicle_id}`, delay: t.delay_minutes ?? 0 },
      geometry: { type: "Point" as const, coordinates: [t.longitude, t.latitude] },
    }));
    const river = p.geography?.river || [];
    const lake = p.geography?.lake || [];
    return {
      nbr: { type: "FeatureCollection" as const, features: nbrFeatures },
      roads: { type: "FeatureCollection" as const, features: roadFeatures },
      sensors: { type: "FeatureCollection" as const, features: sensorFeatures },
      transit: { type: "FeatureCollection" as const, features: transitFeatures },
      river: { type: "FeatureCollection" as const, features: river.length ? [{ type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: river.map((c: number[]) => [c[1], c[0]]) } }] : [] },
      lake: { type: "FeatureCollection" as const, features: lake.length ? [{ type: "Feature" as const, properties: {}, geometry: { type: "Polygon" as const, coordinates: [lake.map((c: number[]) => [c[1], c[0]])] } }] : [] },
    };
  }

  function refresh(map: maplibregl.Map) {
    const p = propsRef.current;
    const data = buildSources(p);
    const set = (id: string, fc: any) => {
      const src = map.getSource(id) as maplibregl.GeoJSONSource | undefined;
      if (src) src.setData(fc);
    };
    set("nbr", data.nbr); set("roads", data.roads); set("sensors", data.sensors);
    set("transit", data.transit); set("river", data.river); set("lake", data.lake);
    const vis = (id: string, on: boolean) => { if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none"); };
    vis("nbr-fill", p.showNeighborhoods); vis("nbr-line", p.showNeighborhoods);
    vis("roads-line", p.showRoads && p.mode !== "transit");
    vis("roads-casing", p.showRoads && p.mode !== "transit");
    vis("sensors-dot", p.showSensors);
    vis("transit-dot", p.showTransit && (p.mode === "transit" || p.mode === "overview"));
    // crisis highlight: thick outline already via color; add popup-free emphasis by filter
    const hl = p.highlightNeighborhoods || [];
    if (map.getLayer("nbr-fill")) {
      map.setPaintProperty("nbr-fill", "fill-opacity", ["case", ["in", ["get", "name"], ["literal", hl.map((id: string) => (p.neighborhoods || []).find((n: any) => n.id === id)?.name).filter(Boolean)]], 0.55, 0.28]);
    }
  }

  useEffect(() => {
    if (!ref.current || mapRef.current) return;
    const map = new maplibregl.Map({
      container: ref.current,
      style: STYLE,
      center: [77.5946, 12.9716],
      zoom: 11.4,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "top-right");
    map.on("load", () => {
      const empty: any = { type: "FeatureCollection", features: [] };
      for (const id of ["nbr", "roads", "sensors", "transit", "river", "lake"]) {
        if (!map.getSource(id)) map.addSource(id, { type: "geojson", data: empty });
      }
      map.addLayer({ id: "river-line", type: "line", source: "river", paint: { "line-color": "#155e75", "line-width": 5, "line-opacity": 0.9 } });
      map.addLayer({ id: "lake-fill", type: "fill", source: "lake", paint: { "fill-color": "#164e63", "fill-opacity": 0.85 } });
      map.addLayer({ id: "nbr-fill", type: "fill", source: "nbr", paint: { "fill-color": ["get", "color"], "fill-opacity": 0.3 } });
      map.addLayer({ id: "nbr-line", type: "line", source: "nbr", paint: { "line-color": "#334155", "line-width": 1, "line-dasharray": [3, 2] } });
      map.addLayer({ id: "roads-casing", type: "line", source: "roads", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#0f172a", "line-width": 7, "line-opacity": 0.9 } });
      map.addLayer({ id: "roads-line", type: "line", source: "roads", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": 3.5, "line-opacity": 0.95 } });
      map.addLayer({ id: "transit-dot", type: "circle", source: "transit", paint: { "circle-radius": 5, "circle-color": "#a78bfa", "circle-stroke-color": "#ede9fe", "circle-stroke-width": 1.2 } });
      map.addLayer({ id: "sensors-dot", type: "circle", source: "sensors", paint: {
        "circle-radius": ["case", ["==", ["get", "active"], 1], 4.5, 3],
        "circle-color": ["get", "color"], "circle-stroke-color": "#05070d", "circle-stroke-width": 1,
        "circle-opacity": ["case", ["==", ["get", "active"], 1], 0.95, 0.35],
      } });
      map.on("click", "sensors-dot", (e) => {
        const f = e.features?.[0];
        if (!f) return;
        const id = f.properties.id;
        const s = (propsRef.current.sensors || []).find((x: any) => x.id === id);
        if (s && propsRef.current.onSensorClick) propsRef.current.onSensorClick(s);
      });
      map.on("mouseenter", "sensors-dot", () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", "sensors-dot", () => { map.getCanvas().style.cursor = ""; });
      readyRef.current = true;
      refresh(map);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (map && readyRef.current) refresh(map);
  }, [neighborhoods, roads, sensors, transit, geography, mode, showSensors, showRoads, showTransit, showNeighborhoods, highlightNeighborhoods]);

  return <div ref={ref} style={{ height }} className="w-full overflow-hidden rounded-lg border border-[#1e2638]" />;
}

export function MapLegend({ mode }: { mode: MapMode }) {
  const items: Record<string, [string, string][]> = {
    traffic: [["Low <0.30", "#22c55e"], ["Moderate", "#eab308"], ["High", "#f97316"], ["Severe ≥0.75", "#ef4444"]],
    air: [["Good ≤50", "#22c55e"], ["Moderate ≤100", "#eab308"], ["USG ≤150", "#f97316"], ["Unhealthy ≤200", "#ef4444"], ["Very unhealthy", "#c026d3"]],
    weather: [["Dry", "#1e293b"], ["Light rain", "#6366f1"], ["Rain ≥2mm", "#0ea5e9"], ["Heavy ≥8mm", "#38bdf8"]],
    energy: [["Normal load", "#38bdf8"], ["Rising", "#8b5cf6"], ["High ≥70%", "#f97316"], ["Critical ≥85%", "#ef4444"]],
    transit: [["Vehicle (delay-sized pulse)", "#a78bfa"]],
    overview: [["Congestion + sensors", "#22d3ee"]],
  };
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {(items[mode] || items.overview).map(([label, color]) => (
        <span key={label} className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
          <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: color }} />{label}
        </span>
      ))}
    </div>
  );
}
