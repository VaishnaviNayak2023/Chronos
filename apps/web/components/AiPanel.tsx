"use client";
import { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Send, ChevronDown, Database, FileSearch, Lightbulb, ShieldCheck, Sparkles, FlaskConical } from "lucide-react";
import Link from "next/link";
import { apiPost, apiGet, fmtTime } from "@/lib/api";
import { Badge } from "./ui";

export type ChatMsg = { role: "user" | "assistant"; q?: string; result?: any; error?: string };

function EvidenceBlock({ ev }: { ev: any }) {
  if (!ev) return null;
  if (Array.isArray(ev)) {
    if (!ev.length) return <p className="text-xs text-slate-500">No rows returned.</p>;
    const keys = Object.keys(ev[0]).slice(0, 6);
    return (
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-left text-[11px]">
          <thead><tr className="border-b border-[#1e2638] text-slate-500">{keys.map((k) => <th key={k} className="px-2 py-1 font-medium">{k}</th>)}</tr></thead>
          <tbody>{ev.slice(0, 10).map((r: any, i: number) => (
            <tr key={i} className="border-b border-[#131b2e] text-slate-300">{keys.map((k) => <td key={k} className="px-2 py-1">{String(r[k] ?? "—")}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
    );
  }
  return (
    <pre className="max-h-56 overflow-auto scroll-thin rounded-md bg-black/40 p-2.5 font-mono text-[11px] leading-relaxed text-slate-300">
      {JSON.stringify(ev, null, 2).slice(0, 4000)}
    </pre>
  );
}

export function AiMessage({ msg }: { msg: ChatMsg }) {
  if (msg.role === "user") {
    return (
      <div className="ml-auto max-w-[88%] rounded-lg rounded-br-sm bg-cyan-500/15 border border-cyan-800/60 px-3 py-2 text-[13px] text-cyan-50">
        {msg.q}
      </div>
    );
  }
  if (msg.error) {
    return (
      <div className="mr-auto max-w-[92%] rounded-lg rounded-bl-sm border border-red-800/70 bg-red-950/40 px-3 py-2 text-[13px] text-red-200">
        Investigation failed: <span className="font-mono text-xs">{msg.error}</span>
        <p className="mt-1 text-[11px] text-red-300/80">The agent did not fabricate a result. Check backend status and retry.</p>
      </div>
    );
  }
  const r = msg.result || {};
  return (
    <div className="mr-auto w-full max-w-[96%] rounded-lg rounded-bl-sm border border-[#1e2638] bg-[#0d1322] px-3.5 py-3 text-[13px] leading-relaxed text-slate-200">
      <p className="whitespace-pre-wrap">{r.answer}</p>

      {r.scenario && (
        <div className="mt-2.5 rounded-md border border-violet-800/60 bg-violet-950/30 p-2.5">
          <p className="flex items-center gap-1.5 text-[12px] font-medium text-violet-200">
            <FlaskConical size={13} /> Deterministic simulation · {r.scenario.scenario_type} · {r.scenario.model_version}
          </p>
          <p className="mt-1 text-[12px] text-slate-300">
            Peak congestion Δ {r.scenario.summary?.peak_congestion_delta}, avg speed Δ {r.scenario.summary?.avg_speed_delta} km/h,
            max flood-risk {r.scenario.summary?.max_flood_risk}. · <Link href="/scenario-lab" className="text-cyan-300 underline">Open Scenario Lab</Link>
          </p>
        </div>
      )}

      <div className="mt-3 space-y-2.5">
        <div>
          <p className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-cyan-300"><FileSearch size={12} /> EVIDENCE</p>
          <EvidenceBlock ev={r.evidence} />
        </div>
        {Array.isArray(r.observations) && r.observations.length > 0 && (
          <div>
            <p className="mb-1 text-[11px] font-semibold tracking-wider text-slate-400">OBSERVATIONS</p>
            <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-slate-300">{r.observations.map((o: string, i: number) => <li key={i}>{o}</li>)}</ul>
          </div>
        )}
        {Array.isArray(r.recommendations) && r.recommendations.length > 0 && (
          <div>
            <p className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-slate-400"><Lightbulb size={12} /> RECOMMENDATIONS</p>
            <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-slate-300">{r.recommendations.map((o: string, i: number) => <li key={i}>{o}</li>)}</ul>
          </div>
        )}
        {r.confidence && (
          <div className="flex items-start gap-1.5 rounded-md bg-black/30 p-2 text-[11px] text-slate-400">
            <ShieldCheck size={13} className="mt-0.5 shrink-0 text-emerald-400" />
            <span><span className="font-semibold text-slate-300">CONFIDENCE: </span>{r.confidence}</span>
          </div>
        )}
      </div>

      <details className="group mt-3 rounded-md border border-[#1e2638] bg-black/30">
        <summary className="flex cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-[11px] font-medium text-slate-400 hover:text-slate-200">
          <ChevronDown size={13} className="transition group-open:rotate-180" />
          SQL Inspector · {r.execution_source || "backend"} · guard: {r.sql_valid ? "passed" : "warn"}
        </summary>
        <div className="border-t border-[#1e2638] px-2.5 py-2">
          <pre className="overflow-auto scroll-thin font-mono text-[11px] leading-relaxed text-cyan-100/90">{r.generated_sql}</pre>
          <p className="mt-1.5 text-[11px] text-slate-500">{r.execution_note}</p>
          <p className="mt-1 flex flex-wrap items-center gap-1 text-[11px] text-slate-500">
            <Database size={11} /> Sources: {(r.tables || []).map((t: string) => <Badge key={t} tone="slate">{t}</Badge>)}
            <span className="ml-auto">{fmtTime(r.time_range?.as_of || r.created_at)}</span>
          </p>
        </div>
      </details>
    </div>
  );
}

export function AiChat({ compact = false }: { compact?: boolean }) {
  const [msgs, setMsgs] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [suggested, setSuggested] = useState<string[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => { apiGet("/api/ai/suggested-questions").then(setSuggested).catch(() => {}); }, []);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" }); }, [msgs, busy]);

  async function ask(q: string) {
    const question = q.trim();
    if (!question || busy) return;
    setInput(""); setBusy(true);
    setMsgs((m) => [...m, { role: "user", q: question }]);
    try {
      const r = await apiPost("/api/ai/ask", { question });
      setMsgs((m) => [...m, { role: "assistant", result: r }]);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", error: String(e.message || e) }]);
    } finally { setBusy(false); }
  }

  return (
    <div className="flex h-full flex-col">
      <div ref={scrollRef} className="scroll-thin flex-1 space-y-3 overflow-y-auto px-3 py-3">
        {msgs.length === 0 && (
          <div className="rounded-lg border border-dashed border-[#26314a] p-3 text-[12px] leading-relaxed text-slate-400">
            <p className="flex items-center gap-1.5 font-medium text-slate-200"><Sparkles size={14} className="text-cyan-300" /> Ask about the live city twin</p>
            <p className="mt-1">CHRONOS Intelligence plans read-only SQL, executes it (Tiger MCP when connected), and answers only from returned evidence.</p>
          </div>
        )}
        <AnimatePresence initial={false}>
          {msgs.map((m, i) => (
            <motion.div key={i} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}>
              <AiMessage msg={m} />
            </motion.div>
          ))}
        </AnimatePresence>
        {busy && (
          <div className="flex items-center gap-2 text-[12px] text-cyan-300">
            <span className="h-2 w-2 animate-ping rounded-full bg-cyan-400" /> Investigating city data…
          </div>
        )}
      </div>

      {suggested.length > 0 && msgs.length === 0 && (
        <div className="scroll-thin flex gap-1.5 overflow-x-auto px-3 pb-2">
          {suggested.slice(0, 6).map((s) => (
            <button key={s} onClick={() => ask(s)} className="shrink-0 rounded-full border border-[#26314a] bg-[#101624] px-2.5 py-1 text-[11px] text-slate-300 hover:border-cyan-700 hover:text-cyan-200">
              {s}
            </button>
          ))}
        </div>
      )}

      <form onSubmit={(e) => { e.preventDefault(); ask(input); }} className="flex items-center gap-2 border-t border-[#1e2638] p-3">
        <input value={input} onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about traffic, air, energy, rainfall…"
          className="min-w-0 flex-1 rounded-md border border-[#26314a] bg-black/40 px-3 py-2 text-[13px] text-slate-100 placeholder:text-slate-600 focus:border-cyan-600 focus:outline-none" />
        <button type="submit" disabled={busy || !input.trim()}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-cyan-500 text-slate-950 transition hover:bg-cyan-400 disabled:opacity-40">
          <Send size={16} />
        </button>
      </form>
      {!compact && <p className="px-3 pb-2 text-[10px] text-slate-600">Read-only investigations only. Projection questions run the deterministic Scenario Lab engine.</p>}
    </div>
  );
}
