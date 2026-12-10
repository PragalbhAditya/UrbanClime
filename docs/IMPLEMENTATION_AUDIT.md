# UrbanClime — implementation audit (v1 → v2)

Audit date: 2026-12-09. Commit audited: `6a083d8` (master). Method: every backend and frontend module was read; the
docs (README, TRD, METHOD, DECISIONS, API, RESULTS) were checked against the code rather than trusted; the test
suites were run (results in §6). "Works" below means *verified in code and by a passing test or a measured run*,
not "documented".

## 1. Summary

UrbanClime v1 is a scientifically careful, honest heat model with a thin product layer on top. The physics,
calibration, real-data pipeline and validation are stronger than most hackathon entries; the decision-support layer
the v2 brief asks for (vulnerability, comfort, optimisation, forecasting, reports, assistant) does not exist yet,
and the UI is a 5-tab light-theme prototype.

| Area | State |
|---|---|
| Real-data pipeline (no credentials) | **Works.** 16 real Landsat days, cached, run IDs, measured accuracy in RESULTS.md |
| Physics Ts / Ta, calibration, ML residual | **Works.** Energy closure < 0.1 W/m², nested spatial CV, ship rule |
| Validation (held-out Landsat, airport, loggers) | **Works**, but no error maps, residual distributions or per-hour Ts errors |
| What-if (trees, park, water, cool roof) | **Works** (exact Ts, linear Ta kernel, low/high range). No cost, water, green roofs, depaving |
| Hotspots and risk | **Partial.** 2-factor score (heat × √exposure). No HVI, adaptive capacity, sensitivity analysis |
| Thermal comfort (UTCI/PET) | **Missing.** No mean radiant temperature anywhere |
| Budget optimisation | **Missing** |
| Forecast / heat events | **Missing** (TRD v1 put forecasting out of scope) |
| Uncertainty | **Partial.** Legend strings from measured metrics; no per-cell uncertainty map or data-quality score |
| Provenance | **Partial.** `data_source` + `run_id` on every response; AOI, grid, model version, acquisition dates and processing time only in manifests |
| Reports / action plan | **Missing** (TRD FR-23, P2) |
| AI assistant | **Missing** |
| UI | **Works**, but light theme, 5 tabs; v2 asks for a 12-module GIS workspace |

## 2. Implemented and verified

### Data (backend/pipeline, backend/core)
- `pipeline/opendata.py` — credential-free real mode (default):
  - Landsat 8/9 C2 L2 from Microsoft Planetary Computer, `L2SP` only, QA_PIXEL cloud/shadow mask **and** ST_QA < 3 K,
    scale/offset read from each item's `raster:bands`, ≥ 70 % usable pixels, masked at 30 m then averaged to 100 m.
  - ESA WorldCover v200 class fractions, Copernicus DEM GLO-30, Microsoft building footprints (roof fraction),
    GHSL GHS-BUILT-H 2018 heights (90 % of built cells; roof-density proxy elsewhere), Meta HRSL population
    (general + under-5 + 60+, sum-preserving), ERA5-Land / ERA5 hourly via Open-Meteo, NASA POWER longwave,
    IEM METAR for Patna airport (VEPT).
  - HTTP helper retries 4× with back-off; Planetary Computer SAS tokens refreshed.
  - Every cached layer is a GeoTIFF with a JSON sidecar (source, dates, parameters). Cache key = hash of AOI + dataset
    IDs + settings.
- `pipeline/gee.py` — optional Earth Engine path (adds Sentinel-2 and Open Buildings heights).
- `pipeline/sample.py` — seeded synthetic Patna-like city and weather, labelled synthetic everywhere.
- `pipeline/place.py` — any map view ≤ 400 km², Patna parameters, physics only, labelled "not validated here".
- `core/grid.py` — 100 m grid in UTM (EPSG:32645 for Patna), display index for the 0.8° grid convergence.

### Model (backend/model, backend/ml)
- `seb.py`, `surface.py` — six-tile mosaic per cell; MOST stability with Beljaars gustiness; force-restore storage;
  semi-implicit 10-min steps, 48 h spin-up; radiometric cell Ts. `integrate(..., diagnostics=True)` exposes Rn, H, LE, G.
- `airtemp.py` — 2 m Ta = reference + log-profile coupled excess, downwind Gaussian kernel, fitted urban night term.
- `calibrate.py` — bounded MAP least squares, 32 parameters, priors, identifiability report, scene hold-out.
- `ml/` — LightGBM residual, nested spatial CV (2 km blocks), ship rule, TreeSHAP.
- `whatif.py` — edits only the polygon's cells; Ts exact, ΔTa via the linear kernel (tested equal to a full re-run);
  low/high assumption sets; literature ranges labelled by metric; low-confidence flags.
- `zones.py` — 1 km blocks or ward GeoJSON; `risk = 100·t·√p`.

### Validation (backend/validation)
- Held-out Landsat (4 of 16 days never fitted), Patna airport date-matched ±20 min, logger CSV upload with line-level
  errors; RMSE, MAE, R², bias, rank correlation; offset-removed spatial pattern metrics; `report.py` writes RESULTS.md.

