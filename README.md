# UrbanClime — 100 m urban heat for Patna

eYIC 2026 · EYICPS#40 (Urban heat island and microclimate modelling) · pilot city: Patna, Bihar.

> ⚠️ **Sample mode is the default, and every number it produces is SYNTHETIC.** It runs on a generated,
> Patna-*like* city so the whole app works with no Earth Engine credentials. The UI badge, the API's
> `data_source` field and every export say so. **Never quote sample-mode numbers as results for Patna.**

UrbanClime models surface temperature (Ts) and 2 m air temperature (Ta) on a 100 m grid, hour by hour, and turns them into heat-action decisions:
- who is most vulnerable;
- where outdoor heat stress is dangerous;
- what the next days look like;
- which cooling measures to fund within a budget.

It validates against Landsat, Patna airport records and low-cost loggers, and reports the error openly. Everything runs on a laptop with free tools and data.

## The 12 modules (UrbanClime 2.0)

| Group | Module | What it answers |
|---|---|---|
| — | **Overview** | Today's briefing: hottest zones, residents under very strong or extreme heat stress, overlap with high vulnerability, measured accuracy |
| See the heat | **Heat Atlas** | Hourly surface and air temperature at 100 m, vegetation, built-cover and population layers, risk, hotspot ranking, CSV and PNG export |
| See the heat | **Heat Vulnerability** | HVI from hazard, exposure, sensitivity and lack of adaptive capacity, with adjustable weights, ranking stability and the main driver per zone |
| See the heat | **Thermal Comfort** | UTCI and PET (felt temperature), in sun and in shade, with residents per heat-stress class |
| See the heat | **Heat Forecast** | Model-generated outlook for the next days (**not an IMD warning**) and the measured airport record since 2000 |
| Plan cooling | **Cooling Planner** | Draw an area and test 7 measures, with cooling range, residents benefiting, added water and (placeholder) cost |
| Plan cooling | **Budget Optimizer** | The best set of measures for a budget: four alternative plans (max cooling, equity, cost-effective, water-wise) |
| Check the evidence | **Validation Lab** | Held-out accuracy of the maps the app serves, error map, baselines, ablation, uncertainty and data quality |
| Check the evidence | **Data Explorer** | Every source, cached layer (with integrity check and GeoTIFF download), run and logger upload |
| Ask and share | **AI Intelligence** | Questions answered from this run's computed facts, with cited run IDs |
| Ask and share | **Reports** | "Patna Heat Action Intelligence": a 14-section action plan for the whole area or one zone, to print or save as PDF |
| Ask and share | **Settings** | Theme, connection, assistant status, saved scenarios |

Every panel shows its provenance: run ID, data source, model version and processing time.
Most modules need the API server (`make serve`). The in-browser demo (`make demo`) runs simplified versions of Overview, Heat Atlas, Cooling Planner (four measures), Validation, Data Explorer and Settings. The rest say plainly that they need the server.

- Method (reusable in the pitch): [`docs/METHOD.md`](docs/METHOD.md)
- Decisions taken during the build: [`docs/DECISIONS.md`](docs/DECISIONS.md)
- Requirements: [`docs/TRD.md`](docs/TRD.md)
- API contract: [`docs/API.md`](docs/API.md)
- Measured accuracy (generated, with run IDs): [`docs/RESULTS.md`](docs/RESULTS.md)
- Audit and v2 status: [`docs/IMPLEMENTATION_AUDIT.md`](docs/IMPLEMENTATION_AUDIT.md) · competition pack: [`docs/competition/`](docs/competition/) · [`docs/COMPETITION_READINESS.md`](docs/COMPETITION_READINESS.md)
- Frontend notes: [`frontend/README.md`](frontend/README.md)

## Quick start — sample mode (no credentials, works offline after setup)

The stages are the same on every OS:

```
make setup        # backend deps (Python 3.11 via uv) + frontend deps (npm)
make data         # synthetic city, weather and synthetic "satellite" scenes        (~30 s)
make calibrate    # fit parameters to the scenes, train/evaluate the ML layer       (~4–5 min)
make model        # 24 h runs for each modelled day                                  (~12 s)
make serve        # API on http://localhost:8000 (docs at /docs), app on http://localhost:5173
```

`make serve` on a clean clone runs any missing stage first. `make demo` starts only the frontend, with a self-contained in-browser demo that needs no Python.

> **Keep the repo out of iCloud, Dropbox or OneDrive folders** (on a Mac, the Desktop and Documents folders are often iCloud-synced). iCloud evicted most of `data/` and `.git` to cloud-only placeholders on 2026-12-09, which stalled git and the app until they were downloaded. Use a local folder such as `~/code/UrbanClime` for a demo machine.
>
> If the repo must stay in a synced folder, keep the Python environment outside it: `export UV_PROJECT_ENVIRONMENT=$HOME/.cache/urbanclime-venv` before `make setup`.

### macOS

```bash
brew install uv libomp node      # uv downloads Python 3.11 itself; libomp is needed by LightGBM
make setup && make serve
```

