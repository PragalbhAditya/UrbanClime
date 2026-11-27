# UrbanClime: Technical Requirements Document (TRD)

Nov 27, 2026 · Pragalbh Aditya

> Verbatim copy of the TRD supplied with the build brief (tables converted to Markdown). Where the implementation
> deviates (for example the force-restore coefficient and the latent-heat closure), see `DECISIONS.md` and `METHOD.md`.

## 1. Overview

UrbanClime is a laptop-runnable web platform that models city heat at 100 m resolution, hour by hour, and lets planners test cooling interventions before spending money. This TRD defines what the system must do, how it is built, and how we know it works. Pilot city: Patna, Bihar. Problem statement: eYIC 2026, EYICPS#40 (Urban heat island and microclimate modelling).

### Goals
- Produce day and night maps of surface temperature (Ts) and 2 m air temperature (Ta) at 100 m for Patna.
- Rank grid zones and wards by heat and by exposed population.
- Predict the cooling from trees, parks, water bodies and cool roofs through a what-if simulator.
- Validate against Landsat, Patna airport records and low-cost logger data, and report the error openly.
- Run on a standard laptop with free data and tools only; total hardware and data cost under ₹5,000.

### Out of scope (v1)
- Real-time or forecast operation, mobile apps, user accounts, and street-canyon (below 100 m) modelling.
- Full 3D computational fluid dynamics or WRF-level atmospheric dynamics.
- Cities other than Patna, although the pipeline is parameterised by area of interest (AOI) so another city is a config change.

### Definitions

| Term | Meaning |
|---|---|
| UHI | Urban heat island: a city warmer than its rural surroundings |
| Ts | Land surface temperature, in °C |
| Ta | Air temperature at 2 m, in °C |
| SEB | Surface energy balance: net radiation = sensible + latent + ground heat flux |
| LST | Land surface temperature as observed by a satellite (Landsat) |
| AOI | Area of interest: the bounding polygon of the modelled city |
| Sample mode | A synthetic Patna-like city used to run the full app without Earth Engine credentials |

## 2. Functional requirements

The system has 24 functional requirements. P0 is required for the competition demo, P1 is needed for a credible pilot, P2 is a stretch goal.

| ID | Requirement | Priority | Acceptance criterion |
|---|---|---|---|
| FR-01 | Ingest Landsat 8/9 surface temperature and reflectance for the AOI via Earth Engine | P0 | Cloud-masked composite GeoTIFFs for at least 8 clear dates are cached in /data |
| FR-02 | Ingest Sentinel-2 (NDVI, NDWI, albedo proxy), ESA WorldCover, SRTM DEM | P0 | All layers resampled to the 100 m grid with a shared extent |
| FR-03 | Ingest ERA5-Land hourly weather (radiation, temperature, wind, humidity, pressure) | P0 | 24 h forcing series for any chosen date |
| FR-04 | Ingest building footprints and WorldPop population | P1 | Built fraction and population per cell, totals within 5% of source |
| FR-05 | Provide a sample-data mode that needs no credentials | P0 | Full app runs end to end offline; UI shows a visible "synthetic data" badge |
| FR-06 | Build a 100 m grid in EPSG:32645 over the configurable AOI | P0 | Grid and land-cover fractions per cell reproducible from config |
| FR-07 | Solve the surface energy balance per cell, hourly, for 24 h | P0 | Energy balance residual below 1 W/m² per step; diurnal cycle plausible (see section 10) |
| FR-08 | Calibrate model parameters per land-cover class against Landsat LST | P0 | Calibration run outputs parameters, loss curve and a fit report |
| FR-09 | Apply an ML correction to the physics residual | P1 | Spatial cross-validated RMSE lower than physics-only |
| FR-10 | Derive 2 m air temperature from Ts | P0 | Ta map for each hour; Ta range narrower than Ts range |
| FR-11 | Display temperature maps with an hour slider (0 to 23) and a Ts / Ta layer toggle | P0 | Slider updates the map in under 300 ms from cached arrays |
| FR-12 | Detect hotspots and rank zones by temperature | P0 | Ranked table of the top 20 zones with mean and peak °C |
| FR-13 | Compute exposure and a heat-risk score from temperature and population | P1 | Score documented, reproducible, shown per zone |
| FR-14 | What-if: draw a polygon and apply trees, park, water body or cool roof | P0 | Predicted delta map and mean and peak °C change returned in under 10 s for a 1 km² edit |
| FR-15 | What-if scenarios can be saved, listed and compared | P1 | Two scenarios shown side by side with a delta summary |
| FR-16 | Validation page showing RMSE, MAE and R² versus Landsat, airport and loggers | P0 | Metrics computed by code, never typed in |
| FR-17 | Upload logger CSV files and map them to locations | P1 | Malformed rows rejected with a line-level error message |
| FR-18 | Show uncertainty per output (error band or confidence note) | P1 | Every map legend states the validated error range |
| FR-19 | Export map as PNG and zone ranking as CSV | P1 | Files download with the date, hour and scenario in the file name |
| FR-20 | Support a rerunnable pipeline with one command per stage | P0 | make data, make model, make calibrate, make serve all work from a clean clone |
| FR-21 | Label real versus synthetic data in UI, API and README | P0 | No output is shown without a data-source tag |
| FR-22 | Provide an About page that states method, data sources and limits | P1 | Page lists every dataset with its resolution and date |
| FR-23 | Provide a heat-action summary for a chosen ward | P2 | One-page PDF with hotspots, exposed population and suggested interventions |
| FR-24 | Support a second city by changing the AOI config | P2 | Pipeline runs for a second AOI with no code change |

