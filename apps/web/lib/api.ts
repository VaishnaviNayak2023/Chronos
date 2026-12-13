export const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

export async function apiGet<T = any>(path: string): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path} -> ${r.status}`);
  return r.json();
}
export async function apiPost<T = any>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  if (!r.ok) {
    let msg = `${path} -> ${r.status}`;
    try { const d = await r.json(); msg = d.detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}
export { API_BASE as API };

export const fmt = (v: number | null | undefined, nd = 1) =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: nd, minimumFractionDigits: nd });
export const fmtInt = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : Math.round(Number(v)).toLocaleString("en-US");
export function fmtTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}
export function fmtHour(iso?: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
export function congestionColor(c: number | null | undefined): string {
  if (c === null || c === undefined) return "#475569";
  if (c < 0.3) return "#22c55e";
  if (c < 0.55) return "#eab308";
  if (c < 0.75) return "#f97316";
  return "#ef4444";
}
export function aqiColor(aqi: number | null | undefined): string {
  if (aqi === null || aqi === undefined) return "#475569";
  if (aqi <= 50) return "#22c55e";
  if (aqi <= 100) return "#eab308";
  if (aqi <= 150) return "#f97316";
  if (aqi <= 200) return "#ef4444";
  return "#c026d3";
}
export function aqiLabel(aqi: number | null | undefined): string {
  if (aqi === null || aqi === undefined) return "unknown";
  if (aqi <= 50) return "Good";
  if (aqi <= 100) return "Moderate";
  if (aqi <= 150) return "Unhealthy for sensitive groups";
  if (aqi <= 200) return "Unhealthy";
  if (aqi <= 300) return "Very unhealthy";
  return "Hazardous";
}
export const RANGES = [
  { key: "15m", label: "15m" },
  { key: "1h", label: "1h" },
  { key: "24h", label: "24h" },
  { key: "7d", label: "7d" },
  { key: "30d", label: "30d" },
] as const;
