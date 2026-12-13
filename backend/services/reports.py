"""Reports centre: data-backed summaries for daily/weekly/environmental/
energy/anomaly/scenario reports, plus a minimal stdlib PDF writer."""
from __future__ import annotations
from datetime import timedelta


def build_report(store, kind: str) -> dict:
    now = store.now
    if kind == "daily":
        days, title = 1, "Daily City Health Report"
    elif kind == "weekly_traffic":
        days, title = 7, "Weekly Traffic Report"
    elif kind == "environmental":
        days, title = 7, "Environmental Quality Report"
    elif kind == "energy":
        days, title = 7, "Energy Consumption Report"
    elif kind == "anomaly":
        days, title = 7, "Anomaly Report"
    elif kind == "scenario":
        days, title = 1, "Scenario Impact Report"
    else:
        days, title = 1, "Daily City Health Report"

    kpis = store.kpis(days * 24, now)
    nbrs = store.neighborhood_latest(now)
    roads = sorted(store.roads_latest(now), key=lambda r: r["congestion_index"] or 0, reverse=True)
    anomalies = [a for a in store.anomalies() if (now - timedelta(days=days)).isoformat() <= a["detected_at"] <= now.isoformat()]
    scenarios = list(store.scenarios.values())[-5:]

    recs = []
    worst_aqi = max(nbrs, key=lambda n: n["aqi"] or 0) if nbrs else None
    worst_cong = roads[0] if roads else None
    if worst_aqi:
        recs.append(f"Prioritise air-quality action in {worst_aqi['name']} (AQI {worst_aqi['aqi']}).")
    if worst_cong:
        recs.append(f"Review signal timing / capacity on {worst_cong['road_name']} (congestion {worst_cong['congestion_index']}).")
    if anomalies:
        recs.append(f"Investigate {len(anomalies)} detected anomal{'y' if len(anomalies)==1 else 'ies'} with CHRONOS Intelligence before the next briefing.")
    if not recs:
        recs.append("No urgent actions from this window; continue routine monitoring.")

    summary = (
        f"{title} for NOVA CITY, generated {now.isoformat()} from {store.mode} data "
        f"({store.counts()} rows across hypertable-equivalent series). "
        f"Average congestion {kpis['avg_congestion']}, citywide AQI {kpis['citywide_aqi']}, "
        f"temperature {kpis['avg_temperature']}°C, grid demand ≈{kpis['electricity_demand_kwh']} kWh, "
        f"{kpis['anomalies_open']} open anomalies."
    )
    return {
        "kind": kind, "title": title, "generated_at": now.isoformat(), "mode": store.mode,
        "summary": summary, "kpis": kpis,
        "neighborhoods": nbrs, "top_congested_roads": roads[:8],
        "anomalies": anomalies[:15], "scenarios": scenarios,
        "recommendations": recs,
        "assumptions": "Congestion/AQI/energy figures are means over the report window from persisted simulated sensor observations. Scenario figures (if present) are illustrative estimates from chronos-sim-v1.",
    }


def pdf_bytes(report: dict) -> bytes:
    """Minimal single-font PDF (stdlib only) — enough for a printable report."""
    lines: list[str] = []
    def add(s=""):
        lines.append(s)
    add(report["title"].upper())
    add(f"Generated: {report['generated_at']}  |  Data mode: {report['mode']}")
    add("")
    add("EXECUTIVE SUMMARY")
    # wrap
    words = report["summary"].split()
    cur = ""
    for w in words:
        if len(cur) + len(w) > 95:
            add(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        add(cur)
    add("")
    k = report["kpis"]
    add("KEY METRICS")
    for label, val in [("Sensors active", f"{k['sensors_active']}/{k['sensors_total']}"),
                       ("Avg congestion", k["avg_congestion"]), ("Citywide AQI", k["citywide_aqi"]),
                       ("Avg temperature (C)", k["avg_temperature"]), ("Electricity demand (kWh)", k["electricity_demand_kwh"]),
                       ("Avg transit delay (min)", k["avg_delay_min"]), ("Open anomalies", k["anomalies_open"])]:
        add(f"  {label}: {val}")
    add("")
    add("TOP CONGESTED ROADS")
    for r in report["top_congested_roads"][:5]:
        add(f"  {r['road_name']}: congestion {r['congestion_index']}, speed {r['average_speed']} km/h")
    add("")
    add("WORST AIR NEIGHBORHOODS")
    for n in sorted(report["neighborhoods"], key=lambda x: x["aqi"] or 0, reverse=True)[:5]:
        add(f"  {n['name']}: AQI {n['aqi']}, PM2.5 {n['pm25']} ug/m3")
    add("")
    add("RECOMMENDATIONS")
    for r in report["recommendations"]:
        add(f"  - {r}")
    add("")
    add("ASSUMPTIONS")
    add(report["assumptions"][:400])

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("°", "deg").replace("—", "-").replace("₂", "2")

    content_lines = []
    y = 800
    for line in lines:
        content_lines.append(f"BT /F1 11 Tf 56 {y} Td ({esc(line)}) Tj ET")
        y -= 16
        if y < 60:
            y = 800
    content = "\n".join(content_lines).encode("latin-1", "replace")
    objs = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>")
    objs.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