## 3. Non-functional requirements

The system must run on a 16 GB laptop with no GPU, cost under ₹5,000 in total, and report its accuracy honestly. Targets below are design goals; the accuracy targets are confirmed or revised after the first calibration (section 10).

| ID | Area | Requirement | Target |
|---|---|---|---|
| NFR-01 | Performance | Full 24 h model run for the Patna AOI | Under 5 min on a laptop CPU |
| NFR-02 | Performance | What-if re-run for a 1 km² edit | Under 10 s |
| NFR-03 | Performance | Map tile and slider response from cache | Under 300 ms |
| NFR-04 | Accuracy | Ts RMSE versus held-out Landsat scenes | Goal 2.5 °C or lower (physics + ML) |
| NFR-05 | Accuracy | Ta RMSE versus airport and logger records | Goal 1.5 °C or lower |
| NFR-06 | Accuracy | Ranking of hotspots stable under small parameter changes | Top-20 overlap of 80% or more |
| NFR-07 | Portability | Install and run on Windows, macOS, Linux | One README path per OS; Docker option |
| NFR-08 | Cost | Software and data | Free tools and data only; hardware under ₹5,000 |
| NFR-09 | Reproducibility | Same config and data produce the same outputs | Fixed random seeds; data versions logged |
| NFR-10 | Usability | Planner completes a what-if scenario without help | Within 3 minutes on first use |
| NFR-11 | Accessibility | Colour scales usable by colour-blind readers | Perceptually uniform, tested with a simulator |
| NFR-12 | Transparency | Every output states data source, date and uncertainty | 100% of views |
| NFR-13 | Maintainability | Test coverage on the physics and API code | 70% or more of lines |
| NFR-14 | Offline | Run after first data download with no internet | Yes, from cache and sample mode |
| NFR-15 | Privacy | No personal data stored; logger files hold only temperature, time and location | Yes |

## 4. System architecture

The system has five layers: free data sources, a Python pipeline that caches and models, a results store, a FastAPI service, and a React web app. Everything runs on one machine.

Data flows down from the sources through the pipeline into stored arrays, and the API serves those arrays to the browser. Calibration reads the cached Landsat scenes and the ground-truth data, then feeds fitted parameters back into the physics model. A what-if request goes from the web app to the API, which re-runs only the edited cells through the physics and ML steps.