### Linux (Ubuntu/Debian)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # or: pipx install uv
sudo apt-get install -y make libgomp1 nodejs npm    # Node.js 22.12+ is required by Vite 8
make setup && make serve
```

### Windows

Option A: use **WSL2** (Ubuntu) and follow the Linux steps. Option B: use **Docker Desktop** (below). Option C: run natively in PowerShell, without `make`:

```powershell
winget install astral-sh.uv OpenJS.NodeJS
cd backend;  uv sync
uv run python -m pipeline.data --mode sample
uv run python -m model.calibrate --mode sample
uv run python -m model.run --mode sample
uv run uvicorn app.main:app --port 8000          # keep this window open
cd ..\frontend; npm install; $env:VITE_API_URL="http://localhost:8000"; npm run dev
```

### Docker (any OS)

```bash
docker compose up --build        # → http://localhost:8000 (UI + API, sample mode baked into the image)
```

The image builds the frontend, installs the backend on `python:3.11-slim`, and runs the sample pipeline at build time. Credentials are never copied in: `.env` and `data/` are excluded.

## Real mode — real Patna data, no login needed

```bash
make data MODE=real        # ~7 min first time: public mirrors -> data/cache/real/ (cached, then works offline)
make calibrate MODE=real   # ~20 min: fit to 12 Landsat days, check on 4 held-out days, fit air temperature to the airport
make model MODE=real       # ~70 s: 24 h maps for the 16 real clear-sky days
make serve MODE=real       # app with the "Real data" badge
cd backend && uv run python -m validation.report --mode real   # writes docs/RESULTS.md (computed, with run IDs)
```

The default real-mode source (`real_source: open` in `config.yaml`) needs **no account**:

| Data | Source |
|---|---|
| Landsat 8/9 C2 L2, ESA WorldCover and Copernicus DEM | Microsoft Planetary Computer |
| Buildings | Microsoft building footprints |
| Building heights | GHSL GHS-BUILT-H 2018 (JRC) |
| Population, under-5 and 60+ | Meta HRSL |
| Weather | ERA5-Land / ERA5 via Open-Meteo, plus NASA POWER longwave |
| Air-temperature validation | Patna airport METAR via Iowa Environmental Mesonet |

Measured accuracy is in [`docs/RESULTS.md`](docs/RESULTS.md), on 4 held-out Landsat days never used for fitting:
- the maps the app serves get the *pattern* of surface heat right to about ±1.6 °C (pattern RMSE 1.60 °C).
  - That beats a land-cover regression (3.26 °C) and a uniform map (3.62 °C).
  - The absolute daily level can be off by several °C because of weather-input errors: RMSE 3.53 °C against a target of 2.5 °C, not met.
- 2 m air temperature is within ±1.7 °C of the airport on held-out days (target 1.5 °C, not met).

### Forecast and station history (real mode, needs internet)

Start these from the Heat Forecast module, or call the API directly:
- `POST /api/v1/jobs/forecast`, about 2 minutes: an Open-Meteo forecast for the AOI, run through the calibrated physics.
- `POST /api/v1/jobs/history`, about 12 minutes once: the Patna airport METAR record since 2000, from the Iowa Environmental Mesonet.

The outlook is model output, **not an official IMD warning**.

### AI assistant (optional)

The AI Intelligence module works offline with a rule-based engine. To let it answer with Claude, give the **server** Anthropic credentials:

```bash
ant auth login        # or: export ANTHROPIC_API_KEY=...  (in the shell that runs `make serve`)
```

- Only the run's computed facts are sent to the Anthropic API: aggregate model outputs, no personal data.
- Credentials are never entered in, or sent to, the browser.
- `URBANCLIME_ASSISTANT=rules` forces the offline engine.

### Any place on the map

In the app (API mode), pan and zoom to any area and press **Model this view**. The server downloads the same open
data for the box on screen (≤ 400 km², ~3–10 min the first time, instant after), runs the model with Patna's
calibrated parameters and switches the app to it; **Back to Patna** returns. Results there are physics-only and not
validated (no local calibration, ML layer or airport check). Population is Meta HRSL, which does not cover every country.

### Optional: Earth Engine as the source instead

Set `real_source: gee` in `config.yaml`, then:

1. **Earth Engine access.** Create a Google Cloud project and enable the Earth Engine API. Register the project for **noncommercial** use at <https://console.cloud.google.com/earth-engine/configuration>; this must be re-verified every year. The default Community tier (150 EECU-hours a month) is far more than this pipeline needs.
2. `cp .env.example .env`, then set `EE_PROJECT=<your project id>`.
3. `cd backend && uv run earthengine authenticate`, once.
4. Check the area of interest, `aoi.bbox` in `config.yaml`. It defaults to Danapur → Patna City, with the Ganga on the north edge. Optionally set `zones.wards_geojson` to a ward-boundary file.
5. Preview, then download:
   - `cd backend && uv run python -m pipeline.data --mode real --dry-run` lists every request without downloading anything.
   - `make data MODE=real` downloads Landsat 8/9 scenes (pre-monsoon, at least 70 % clear), WorldCover, Open Buildings, Sentinel-2, SRTM, WorldPop and ERA5-Land onto the 100 m grid, cached in `data/cache/real/<key>/`.
6. Airport ground truth (real data, never generated):
   - `cd backend && uv run python -m pipeline.airport --source iem --start 2023-03-01 --end 2025-06-30` downloads METAR, whole °C.
   - `--source ghcnh` uses NOAA GHCNh instead, which is 0.1 °C for SYNOP reports.
   - Either way, check the data source's terms first.
7. `make calibrate MODE=real && make model MODE=real && make serve MODE=real`
8. Upload logger CSVs on the Validation tab, with the header `logger_id,lat,lon,timestamp,temp_c`. Leading `# height_m=2` and `# shield=…` lines record height and shielding.

