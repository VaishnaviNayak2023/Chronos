"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "@/lib/api";

export function useApi<T = any>(path: string | null, deps: any[] = [], pollMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!path);
  const alive = useRef(true);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await apiGet<T>(path);
      if (!alive.current) return;
      setData(d); setError(null);
    } catch (e: any) {
      if (alive.current) setError(String(e.message || e));
    } finally {
      if (alive.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => {
    alive.current = true;
    load();
    if (!pollMs) return;
    const t = setInterval(load, pollMs);
    return () => { alive.current = false; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, pollMs]);
  return { data, error, loading, reload: load };
}

/** Polling app status (sim clock, Tiger/MCP pills) for the shell header. */
export function useStatus(pollMs = 6000) {
  return useApi<any>("/api/status", [], pollMs);
}