### Technology stack

| Layer | Choice | Why |
|---|---|---|
| Language and numerics | Python 3.11, numpy, scipy, xarray | Vectorised grid maths, no GPU needed |
| Geospatial | rasterio, geopandas, earthengine-api | Read and write Cloud-Optimised GeoTIFFs; Earth Engine access |
| ML | LightGBM, scikit-learn, SHAP | Small data, fast, explainable |
| API | FastAPI, Pydantic, Uvicorn | Typed requests, OpenAPI docs for free |
| Storage | Cloud-Optimised GeoTIFF, NumPy / Zarr arrays, SQLite | File-based, no database server |
| Frontend | React, Vite, Tailwind, Leaflet | Fast build, canvas raster layers, familiar stack |
| Tooling | Make, Docker Compose, GitHub Actions, pytest, Vitest, Playwright | One command per stage; repeatable tests |

### Repository layout

```
urbanclime/
  backend/
    app/            FastAPI routes, schemas
    model/          energy balance, forcing, air-temperature kernel
    ml/             features, training, cross-validation
    pipeline/       Earth Engine export, preprocessing, sample data
    validation/     metrics, logger import
    tests/
  frontend/
    src/            views, components, api client
  data/             cache (git-ignored), sample data
  notebooks/        calibration and exploration
  docs/             TRD.md, METHOD.md, DECISIONS.md
  config.yaml  Makefile  docker-compose.yml  .env.example
```

## 5. Data requirements

All inputs are free. Everything is resampled to one 100 m grid in EPSG:32645 (WGS 84 / UTM zone 45N), which also matches the native resolution of the Landsat thermal band. Resolutions below are approximate and must be confirmed against each dataset's catalogue page during build.

| Dataset | Provides | Native resolution | Used for |
|---|---|---|---|
| Landsat 8/9 Collection 2 Level 2 | Surface temperature (ST_B10), surface reflectance | 100 m thermal, 30 m optical | Calibration target, albedo, emissivity |
| Sentinel-2 Level 2A | NDVI, NDWI, albedo proxy | 10 to 20 m | Vegetation and water fractions |
| ESA WorldCover | Land-cover classes | 10 m | Class-based parameters, roughness |
| SRTM DEM | Elevation | 30 m | Elevation feature, river-side effects |
| ERA5-Land hourly | Radiation, air temperature, wind, humidity, pressure | About 9 km | Model forcing |
| Google Open Buildings or OSM | Building footprints | Vector | Built fraction, height proxy |
| WorldPop | Population counts | About 100 m | Exposure and risk score |
| Patna airport records | Hourly Ta, wind, humidity | Point | Validation |
| Low-cost loggers | Ta at chosen sites | Point | Validation, night-time check |

### Preprocessing rules
1. Mask cloud, shadow and water-glint pixels using the QA bands; keep only scenes with at least 70% valid AOI pixels.
2. Convert Landsat ST_B10 to °C with the published scale and offset; do not hard-code them, read them from the band metadata.
3. Aggregate fine layers (10 to 30 m) to 100 m by area-weighted mean for continuous variables and by class fractions for land cover.
4. Downscale ERA5-Land to the AOI by bilinear interpolation, then apply a lapse-rate correction using the DEM.
5. Store every layer as a Cloud-Optimised GeoTIFF with a sidecar JSON for source, date, version and processing parameters.

### Caching and sample mode
- Earth Engine exports run once per AOI and date set; later runs read /data only. A cache key is the hash of the AOI, dates and dataset versions.
- Earth Engine needs the developer's own sign-in and project ID. It cannot be run without them, so a sample mode generates a synthetic Patna-like city (a river along one edge, a dense core, parks, peri-urban fields) with plausible weather. The UI and API tag all sample outputs as synthetic.
- Real validation data (airport records, loggers) is never fabricated. If it is missing, the validation page says so.