ERA5-Land runs about 5–7 days behind real time; Landsat L2 runs a few days behind. Base map: set `VITE_CARTO_KEY` for CARTO light tiles; otherwise OpenStreetMap is shown in greyscale.

## What is real and what is synthetic

| Item | Sample mode / in-browser demo | Real mode |
|---|---|---|
| Land cover, buildings, population | Synthetic (seeded generator) | ESA WorldCover, Microsoft footprints (or Google Open Buildings), Meta HRSL (or WorldPop) |
| Weather forcing | Synthetic clear-sky days | ERA5-Land / ERA5 hourly (+ NASA POWER longwave) |
| "Satellite" LST for calibration | Synthetic: our own physics with hidden parameters, plus noise | Landsat 8/9 C2 L2 |
| Validation metrics | **Pipeline tests only**, labelled as such | Held-out Landsat, airport, loggers |
| Airport comparison | Disabled: real records cannot validate a synthetic city | Date-matched hourly vs VEPT (fitted on 12 days, checked on 4 held-out days) |
| Physics, calibration, ML, what-if code | Same code in both modes | Same code in both modes |
| In-browser demo (`make demo`) | Toy diurnal model, not the calibrated physics | n/a |

## Commands

| Command | Does |
|---|---|
| `make test` | backend pytest (with coverage) + frontend Vitest |
| `make typecheck` / `make lint` | `tsc --noEmit` / `ruff` |
| `make e2e` | Playwright: load → Heat Atlas → slider → Cooling Planner → draw → run what-if → save → rename → reload → export |
| `E2E_BASE_URL=http://localhost:5173 npx playwright test modules` (in `frontend/`, with `URBANCLIME_ASSISTANT=rules make serve` running) | Playwright through the server modules: Overview → HVI → Thermal Comfort → Budget Optimizer → Reports → Validation Lab → AI assistant → Data Explorer. Not in CI, which has no API server in the frontend job. |
| `make bench` | NFR-01 full-run and NFR-02 what-if timings |
| `make fixtures` | refresh the API responses the frontend contract test decodes |
| `make docker` | `docker compose up --build` |

Measured on the development laptop (Apple silicon):
- a full 24 h run at Patna-AOI size (36 432 cells) takes about 6.4 s, against a target of under 5 min;
- a 1 km² what-if takes about 0.13 s, against a target of under 10 s;
- the hour slider repaints in under 300 ms, with no network calls.

## Layout

```
backend/   core/ (config, grid, IO) · pipeline/ (Earth Engine, open data, sample city, airport) · model/ (SEB, forcing,
           air temp, calibration, what-if, zones) · ml/ (features, training, apply) · validation/ (metrics, loggers,
           airport, error map, RESULTS.md) · analysis/ (HVI, comfort, optimiser, forecast, uncertainty, provenance,
           assistant, action plan) · app/ (FastAPI v1 + v2 routes) · tests/
frontend/  React + Vite + TS + Tailwind + Leaflet · src/backend (Browser/Api backends, v2 client) · src/lib · src/views
           (one file per module) · e2e/
data/      generated cache, runs and uploads (git-ignored)
docs/      TRD.md · METHOD.md · DECISIONS.md · API.md · RESULTS.md · IMPLEMENTATION_AUDIT.md · competition/
notebooks/ optional exploration of the cached inputs and the calibration report
```

## What you still need to do

- Real mode already works without an account. Earth Engine is optional; it adds Open Buildings heights and Sentinel-2.
- Confirm the AOI and, if you want ward rankings, a ward-boundary source. PMC has 75 wards, and no open, current GeoJSON was found.
- Fetch the airport records and check their terms.
- Buy and place 6–10 shielded loggers across at least four land-cover types for at least two weeks with clear days, then upload them.
- Replace the placeholder unit costs in `config.yaml: interventions.unit_cost` with the municipal schedule of rates before quoting any budget figure.
- If you want Claude in the assistant, give the server credentials (see above).
- Reconcile the TRD milestones with the pitch's 10-week roadmap.
- Quote only numbers from the real-mode Validation page, with their run ID.