### API (backend/app)
- FastAPI `/api/v1`: health, grid, temperature, hotspots, risk, whatif, scenarios (SQLite), validation, loggers,
  export CSV (formula-injection guard), about, place. Body limit on received bytes, polygon vertex cap, what-if
  semaphore + cooperative deadline, read-only mode.

### Frontend (frontend/src)
- React 19 + Vite 8 + Tailwind 4 + Leaflet 1.9, no router/state/chart libraries.
- `Backend` interface with two implementations: `ApiBackend` (FastAPI) and `BrowserBackend` (in-browser toy model).
- Canvas raster drawn through the display index; hour slider from in-memory arrays; PNG export with legend and
  badge; CSV export; logger upload with browser-side validation; synthetic badge on every view.

### Tooling
- `make setup/data/calibrate/model/serve/test/e2e/bench`, Dockerfile (sample pipeline baked in), CI (ruff, pytest
  with ≥ 70 % coverage gate, benchmark, tsc, Vitest, build, Playwright, weekly audit).

## 3. Partially implemented

| Item | What exists | What is missing |
|---|---|---|
| Provenance | `data_source`, `run_id` on every JSON; manifests hold config hash, data versions, git commit, created | AOI, grid resolution, model version, acquisition dates, processing time are not in responses |
| Uncertainty | Legend strings built only from measured metrics | Per-cell uncertainty map; data-quality score; extrapolation map |
| Risk / exposure | Population, vulnerable (under-5 + 60+ summed), 2-factor score | Hazard/exposure/sensitivity/adaptive-capacity split, weights, normalisation, sensitivity analysis, categories |
| Scenarios | Save/list/delete in SQLite; frontend keeps requests in localStorage | Rename, compare in API, export report; population benefited is computed only in the browser (Ts ≤ −0.5 °C) |
| Logger metadata | `# key=value` lines parsed (height, shield, any key) | Metadata is dropped when the upload is stored |
| Dataset integrity | Sidecars record source and creation time | No checksums; nothing detects a truncated or edited cache file |
| Validation views | Scatter, bias by hour (airport), per-class table | Error map, residual histogram, ablation table, time series |
| Wards | `zones.wards_geojson` hook | No open, current PMC ward GeoJSON found; aggregation falls back to 1 km blocks |

## 4. Missing

Heat Vulnerability Index; UTCI/PET thermal comfort; green roofs, depaving, greening interventions; cost, water and
maintenance estimates; budget optimiser; heat forecast and historical heat events; uncertainty and data-quality
maps; PDF reports and the Patna Heat Action plan; the assistant; a 12-module UI with dark theme; competition docs.

## 5. Problems found

1. **iCloud evicts the repository.** The repo lives on the iCloud-synced Desktop. On 2026-12-09, 370 of 375 files in
   `data/` (543 MB of model runs and caches) and 196 files in `.git` were cloud-only placeholders; `git push` stalled
   until they were downloaded. Any demo machine must keep the repo outside iCloud (e.g. `~/code/UrbanClime`).
2. **DECISIONS.md #8 was stale.** It said commits carry a Claude co-author trailer; those were removed from history
   on 2026-12-09 at the owner's request. Fixed.
3. **Vulnerable population is one layer** (under-5 + 60+ summed at download time). The v2 HVI wants them separately;
   HRSL serves them separately, so a re-download can split them. Until then the HVI uses the combined layer and says so.
4. **The 60+ vs 65+ mismatch.** METHOD.md §6 and the risk formula said "over-65"; HRSL's layer is 60+. Fixed in v2
   (DECISIONS 76).
5. **Absolute Ts accuracy misses the TRD goal** (held-out RMSE 3.49 °C evaluated, 3.53 °C served, vs ≤ 2.5 °C) and Ta
   misses its goal (1.67 vs ≤ 1.5 °C). This is documented honestly in RESULTS.md and stays visible in v2.
6. **No downward longwave in weather forecasts.** Open-Meteo's forecast API does not serve LW↓ the way the archive
   path gets it from NASA POWER. v2 uses Brutsaert + Crawford–Duchon and measures its error (DECISIONS 83).

Found while building v2:

7. **Train/serve skew in the ML layer.** The served maps scored 4.49 °C RMSE on the held-out scenes, against 3.51 °C
   in the training evaluation. Two causes: day-level features (hour, day-mean wind and humidity) that acted as day
   identifiers, and serving with composite instead of scene indices. Fixed: served 3.53 °C, evaluated 3.49 °C
   (DECISIONS 72–73). The Validation Lab's ablation table now shows both rows, so this cannot recur unseen.
8. **Array envelope NODATA bug.** Blank cells were encoded as −32767 instead of the −32768 marker, so clients decoded
   them as −327.67 °C. Fixed (DECISIONS 74).
9. **`/about` listed the Earth Engine catalogue in open-data mode.** Fixed (DECISIONS 75).
10. **Corrupt METAR spike.** One report of 49 °C (2018-06-16) would have been the station's record day. Upward
    single-report spikes are dropped from the history (DECISIONS 85).