## 6. Physics model specification

The model solves a bulk surface energy balance independently for every 100 m cell every hour, forced by ERA5-Land weather. It is deliberately simple so it runs on a laptop and every term can be explained to a planner.

### Energy balance

R_n = (1 − α)·SW↓ + ε·LW↓ − ε·σ·Ts⁴ = H + LE + G

### Flux closures

H = ρ·c_p·(Ts − Ta)/r_a,  r_a = ln²((z − d)/z₀) / (κ²·u)

LE = EF·(R_n − G),  EF = f(NDVI, NDWI, land cover)

G = ΔQ_S from a force-restore scheme: dTs/dt = (2√π / I)·G − (2π/τ)·(Ts − T_deep)

Here α is albedo, ε emissivity, σ the Stefan-Boltzmann constant, ρ air density, cₚ the specific heat of air, rₐ aerodynamic resistance, z₀ roughness length, d displacement height, κ the von Kármán constant, u wind speed, I thermal inertia and τ one day.

### Parameters per land-cover class

| Parameter | Symbol | Source of first guess | Calibrated |
|---|---|---|---|
| Albedo | α | Landsat and Sentinel-2 reflectance | Yes, bounded |
| Emissivity | ε | Class table (urban, vegetation, water, bare soil) | Yes, bounded |
| Roughness length | z₀ | Class table and building density | Yes, bounded |
| Thermal inertia | I | Class table | Yes, bounded |
| Evaporative fraction | EF | NDVI and NDWI relation | Slope and offset calibrated |
| Deep-soil temperature | T_deep | ERA5-Land soil temperature | No |

**Forcing.** For each date: SW↓ and LW↓ (downwelling shortwave and longwave), Ta, wind speed, humidity and pressure from ERA5-Land, at hourly steps, interpolated to the grid with the DEM lapse-rate correction.

**Integration.** Time step of 1 hour with sub-stepping (10 minutes) for stability; spin-up of 48 h before the output day so the ground heat store is not at its initial value. Each cell is independent in the first version, so the solve is vectorised over the whole grid in numpy.

**Air temperature.** Ta at 2 m is not equal to Ts. It is derived from the cell's sensible heat flux and a horizontal mixing kernel (a Gaussian smoothing with width set by wind speed and stability), so a hot cell warms its neighbours downwind. Kernel width is calibrated against airport and logger Ta.

### Calibration
1. Select clear-sky Landsat scenes (about 10:30 local time) and run the model for the same date and hour.
2. Minimise the mean squared error between model Ts and Landsat Ts, using a bounded optimiser (L-BFGS-B or differential evolution) over the class parameters.
3. Fit on a subset of dates and hold out the remaining dates for testing; report both.
4. Night-time Ts cannot be calibrated from Landsat, so night values come from the model and are validated only against loggers and airport Ta. The UI must say so.

**What-if mechanics.** An intervention changes the cell's class fractions or its parameters: trees raise EF and z₀ and add shade (lower the effective shortwave), a park does the same at larger scale, a water body sets a water class, a cool roof raises α. The solver re-runs the edited cells plus a buffer for the Ta kernel, not the whole city.

## 7. ML correction specification

A gradient-boosting model learns the residual the physics misses (Landsat Ts minus physics Ts) and adds it back. The physics model stays the backbone, so the system still behaves sensibly where there is little training data.

### Target and features
- Target: residual = Landsat Ts − physics Ts, per cell and per scene.
- Features: NDVI, NDWI, built-up fraction, building density, building height proxy, distance to water, distance to nearest park, elevation, land-cover class, physics Ts, hour of observation, and day-level weather summaries (mean wind, humidity).

**Model.** LightGBM regressor with shallow trees and strong regularisation (small num_leaves, minimum samples per leaf set high, L2 penalty), since there are only a few scenes. Hyperparameters are chosen by nested cross-validation.

