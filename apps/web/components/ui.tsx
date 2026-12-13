import { ReactNode } from "react";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-lg border border-[#1e2638] bg-[#0b0f1a]/90 shadow-[0_2px_16px_rgba(0,0,0,0.35)] ${className}`}>
      {children}
    </div>
  );
}

export function PanelTitle({ title, sub, right }: { title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 px-4 pt-3.5 pb-2">
      <div>
        <h3 className="text-[13px] font-semibold tracking-wide text-slate-100">{title}</h3>
        {sub && <p className="mt-0.5 text-[11px] text-slate-500">{sub}</p>}
      </div>
      {right}
    </div>
  );
}

export function Badge({ tone = "slate", children }: { tone?: "slate" | "cyan" | "green" | "amber" | "red" | "violet"; children: ReactNode }) {
  const tones: Record<string, string> = {
    slate: "border-slate-700 bg-slate-800/60 text-slate-300",
    cyan: "border-cyan-800 bg-cyan-950/60 text-cyan-300",
    green: "border-emerald-800 bg-emerald-950/60 text-emerald-300",
    amber: "border-amber-800 bg-amber-950/60 text-amber-300",
    red: "border-red-800 bg-red-950/60 text-red-300",
    violet: "border-violet-800 bg-violet-950/60 text-violet-300",
  };
  return <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium ${tones[tone]}`}>{children}</span>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  const tone = severity === "critical" ? "red" : severity === "high" ? "red" : severity === "medium" ? "amber" : "slate";
  return <Badge tone={tone as any}>{severity}</Badge>;
}

export function RangeSelector({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const opts = ["15m", "1h", "24h", "7d", "30d"];
  return (
    <div className="inline-flex rounded-md border border-[#1e2638] bg-[#0b0f1a] p-0.5">
      {opts.map((o) => (
        <button key={o} onClick={() => onChange(o)}
          className={`rounded px-2.5 py-1 text-[11px] font-medium transition ${value === o ? "bg-cyan-500/20 text-cyan-300" : "text-slate-400 hover:text-slate-200"}`}>
          {o}
        </button>
      ))}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Card className="p-6 text-center">
      <p className="text-sm font-medium text-red-300">Could not load data from the CHRONOS backend</p>
      <p className="mt-1 font-mono text-xs text-slate-500">{message}</p>
      <p className="mt-2 text-xs text-slate-500">Start the backend: <span className="font-mono text-slate-300">cd backend && python -m uvicorn main:app --port 8000</span></p>
      {onRetry && (
        <button onClick={onRetry} className="mt-3 rounded-md border border-cyan-800 bg-cyan-950/50 px-3 py-1.5 text-xs text-cyan-300 hover:bg-cyan-900/50">Retry</button>
      )}
    </Card>
  );
}

export function LoadingState({ label = "Loading city data…" }: { label?: string }) {
  return (
    <Card className="flex items-center gap-3 p-5">
      <span className="h-3 w-3 animate-pulse rounded-full bg-cyan-400" />
      <span className="text-sm text-slate-400">{label}</span>
    </Card>
  );
}
