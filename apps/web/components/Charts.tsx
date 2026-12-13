"use client";
import {
  ResponsiveContainer, AreaChart, Area, LineChart, Line, BarChart, Bar,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from "recharts";
import { fmtHour } from "@/lib/api";

const tipStyle = { background: "#0b0f1a", border: "1px solid #26314a", borderRadius: 8, color: "#dbe4f3", fontSize: 12 };

export function TrendChart({ data, series, height = 180, yLabel }: {
  data: any[]; series: { key: string; label: string; color: string }[]; height?: number; yLabel?: string;
}) {
  const rows = (data || []).map((d) => ({ ...d, _t: fmtHour(d.time) }));
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={rows} margin={{ top: 6, right: 10, left: -14, bottom: 0 }}>
          <CartesianGrid stroke="#16203a" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="_t" tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={40} />
          <YAxis tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tipStyle} labelFormatter={(v: any) => v} />
          {series.length > 1 && <Legend wrapperStyle={{ fontSize: 11, color: "#8a97ad" }} />}
          {series.map((s) => (
            <Area key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} fill={s.color} fillOpacity={0.14} strokeWidth={2} dot={false} />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function CompareChart({ data, height = 240 }: { data: any[]; height?: number }) {
  const rows = (data || []).map((d) => ({ ...d, _t: fmtHour(d.time) }));
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 6, right: 10, left: -14, bottom: 0 }}>
          <CartesianGrid stroke="#16203a" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="_t" tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={30} />
          <YAxis tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tipStyle} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          <Line type="monotone" dataKey="baseline_congestion" name="Baseline congestion" stroke="#64748b" strokeWidth={2} dot={false} strokeDasharray="5 3" />
          <Line type="monotone" dataKey="scenario_congestion" name="Scenario congestion" stroke="#22d3ee" strokeWidth={2.5} dot={false} />
          <Line type="monotone" dataKey="baseline_aqi" name="Baseline AQI" stroke="#475569" strokeWidth={1.5} dot={false} strokeDasharray="5 3" />
          <Line type="monotone" dataKey="scenario_aqi" name="Scenario AQI" stroke="#c026d3" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function RankBars({ rows, labelKey, valueKey, color = "#22d3ee", unit = "", height }: {
  rows: any[]; labelKey: string; valueKey: string; color?: string; unit?: string; height?: number;
}) {
  const h = height ?? Math.max(120, rows.length * 30);
  return (
    <div style={{ height: h }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} layout="vertical" margin={{ top: 2, right: 12, left: 8, bottom: 2 }}>
          <CartesianGrid stroke="#16203a" horizontal={false} />
          <XAxis type="number" tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey={labelKey} width={118} tick={{ fill: "#aebbd2", fontSize: 11 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tipStyle} formatter={(v: any) => [`${v}${unit}`, "Value"]} />
          <Bar dataKey={valueKey} fill={color} radius={[0, 4, 4, 0]} barSize={12} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function Sparkline({ data, dataKey, color = "#22d3ee", height = 54 }: { data: any[]; dataKey: string; color?: string; height?: number }) {
  const rows = (data || []).map((d) => ({ ...d, _t: fmtHour(d.time) }));
  if (!rows.length) return <p className="py-3 text-xs text-slate-500">No history in window.</p>;
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 4, right: 6, left: -18, bottom: 0 }}>
          <CartesianGrid stroke="#16203a" vertical={false} strokeDasharray="3 3" />
          <XAxis dataKey="_t" tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} minTickGap={50} />
          <YAxis tick={{ fill: "#7c8aa5", fontSize: 10 }} axisLine={false} tickLine={false} />
          <Tooltip contentStyle={tipStyle} />
          <Line type="monotone" dataKey={dataKey} stroke={color} strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