### Validation
1. Spatial k-fold cross-validation (blocks of about 2 km) so neighbouring cells never sit in train and test together.
2. Temporal hold-out: at least two whole scenes are never used in training.
3. Report RMSE, MAE and R² for physics-only versus physics plus ML. If ML does not beat physics-only on held-out scenes, the system ships physics-only and says so.

### Safeguards
- Clip the correction to ± 5 °C so a bad prediction cannot dominate.
- Report feature importance (SHAP values) on the About page for transparency.
- In what-if runs, the ML correction is recomputed from the edited features, so interventions can also change the correction. Where an edit moves a feature outside the training range, the UI shows a lower-confidence flag.
- The ML layer is trained on daytime scenes only. Night output uses the physics model with its calibrated parameters and is labelled as such.

## 8. API specification

A FastAPI service exposes JSON and binary endpoints under /api/v1. Grids are served as compressed arrays plus a small metadata header, so the browser can recolour without refetching. Every response carries a data_source field (real or synthetic) and a run_id.

| Method | Path | Purpose | Key parameters |
|---|---|---|---|
| GET | /grid | Grid definition: extent, CRS, cell size, land-cover fractions | none |
| GET | /temperature | Ts or Ta array for one hour | date, hour (0 to 23), variable (ts or ta), scenario_id (optional) |
| GET | /hotspots | Top zones by temperature | date, hour, n (default 20), scenario_id |
| GET | /risk | Heat-risk score per zone | date, hour, scenario_id |
| POST | /whatif | Run an intervention and return the delta | Body: GeoJSON polygon, type (trees, park, water, cool_roof), intensity, date |
| GET | /scenarios | List saved scenarios | none |
| GET | /scenarios/{id} | One scenario with its delta summary | none |
| GET | /validation | RMSE, MAE, R² versus Landsat, airport, loggers | source (optional) |
| POST | /loggers | Upload a logger CSV | Multipart file, lat, lon, logger_id |
| GET | /export/zones.csv | Zone ranking as CSV | date, hour, scenario_id |
| GET | /health | Liveness and data-mode check | none |

Example: what-if request

```json
{
  "date": "2026-05-20",
  "type": "trees",
  "intensity": 0.4,
  "polygon": {"type": "Polygon", "coordinates": [[[85.14, 25.60], [85.15, 25.60], [85.15, 25.61], [85.14, 25.61], [85.14, 25.60]]]}
}
```

The request body above shows the shape only; the coordinates and date are placeholders, not results. intensity is the added canopy or green fraction for the polygon, between 0 and 1.

**Response shape.** scenario_id, mean_delta_c, peak_delta_c, affected_cells, delta_ts and delta_ta arrays for the 24 hours, uncertainty_note, data_source.

**Errors.** All errors return JSON {code, message, detail}. 400 for a malformed polygon or unknown type, 404 for an unknown scenario or date with no data, 413 for a polygon larger than 25 km², 422 for a bad CSV with the first failing line number, 503 when Earth Engine data has not been downloaded and sample mode is off.

**Non-functional rules.** CORS limited to the front-end origin; request size limits; a 30 s server timeout on /whatif; OpenAPI docs at /docs generated from typed Pydantic models; semantic versioning in the path.

## 9. Frontend specification

A React + Vite + Tailwind single-page app with a Leaflet map. A planner should see where the heat is in one glance, and run a what-if in three clicks.

| View | Contents | Key interactions |
|---|---|---|
| Map | Ts / Ta layer, hour slider (0 to 23), date picker, legend with validated error range, data-source badge | Toggle layers, play the day, click a cell for its values and land-cover mix |
| Hotspots | Ranked table of the top 20 zones with mean and peak °C, exposed population, risk score | Click a row to fly to the zone; export CSV |
| What-if | Drawing tools (polygon), intervention picker, intensity slider, before / after / delta map toggle, scenario list | Draw, run, save, compare two scenarios side by side |
| Validation | RMSE, MAE, R² versus Landsat, airport, loggers; scatter plot; per-hour error | Upload logger CSV; filter by source |
| About | Method summary, datasets with resolution and date, limits, SHAP feature importance | Read-only |

