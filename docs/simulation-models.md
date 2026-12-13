# Simulation Models (chronos-sim-v1) — assumptions & limitations

CHRONOS is transparent by design: every number is either a persisted simulated observation or a deterministic transform of one. Nothing is labelled a validated forecast.

## Sensor-data generator (`backend/simulation/engine.py`)

Deterministic seeded RNG; hourly grid; 30-day history + live ticks.

- **Traffic:** demand = capacity × type-factor × (0.35 + rush) × day-boost × weekend/crisis factors; rush = Gaussians at 08:30 & 18:00 (weekend ×0.45). Congestion ≈ min(0.99, (demand/capacity)^1.7 × 0.82). Speed = limit × (1 − 0.62·congestion) × rain factor (up to −45%).
- **Air quality:** PM2.5 = base + traffic-proxy term (mean congestion of the neighborhood’s roads) + industrial-emissions factor, partially washed out by rain. NO₂ follows congestion+industry; O₃ follows temperature. **AQI uses US EPA PM2.5 breakpoints** (disclosed in UI/footer).
- **Weather:** diurnal temperature curve + heatwave days; rain episodes are day-plans (start/length/intensity) with Gaussian temporal shape.
- **Water/flood:** level rises with rain × neighborhood flood factor; `flood_risk` indicator ∈ [0,1]. **Not a hydraulic model.**
- **Energy:** population-scaled diurnal curve × heat effect (+4.5%/°C above 26 °C) × noise; solar renewable curve is daytime-only and rain-damped.
- **Transit:** delay grows with congestion + rain; occupancy peaks with rush.
- **Profiles:** normal, heavy_traffic, heavy_rainfall, heatwave, energy_spike, combined_crisis (crisis applies only to selected neighborhoods).

Relationships (traffic→pollution, rain→speed/water, heat→energy, delay↔congestion) are *modelling assumptions baked into the generator*, useful for demonstrating queries — not evidence about any real city.

## Scenario engine (`backend/simulation/scenarios.py`)

Baseline per road/neighborhood = same-hour-of-day means over the previous 14 persisted days. Effects (all multiplicative unless noted):

| Scenario | Model |
|---|---|
| Road closure | Capacity −pct% ⇒ demand/capacity factor 1/(1−red); 40% of displaced demand redistributes to roads sharing endpoints |
| Traffic surge | Demand × (1+pct) in zone |
| Heavy rainfall | Speed × (1−min(45%, rain×1.8%)); congestion × (1+rain×2%); flood indicator from cumulative rain × low-lying factor; transit delay + |
| Transit expansion | Road demand −min(30%, freq%×0.35) on served corridors; delay −min(35%, freq%×0.5) |
| Energy surge | Demand × (1+pct); renewables held at baseline |
| Combined crisis | Closure + rain + surge + energy composed (interactions compound) |

Congestion′ = clamp(baseline × factor^1.5) (BPR-inspired); speed′ = speed × (cong′/cong)^−0.45; AQI′ = AQI × (0.62 + 0.38 × traffic-share) with rain washout. Uncertainty band ≈ ±(8% + 1.2% × hour) around AQI, widening with horizon. Every run stores inputs, baselines, model version and per-hour results (`simulation_scenarios`/`simulation_results`).

## Anomaly detection (`backend/analytics/anomalies.py`)

For each series, expected = same-hour-of-day history; flag when |z| ≥ 2.5 (severity: medium ≥2.5, high ≥3, critical ≥4). Offline sensors are reported separately as explicit events. A flag means “unusual vs its own baseline”, not “emergency”.

## What this is not

Not traffic microsimulation, not air-dispersion modelling, not hydraulic flood forecasting, not grid power-flow analysis. The value demonstrated is the *data + query + agent* pipeline over time-series storage — swap these toy-but-explicit models for domain engines behind the same APIs when real feeds exist.
