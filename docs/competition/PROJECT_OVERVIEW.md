# UrbanClime — project overview

*eYIC 2026 · EYICPS#40 (Urban Heat Island and Microclimate Modelling) · pilot city: Patna, Bihar*

## In one sentence

UrbanClime is a laptop-runnable heat-intelligence platform for Patna. It models surface and air temperature on a 100 m grid, hour by hour, from free satellite, weather and population data. From those maps it shows:
- who is most vulnerable;
- where outdoor heat stress is dangerous;
- what the coming days look like;
- which cooling measures give the most benefit for a given budget.

Every number traces to a run ID, and every accuracy claim is measured on data the model never saw.

## What a planner can do with it

1. **See the heat.** Hourly surface temperature (Ts) and 2 m air temperature (Ta) maps at 100 m, with hotspots ranked by temperature or by heat × exposed population.
2. **See who is at risk.**
   - A Heat Vulnerability Index (HVI) built from hazard, exposure, sensitivity and lack of adaptive capacity, with adjustable weights.
   - A stability test showing how much the ranking moves when the weights or the inputs change.
3. **See what people feel.** UTCI and PET thermal comfort, in sun and in shade, with the number of residents in each heat-stress class.
4. **Look ahead.**
   - A model-generated heat-risk outlook from a public weather forecast (clearly **not** an IMD warning).
   - The measured Patna airport record since 2000.
5. **Test a measure.** Draw an area and apply one of seven interventions (trees, park, water body, cool roofs, green roofs, depaving, greening bare land). Each result shows:
   - the cooling in surface and air temperature, with a low–high range;
   - the residents who benefit;
   - the added water need;
   - the cost (placeholder unit costs, labelled as such).
6. **Spend a budget well.** An exact integer-programming optimiser returns four alternative plans for any budget: maximum cooling, equity first, cost-effective and water-wise.
7. **Check the evidence.** A Validation Lab scores the *served* maps against held-out Landsat scenes, compares them with simple baselines, and maps the error. Model uncertainty and data quality are shown on separate maps.
8. **Ask and share.**
   - A grounded assistant answers from the run's computed facts and cites run IDs.
   - A 14-section "Patna Heat Action Intelligence" report, for the whole city or one zone, prints to PDF.

## What makes it credible

- **Physics first.** A surface energy balance for six surface types per cell, calibrated to Landsat. A machine-learning layer corrects only what the physics misses, and it ships only if it beats physics on held-out scenes.
- **Honest accuracy.**
  - Held-out pattern error is about 1.6 °C, against 3.26 °C for a land-cover regression baseline.
  - Absolute daily error (3.5 °C) misses the 2.5 °C design target, and the app says so.
  - See [VALIDATION_RESULTS.md](VALIDATION_RESULTS.md).
- **No synthetic data presented as real.** Sample mode is labelled SYNTHETIC everywhere: badge, API field, exports and reports. Real mode never falls back to sample data.
- **Free and reproducible.** No paid data and no login needed for real mode. Every run stores its config hash, data versions and git commit.

## Status

All 12 modules work end to end in sample mode and on real Patna data. Tests: 79 backend, 40 frontend unit tests and two end-to-end flows (the in-browser demo in CI, and the server modules locally), all passing. What is not done, and why, is in [LIMITATIONS.md](LIMITATIONS.md) and [../COMPETITION_READINESS.md](../COMPETITION_READINESS.md).

## Documents in this pack

| File | Contents |
|---|---|
| [PROBLEM_STATEMENT.md](PROBLEM_STATEMENT.md) | Why urban heat in Patna needs a 100 m, hour-by-hour tool |
| [INNOVATION_AND_NOVELTY.md](INNOVATION_AND_NOVELTY.md) | What is new compared with typical heat-island maps |
| [SCIENTIFIC_METHODOLOGY.md](SCIENTIFIC_METHODOLOGY.md) | The model chain in two pages (full detail: [../METHOD.md](../METHOD.md)) |
| [TECHNICAL_ARCHITECTURE.md](TECHNICAL_ARCHITECTURE.md) | Software design, data flow, API, tests |
| [DATA_SOURCES.md](DATA_SOURCES.md) | Every dataset, its native resolution, date and licence |
| [VALIDATION_RESULTS.md](VALIDATION_RESULTS.md) | Measured accuracy with run IDs |
| [LIMITATIONS.md](LIMITATIONS.md) | What the model cannot do |
| [IMPACT_ASSESSMENT.md](IMPACT_ASSESSMENT.md) | What the outputs mean for Patna, from real-data runs |
| [DEMONSTRATION_SCRIPT.md](DEMONSTRATION_SCRIPT.md) | 3- and 5-minute demo scripts |
| [JUDGES_QA.md](JUDGES_QA.md) | Likely questions and evidence-based answers |
| [FUTURE_ROADMAP.md](FUTURE_ROADMAP.md) | What comes next |

## Team organization

The brief assumes 3–4 student developers. Responsibilities map onto the code as follows; fill in names.

| Role | Owns | Code |
|---|---|---|
| **1 — Geospatial and data engineering** ([name]) | Dataset integration, raster processing, data quality, boundaries, provenance and integrity | `backend/pipeline/`, `backend/core/`, `analysis/provenance.py`, `analysis/uncertainty.py` (data-quality half) |
| **2 — Scientific modelling and ML** ([name]) | Surface and air temperature, calibration, ML residual, thermal comfort, validation | `backend/model/`, `backend/ml/`, `backend/validation/`, `analysis/comfort.py`, `analysis/forecast.py` |
| **3 — Frontend and GIS experience** ([name]) | React app, maps, dashboards, visualisation, reports | `frontend/src/` (views, components, lib), `frontend/e2e/` |
| **4 — Integration and intelligence** ([name]) | Backend API, HVI, optimiser, assistant, tests, presentation | `backend/app/`, `analysis/hvi.py`, `analysis/optimize.py`, `analysis/assistant.py`, `analysis/actionplan.py`, `docs/competition/` |

- **Three-person team.** Role 4 joins role 2 (HVI, optimiser) or role 3 (API, assistant), by expertise.
- **Shared contracts.** [`../API.md`](../API.md) is the contract between backend and frontend.
  - The v1 endpoints have a frontend contract test: `make fixtures` writes real API responses, and Vitest decodes them.
  - The v2 endpoints are covered by `backend/tests/test_v2.py` and the end-to-end run.
- **Version control.**
  - One branch per feature; CI must be green before merging (ruff, pytest with a coverage gate, benchmark, tsc, Vitest, build, Playwright).
  - Decisions are logged in [`../DECISIONS.md`](../DECISIONS.md), and every accuracy number in the pitch comes from [`../RESULTS.md`](../RESULTS.md).