### UI rules
- A persistent badge shows Synthetic data or Real data, always visible on every view.
- Colour scales are perceptually uniform (for example, a sequential scale for temperature and a diverging scale for deltas), never red-green only.
- Every map legend states units (°C) and the validated error range for that layer.
- Night output carries a visible note: "Modelled, not satellite-observed."
- Loading, empty and error states exist for every view; no blank panels.
- The what-if result must name the assumption set used (which parameters the intervention changed).

### Technical constraints
- Hour slider updates from an array already in memory; no network call per tick.
- The grid is drawn as a canvas raster layer, not as thousands of DOM polygons.
- Responsive from 1280 px down to 768 px; the map is usable on a tablet. A phone layout is not a v1 goal.
- Keyboard access for sliders, tabs and tables; visible focus states; WCAG 2.1 AA colour contrast for text.
- Map export uses an offscreen canvas, so the PNG includes the legend, date, hour and the data-source badge.

## 10. Validation and testing plan

The model counts as validated only when held-out Landsat scenes, airport records and logger data agree with it within the stated error. Numbers reported in the pitch must come from this pipeline, never from estimates.

### Model validation

| Check | Data | Metric | Target |
|---|---|---|---|
| Ts versus satellite | Held-out Landsat scenes (never used in calibration) | RMSE, MAE, R², bias | RMSE 2.5 °C or lower |
| Ta versus station | Patna airport hourly records | RMSE, bias, diurnal range error | RMSE 1.5 °C or lower |
| Ta at street level | Low-cost loggers at 6 to 10 sites in different land covers | RMSE, rank correlation of sites | Rank correlation 0.7 or higher |
| Night cooling | Airport and loggers, 20:00 to 06:00 | Bias | Absolute bias 1.5 °C or lower |
| ML versus physics | Spatial and temporal hold-out | RMSE difference | ML ships only if it is lower |
| Intervention sanity | Literature ranges for cooling from trees, parks, water, cool roofs | Predicted delta inside the published range | Documented in METHOD.md |

The targets are design goals to be revised after first calibration. If they are missed, the UI shows the achieved error, and the pitch quotes the achieved error.

### Physics sanity tests (automated)
- Energy balance closes: |Rn − (H + LE + G)| below 1 W/m² at every step.
- At midday, a water cell is cooler than an asphalt cell under identical forcing.
- Raising albedo lowers daytime Ts, other inputs unchanged.
- Ts peaks in the early afternoon and reaches its minimum before sunrise.
- Doubling wind speed lowers Ts for a dry cell and does not raise it.

### Test levels

| Level | Scope | Tooling |
|---|---|---|
| Unit | Flux functions, kernels, preprocessing, grid maths | pytest |
| Integration | Pipeline from cached rasters to arrays; calibration reproduces known parameters from synthetic truth | pytest, sample mode |
| API | Every endpoint, error codes, schema validation | pytest + FastAPI test client |
| Frontend | Component tests; end-to-end flow for draw, run, compare | Vitest, Playwright |
| Performance | Full run and what-if timing against NFR-01 and NFR-02 | Benchmark script in CI |

**Ground truth collection.** Place 6 to 10 temperature loggers shielded from direct sun at standard height across at least four land-cover types (dense built-up, mid-rise, park, river edge) for at least two weeks that include clear-sky days. Record location, height and shielding in the logger CSV header.

## 11. Deployment, security and ops

UrbanClime ships as one repository that runs locally with a single command and as a Docker Compose stack for a demo server. No cloud service is needed after the first Earth Engine download.

| Environment | How it runs | Data |
|---|---|---|
| Local development | make serve (FastAPI on port 8000, Vite on port 5173) | Sample mode or cached real data |
| Demo | docker compose up with a built front end served by the API | Cached real data, read-only |
| Optional hosting | Any small VM or free-tier host running the Compose stack | Cached real data, read-only |

