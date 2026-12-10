# Technical architecture

## Overview

```
┌──────────────────────── frontend (React 19 · Vite 8 · TypeScript · Tailwind 4 · Leaflet) ───────────────────────┐
│ 12 modules · hash routes (#/hvi) · canvas raster overlay · provenance on every panel · print-to-PDF reports      │
│ Backend interface ── ApiBackend (FastAPI)  │  BrowserBackend (in-browser synthetic demo, no server)              │
│ V2 client (server only): HVI, comfort, optimiser, forecast, validation lab, datasets, assistant, action plan     │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────────────────────┘
                                                │ JSON + base64 int16 array envelopes, /api/v1
┌───────────────────────────────────────────────▼──────────────── backend (Python 3.11 · FastAPI · uv) ────────────┐
│ app/        main.py (v1 routes, tag() + provenance on every response, errors, read-only mode)                    │
│             routes_v2.py (v2 modules, background jobs: optimizer | forecast | history)                           │
│ analysis/   hvi · comfort · optimize · forecast · uncertainty · provenance · assistant · actionplan              │
│ model/      seb (energy balance) · surface · forcing · airtemp · calibrate · run · whatif · zones · service       │
│ ml/         features · train (nested spatial CV, ship rule) · apply                                               │
│ validation/ metrics · airport · loggers · errormap (served-map scoring) · report (writes RESULTS.md)              │
│ pipeline/   opendata (no-login mirrors) · gee (optional Earth Engine) · sample (seeded synthetic city) · place    │
│ core/       config · grid · io (GeoTIFF + JSON sidecar + SHA-256) · paths · log                                  │
└───────────────────────────────────────────────┬──────────────────────────────────────────────────────────────────┘
                                                │
           data/cache/<mode>/<key>/  (static layers, scenes, forcing)    data/runs/<mode>/<date>/  (ts, ta, manifest)
```

## Key design decisions

- **Two modes, never mixed.** `URBANCLIME_MODE=sample|real` selects separate cache and run folders.
  - Every response carries `data_source`, `run_id` and a `provenance` block.
  - A missing real run returns HTTP 503 with the command to run, and the API never falls back to synthetic data.
- **Reproducible runs.**
  - The cache key is a hash of the AOI, dataset IDs and settings.
  - Each run manifest stores the config hash, data versions, git commit, parameters and timings.
  - Each cached layer has a JSON sidecar with its source, dates and SHA-256, which the Data Explorer can re-verify.
- **Fast enough for a laptop.**
  - A full 24 h run takes about 6 s for the Patna grid, about 36,000 cells.
  - A what-if re-runs only the edited cells (about 0.15 s).
  - The optimiser's response tables are computed once per day and hour as a background job (85 s on the real grid). After that, plans take 0.2–1.2 s.
- **Long work runs as background jobs.** `POST /jobs/{kind}` returns 202, and the UI polls `GET /jobs/{kind}` and shows the current step. Only one job of each kind runs at a time (409 when busy).
- **One frontend, two backends.** The UI talks to a `Backend` interface.
  - Without a server, an in-browser synthetic demo runs the Atlas, Planner (four measures) and basic validation, clearly labelled.
  - The v2 modules say they need the server rather than faking data.
- **Array transport.** Grids travel as base64 int16 envelopes with a NODATA marker, so a 24-hour map is a few hundred KB.
- **Map rendering.**
  - A canvas image overlay on Leaflet, repainted from in-memory arrays, so the hour slider makes no network calls.
  - The overlay blends with the base map (screen in dark mode, multiply in light), so streets stay readable.

## Security and robustness

- **Request limits.** Request-body limit counted on bytes received; polygon vertex and area caps; upload size limit; CSV formula-injection guard on exports.
- **Downloads.** A strict regex allow-list for layer names, so there is no path traversal.
- **What-if limits.** A semaphore and a cooperative deadline (504 after 30 s).
- **Read-only mode.** `URBANCLIME_READ_ONLY=1` turns off all writes for public demos.
- **Credentials.**
  - Earth Engine, when used, reads from `.env`, which is git-ignored and excluded from Docker.
  - The assistant's Anthropic credentials stay inside the SDK on the server. They are never logged, never returned and never in the browser.
  - The facts sent to the Anthropic API are aggregate model outputs.

## Testing and CI

| Layer | Tool | Count |
|---|---|---|
| Backend unit, physics, pipeline, API, v2 modules, failure cases | pytest (coverage gate 70 %, currently 78 %) | 79 tests |
| Module self-checks | `python -m analysis.<module>`: HVI ordering, UTCI/PET reference values, MILP knapsack, longwave and METAR spike filter, assistant grounding | 5 modules |
| Lint | ruff | clean |
| Frontend unit and API contract | Vitest (decodes real v1 API fixtures) | 40 tests |
| Types | `tsc --noEmit` | clean |
| End to end | Playwright, in-browser demo: load → Heat Atlas → slider → Cooling Planner → draw → run → save → export | 1 flow (CI) |
| End to end, server | Playwright against the API: Overview → HVI → Thermal Comfort → Budget Optimizer → Reports → Validation Lab → assistant → Data Explorer | 1 flow (local only) |
| Performance | `model.benchmark` | what-if 0.15 s (target 10 s) |
| Dependencies | pip-audit, npm audit (CI) | npm: 0 vulnerabilities |

CI (GitHub Actions) runs all of these on every push, except the server end-to-end flow, which needs a running API and is run locally.

## Deployment options

- **Laptop:** `make setup && make serve`. macOS, Linux and Windows are documented in the README.
- **Docker:** `docker compose up --build`. The sample pipeline is baked into the image, and credentials are never copied in.
- **Real data:** `make data calibrate model MODE=real`. This takes about 30 minutes once and then works offline.
- **Scaling to more cities:**
  - The "model this view" flow runs any area of 400 km² or less with Patna's parameters.
  - A new city would need its own calibration (Landsat scenes plus an airport) to be validated.
