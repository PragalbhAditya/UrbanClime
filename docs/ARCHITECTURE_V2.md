# UrbanClime 2.0 — architecture

v2 keeps the v1 core (pipeline → physics → calibration → ML → validation) untouched and adds a decision-support
layer that reads only from that core. The rule that makes this safe: **new modules never produce temperatures of
their own; they derive everything from model runs, cached inputs and measured validation, and they inherit the run
ID and data mode of what they read.**

```
              free data sources (Planetary Computer, HRSL, GHSL, Open-Meteo, NASA POWER, IEM METAR)
                                              │  pipeline/  (cached GeoTIFF + sidecar with sha256)
                                              ▼
 config.yaml ─► core/ grid · config · io ─► model/ SEB · Ta · calibrate · whatif ─► data/runs/<mode>/<date>/
                                              │        ml/ residual                 ts.tif ta.tif manifest.json
                                              ▼
                        analysis/  (v2, read-only consumers of runs + cache)
        provenance · hvi · comfort · interventions (costs, water) · optimize · forecast · uncertainty
        errormap · assistant · actionplan
                                              │
                         app/  FastAPI /api/v1   (v1 routes in main.py, v2 routes in routes_v2.py)
                         jobs: in-process background threads with progress (place builds, optimiser
                               response tables, forecasts); results cached to data/runs/<mode>/…
                                              │  JSON + base64 array envelopes (int16 centi-°C, uint8, float32)
                                              ▼
                 frontend/  React · Leaflet canvas raster · 12 modules · dark/light theme · print-to-PDF reports
```

## Backend modules (v2)

| Module | Reads | Produces | Method (details in METHOD.md §11–18) |
|---|---|---|---|
| `analysis/provenance.py` | config, manifests, sidecars, scenes | provenance block on every response | data mode, sources + acquisition dates, AOI, grid, model version, processing time, run ID |
| `analysis/hvi.py` | Ts/Ta run, population, vulnerable, fractions, NDVI | per-cell and per-zone HVI, categories, dominant factor, rank stability | IPCC AR5 risk framing (hazard, exposure, sensitivity, adaptive capacity); percentile normalisation; configurable weights; Monte Carlo weight sensitivity |
| `analysis/comfort.py` | forcing, Ts, Ta, albedo, fractions | Tmrt, UTCI per cell/hour; PET for one point | Tmrt from modelled radiation (Di Napoli et al. 2020 formulation); UTCI and PET via pythermalcomfort; inputs outside the UTCI validity range → NaN, never extrapolated |
| `model/whatif.py` (extended) | as v1 | + green roof, depaving, greening; cost, maintenance, evapotranspiration water demand, population benefited | physics deltas as v1; ΔET from modelled ΔLE; costs from documented config assumptions |
| `analysis/optimize.py` | run, HVI, interventions | alternative portfolios under budget, water, area, count constraints | per-zone response tables from full-grid edited runs (exact for Ts, linear for Ta), then 0-1 integer programme (`scipy.optimize.milp`, HiGHS) |
| `analysis/forecast.py` | Open-Meteo forecast (+ past days for spin-up), METAR history | modelled heat-risk days, affected population, historical heat events | same physics on forecast forcing; LW↓ parameterised (Brutsaert 1975 + cloud term); UTCI stress categories (Bröde et al. 2012); IMD absolute heat-wave thresholds shown only as reference |
| `analysis/uncertainty.py` | calibration report, ML training ranges, scene valid masks, cached layers | per-cell Ts uncertainty, extrapolation flag, data-quality score | empirical held-out error per land-cover class mixed by fraction; DQ score from documented indicators |
| `validation/errormap.py` | held-out scenes, physics at overpass | per-cell residual map, residual histogram, by-class errors | re-runs the model at the scene's overpass time; cached |
| `analysis/assistant.py` | the endpoints above | answers with citations (run IDs, sources) | intent routing over computed facts; optional Claude API with the facts pack as the only evidence |
| `analysis/actionplan.py` | HVI, zones, interventions, optimiser, uncertainty | structured 14-section report for the whole area or one zone | composition only, no new numbers |

## Persistence

| What | Where | Why |
|---|---|---|
| Model runs, inputs | GeoTIFF + JSON sidecars under `data/` | already in place; reproducible from config + cache |
| Scenarios (named, renamable) | SQLite `data/scenarios.sqlite` | stdlib, single user, already in place |
| Validation uploads | `data/uploads/` + backup copy + metadata sidecar | immutable inputs |
| Optimiser response tables, forecasts, error maps | `.npz` / JSON under `data/runs/<mode>/derived/` keyed by run ID | recomputable caches |
| User settings (HVI weights, theme) | browser localStorage; server defaults in `config.yaml` | no accounts (TRD NFR-15) |

**PostGIS is not used.** The app is single-user and laptop-first (TRD §3), the grid is a regular raster, and every
query is a whole-array operation that numpy does faster than SQL. A city-scale multi-user deployment would move runs
to a tile server and scenarios to Postgres; nothing in the API contract would change.

## Map delivery

The grid is ≤ ~40 000 cells. Layers travel as compressed int16/uint8 arrays (≈ 50–150 kB gzipped per hour) and are
drawn on one canvas through the display index, which is lighter than tiles at this size and keeps the hour slider
local. Raw rasters are never sent to the browser; the Data Explorer downloads cached GeoTIFFs only on request.

## Frontend

```
src/
  App.tsx            shell: nav rail (12 modules), top bar (place, day, hour, data badge, run ID), theme
  backend/           Backend interface (ApiBackend, BrowserBackend) + v2.ts (v2 endpoints, API only)
  components/        MapView (canvas raster + drawing), Legend, Charts (SVG), States, ProvenanceChip, ...
  modules/           Overview, HeatAtlas, Vulnerability, Comfort, Forecast, CoolingPlanner, Optimizer,
                     ValidationLab, DataExplorer, Intelligence, Reports, Settings
  lib/               colours, formats, geo, csv, exports
```

v2 modules need the API server. In the in-browser demo (no server) they show what they need and how to start it
(`make serve`); they never fake results. The competition demo uses sample mode on the server, which works offline.

## Honesty rules enforced in code

1. `data_source` and a provenance block on every JSON response; synthetic results carry `synthetic: true` in reports.
2. No fallback from real to sample: missing real inputs → 503 naming the missing input.
3. Comfort indices are NaN where inputs are outside the UTCI validity range.
4. Costs and maintenance figures are config assumptions, returned with their `source` text.
5. Forecast heat-risk is labelled "UrbanClime model output — not an IMD warning".
6. The assistant can only quote numbers present in the facts it was given, each with its run ID.