**Configuration.** One config.yaml holds the AOI polygon, grid size, date set and paths. Secrets (Earth Engine project ID) live in .env, which is git-ignored; .env.example is committed.

**Security**
- No user accounts or personal data in v1; logger uploads are validated and size-limited to 5 MB.
- Pydantic validation on every input; GeoJSON polygons checked for validity, area and the AOI bounds.
- Dependencies pinned in lock files; scheduled dependency audit in CI.
- The Earth Engine credential is never written to the repository, logs or container image.
- Read-only demo mode disables uploads and scenario writes.

**Operations**
- Structured logs with run_id; one log line per pipeline stage with timing.
- Each model run stores its config hash, data versions and git commit so any result can be reproduced.
- CI (GitHub Actions) runs lint, unit and API tests, and the sample-mode benchmark on every push.
- Backups: the /data cache and scenario store are rebuildable except logger uploads, which are copied to a separate folder.

## 12. Milestones and acceptance

The build runs ten weeks in eight overlapping phases, and nothing after week 5 starts until the model is calibrated. Reconcile this plan with the 10-week roadmap in the pitch document before submission.

Loggers go out in week 3 so that two clear-sky weeks of data exist by the time validation starts. Each gate is a pass or fail check, and a missed gate is reported rather than hidden.

### Definition of done for v1
- [ ] All P0 requirements in section 2 meet their acceptance criteria.
- [ ] make data, make model, make calibrate and make serve run from a clean clone.
- [ ] Validation page shows computed RMSE, MAE and R² for every available source.
- [ ] Every number quoted in the pitch traces to a run ID in the pipeline.
- [ ] README, METHOD.md and DECISIONS.md are current, and sample data is labelled as synthetic everywhere.

## 13. Risks, assumptions and open items

The biggest risks are too few clear Landsat scenes for Patna's hazy, monsoon-affected seasons, and accuracy claims that run ahead of the evidence.

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Few cloud-free or haze-free Landsat scenes | High | High | Use multi-year pre-monsoon scenes; accept scenes with at least 70% valid pixels; keep sample mode as a fallback for the demo |
| Earth Engine access or quota blocks data export | Medium | High | Run exports early; cache everything; document manual download steps |
| Landsat has no night passes, so night output is unvalidated by satellite | Certain | Medium | Validate night with loggers and airport data; label night output clearly |
| Physics model too simple at 100 m | Medium | Medium | ML residual layer; show uncertainty; keep claims at neighbourhood scale |
| ML overfits with few scenes | High | Medium | Spatial and temporal hold-outs; ship physics-only if ML does not win |
| Logger data thin or noisy | Medium | Medium | Standard shielding and height; two or more weeks; quality filters |
| What-if cooling numbers read as certain | Medium | High | Show ranges, cite published cooling ranges, state assumptions beside every result |
| Scope creep delays the demo | High | Medium | P0 items first; P2 items only after P0 acceptance |
| Synthetic outputs mistaken for real results | Medium | High | Persistent data-source badge, tagged API responses, README warning |

### Assumptions
- A usable set of Landsat 8/9 scenes exists for Patna, and the developer has an Earth Engine account with a project ID.
- Free-tier access to Earth Engine, ERA5-Land, and the listed datasets remains available for non-commercial use through the competition period.
- Hardware: a 16 GB laptop, no GPU, 20 GB free disk.
- The team can place and retrieve 6 to 10 loggers for two weeks. If not, validation uses airport data only and says so.

### Open items
- [ ] Confirm the Patna AOI polygon and the ward boundary source.
- [ ] Confirm the Earth Engine project ID and account access.
- [ ] Choose the logger model and the number of units to buy within the ₹5,000 budget.
- [ ] Obtain Patna airport weather records and check usage terms.
- [ ] Confirm the exact Landsat scene dates available for the calibration set.
- [ ] Check dataset resolutions and licences against each catalogue page before the pitch.
