"""Strict guardrails for AI-generated analytical SQL (defence in depth:
the agent only ever emits planner-built SELECTs; this validator runs again
before execution through MCP / Postgres)."""
from __future__ import annotations
import re

ALLOWED_TABLES = {
    "traffic_metrics", "air_quality_metrics", "weather_metrics", "energy_metrics",
    "transit_metrics", "water_level_metrics", "city_sensors", "city_roads",
    "neighborhoods", "simulation_scenarios", "simulation_results",
    "anomaly_events", "ai_investigations",
    "traffic_5min", "traffic_hourly", "air_hourly", "weather_hourly",
    "energy_hourly", "transit_hourly",
}
BLOCKED = re.compile(r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|call|vacuum|attach|detach|merge|replace\s+into)\b", re.I)

def validate_sql(sql: str, max_rows: int = 200) -> tuple[bool, str]:
    if not sql or not sql.strip():
        return False, "empty query"
    s = sql.strip()
    if s.endswith(";"):
        s = s[:-1].strip()
    if ";" in s:
        return False, "multi-statement queries are blocked"
    if not re.match(r"(with\b.*?\b)?select\b", s, re.I | re.S):
        return False, "only SELECT / WITH ... SELECT queries are allowed"
    if BLOCKED.search(s):
        return False, "destructive or DDL keywords are blocked"
    if re.search(r"\b(pg_sleep|pg_read_file|lo_export|dblink)\b", s, re.I):
        return False, "dangerous functions are blocked"
    tables = set(re.findall(r"\bfrom\s+([a-z_][a-z0-9_]*)", s, re.I)) | set(re.findall(r"\bjoin\s+([a-z_][a-z0-9_]*)", s, re.I))
    disallowed = {t.lower() for t in tables} - ALLOWED_TABLES
    if disallowed:
        return False, f"tables not on the analytical allowlist: {sorted(disallowed)}"
    m = re.search(r"\blimit\s+(\d+)", s, re.I)
    if not m:
        return False, f"queries must carry an explicit LIMIT (<= {max_rows})"
    if int(m.group(1)) > max_rows:
        return False, f"LIMIT {m.group(1)} exceeds maximum {max_rows}"
    return True, "ok"

def ensure_limit(sql: str, max_rows: int = 200) -> str:
    s = sql.strip().rstrip(";")
    if not re.search(r"\blimit\s+\d+", s, re.I):
        s += f" LIMIT {max_rows}"
    return s