11. **The 26-year METAR download was cut off mid-stream.** It is now fetched one year per request (DECISIONS 84).
12. **Optimiser metrics on real data.** Every plan reported "0 residents benefit" and a 0 % high-HVI share, because no cell's air cooled by 0.1 °C. Plans now also report surface beneficiaries, and the high-HVI share is weighted by person-°C (DECISIONS 91).
13. **Gaps against the brief found while writing the readiness report.** Scenario rename existed only in the API, the Heat Atlas had no vegetation, built-cover or population layers, and the action report covered only the whole city and lacked the population-exposure and vegetation/buildings sections. All three are now in the UI and covered by end-to-end tests (DECISIONS 92).

## 6. Tests

**Before v2.** The baseline was not recorded on its own. Most of `data/` was cloud-only in iCloud and had to be
downloaded first, and the first full run came after the provenance change: 63 backend tests passed, and the 40
frontend unit tests and the end-to-end test passed.

**After v2 (2026-12-10):**

| Check | Result |
|---|---|
| `ruff check .` | Clean |
| `pytest --cov` (backend) | **79 passed**, coverage 78 % (CI gate 70 %). Includes a missing real run (503, no synthetic fallback), a corrupted cache file and a failing download |
| Clean install | From an empty copy (no venv, node_modules or data): `make setup`, `make all`, backend tests, lint, frontend tests, typecheck and benchmark all pass, about 8 minutes |
| Module self-checks | `python -m analysis.<m>` for `assistant`, `comfort`, `forecast`, `hvi` and `optimize` pass (the others are covered by `test_v2.py`) |
| `model.benchmark` | What-if in 0.15 s (target 10 s) |
| `tsc --noEmit` | Clean |
| Vitest | **40 passed** |
| `vite build` | OK |
| Playwright e2e, in-browser demo | **1 passed** (sample mode, full flow through the new navigation) |
| Playwright e2e, server modules | **1 passed** locally against the sample-mode API: Overview, HVI, Comfort, Optimizer, Reports, Validation Lab, assistant (rules), Data Explorer. Skipped in CI. |
| `npm audit --audit-level=high` | 0 vulnerabilities |
| `pip-audit` | Not run locally: PyPI timed out and a fresh-environment resolution failed. CI runs it. |

**Real-mode runs:**
- Forecast job: done in 117 s, 3 forecast days.
- History job: done in 740 s, 4,032 station days from 2000-07-14 to 2026-12-08.
- `validation.report --mode real` regenerated RESULTS.md with the served-map, baseline and HVI sections.

## 7. Dependencies

Python 3.11 (uv-locked): fastapi, numpy, scipy (≥ 1.13, so `scipy.optimize.milp` is available for integer
programming), xarray, rasterio, geopandas, shapely, pyproj, lightgbm, scikit-learn, earthengine-api.
Frontend: react 19, leaflet 1.9, vite 8, tailwind 4, typescript 7, vitest 5, playwright.
v2 adds exactly one runtime dependency: **pythermalcomfort** (MIT; reference UTCI and PET implementations). The UTCI
operational procedure is a 210-term regression polynomial; re-typing it would risk silent errors.

## 8. Sample / real mode architecture (verified)

`config.yaml: mode` (env `URBANCLIME_MODE`) selects `data/cache/<mode>` and `data/runs/<mode>`. `core.config.data_source()`
returns `synthetic` for sample mode and `real` otherwise; every API response is tagged by `app.main.tag()`. Nothing
falls back from real to sample: a missing real run raises `NoData` → HTTP 503 with the command to run. v2 keeps this
rule and extends it to every new module (a module whose inputs are missing reports *which* input and returns 503,
never synthetic numbers).

## 9. State after v2

| Area | State |
|---|---|
| Provenance | **Works.** Every response carries a `provenance` block (AOI, grid, model version, git commit, config hash, sources, acquisition and processing times) |
| HVI | **Works.** Four components, user weights, quintile categories, 200-draw sensitivity (median Spearman 0.90 on real 2021-04-14), per-zone confidence and recommendation |
| Thermal comfort | **Works.** Tmrt, UTCI (map, classes, daily worst, hourly), PET at a point, sun and shade. Modelled, not measured |
| Interventions | **Works.** 7 types; water, residents benefiting and cost on every result. Costs are placeholders |
| Budget optimiser | **Works.** Exact MILP, four alternatives, caps, real zone polygons |
| Heat outlook and history | **Works** on real data. Not an IMD warning; history is measured |
| Validation Lab | **Works.** Served-map error map, baselines, ablation, by class, by day, histogram |
| Uncertainty and data quality | **Works**, as two separate maps |
| Assistant | **Works.** Claude when the server has Anthropic credentials (`ant auth login` or `ANTHROPIC_API_KEY`), grounded rule engine without them; citations verified |
| Reports | **Works.** 14-section action plan for the whole area or one zone, print or save as PDF, JSON download |
| UI | **Works.** 12 modules, dark and light, hash links, provenance on every panel |
| Still missing | Street-level logger validation (needs the field campaign), separate under-5 and older layers, ward boundaries, sourced unit costs |

