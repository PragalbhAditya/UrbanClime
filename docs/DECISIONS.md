# Decisions log

Decisions made while building UrbanClime without stopping to ask, with the reason for each. Newest phase last.

## Phase 1 — scaffold and toolchain

1. **Repo layout follows TRD §4 verbatim.** `backend/` is the Python import root (`app/`, `model/`, `ml/`, `pipeline/`, `validation/`). `core/` was added for shared config, grid, raster IO and logging, so the model does not import the pipeline.
2. **Python 3.11 via `uv`.** The development Mac has 3.13/3.14 but no 3.11. `uv` downloads 3.11 itself and pins the dependencies in `backend/uv.lock`. Docker uses `python:3.11-slim`. `libomp` (Homebrew) is needed by LightGBM on macOS.
3. **No `shap` dependency.** LightGBM's `pred_contrib=True` returns TreeSHAP values directly.
4. **Frontend toolchain**: React 19, Vite 8, TypeScript 7, Tailwind 4 (`@tailwindcss/vite`), plain Leaflet 1.9.4 (2.0 is not stable), Vitest 5 and Playwright. There is no router, state library, chart library or ESLint; `tsc --noEmit` is the type check.
5. **Real-mode AOI** is `[85.00, 25.54, 85.26, 25.66]` (Danapur to Patna City, with the Ganga on the north edge and the airport VEPT inside). That gives about 260×134 cells of 100 m in EPSG:32645. *The user must confirm it* (TRD open item).
6. **Sample-mode grid**: 120×160 cells centred on Patna (85.14, 25.60). This is the same size as the frontend's in-browser demo, so the two synthetic modes look alike.
7. **Display index.** At 85°E the UTM grid is rotated about 0.8° against Web Mercator (grid convergence), which would misplace edge cells by up to about 180 m if the grid were drawn as an axis-aligned image. `/grid` therefore ships a cell-id index on a grid that is linear in EPSG:3857 and 2× oversampled. The browser draws through it, and clicks map to cells without proj4. The in-browser demo city is generated on an axis-aligned lat/lon grid, so it draws one pixel per cell.
8. **Commits use the user's own git identity, with no co-author trailer.** Earlier commits carried one; at the owner's request it was removed from history on 2026-12-09. A peer session suggested overriding the git identity; that was ignored.

## Phase 2 — data pipeline

9. **Downloads use `ee.data.computePixels` on the exact model grid**, with an affine transform and dimensions. There is no Google Drive step. The AOI stack is about 3 MB, far under the 48 MB request limit. Fine layers are aggregated with `reduceResolution(mean, maxPixels=1024)`, so values are area-weighted.
10. **Dataset IDs were verified against the EE catalogue (2026-11)** and live in `core/datasets.py`:
    - WorldPop now uses `GP/100m/R2025A/v1/pop` (the old `GP/100m/pop` is deprecated). The vulnerable share (under-5 + 65+) comes from the 2020 age/sex data, the only age/sex data in EE.
    - Buildings use Open Buildings 2.5D Temporal (India is covered) with a two-stage 0.5→4→100 m reduction.
    - Landsat is restricted to `PROCESSING_LEVEL == L2SP`, because ST bands are masked in L2SR scenes. Rows 042 and 043 from the same date are mosaicked.
    - ST_B10 and SR scale/offset are read from each image's metadata (`TEMPERATURE_MULT_BAND_ST_B10` etc.), as TRD §5 requires.
11. **The Landsat overpass is about 10:19 IST (04:49 UTC)**, measured from scene metadata. The briefs said about 10:30. Real mode uses each scene's actual acquisition time; sample mode uses 10:20.
12. **ERA5-Land radiation uses the de-accumulated `*_hourly` bands** (J/m² over (t−1 h, t]) ÷ 3600, so each value is a mean W/m² centred 30 min before its timestamp. Sample-mode weather is written in exactly the same table format and conventions, so the forcing code has a single path.
13. **Forcing comes from `getRegion` over the AOI plus a 0.15° buffer**, saved as a CSV per date. Interpolation to the grid happens locally (`model/forcing.py`).
14. **Population is made sum-preserving**: count → density (÷ pixel area) → area-weighted mean → × cell area. The result is then rescaled to the source AOI total and the % change is logged (FR-04 requires within 5%).
15. **Airport ground truth.** NOAA ISD is being retired in favour of GHCNh, so `pipeline/airport.py` reads three sources:
    - IEM METAR for VEPT (whole °C);
    - GHCNh station `INI0000VEPT` (pipe-separated yearly files);
    - any CSV with a timestamp and a temperature.
    Nothing is ever generated. The user must check the terms of each source.
16. **The synthetic city is placed over Patna's real location** so the map context is right, and it is labelled synthetic everywhere (badge, API field, sidecars, README). Its layout echoes Patna: the Ganga on the north edge, a linear old core on the south bank, a corridor, colonies, a garden, a maidan, parks, ponds and fallow fields. It is not Patna data.

## Phase 3 — physics model and calibration

17. **Tile (mosaic) surface model.** Each 100 m cell holds up to six surface tiles (roof, paved, tree, low vegetation, bare, water), and each tile is solved as an independent column. Cell Ts is the emissivity-weighted radiometric mean (Σfεσ Ts⁴), which is what a thermal satellite sees.
    - Per-class calibration and what-if edits ("change the mix") follow naturally.
    - Re-running edited cells only is *exact* for Ts.
18. **Force-restore coefficient corrected.** TRD §6 writes dTs/dt = (2√π/I)·G − …, which is dimensionally wrong. The code uses C_T = 2√π/(I·√τ) (Deardorff 1978; Noilhan & Planton 1989; 1/C_T is the effective heat capacity).
19. **Latent-heat closure.** Literal LE = EF·(Rn − G), with G as the prognostic storage term, combined with Rn = H + LE + G forces LE = EF/(1−EF)·H. That is a fixed Bowen ratio, so water could never evaporate while cooler than the air (the oasis effect), and night-time values blow up. The code uses LE = EF·(1 − c_G)·max(Rn, 0), where (1 − c_G)·Rn estimates the available energy with a fixed per-class G/Rn ratio. EF is still the calibrated evaporative fraction, with the NDVI slope/offset for low vegetation and an NDWI moisture slope for bare soil.
20. **Stability-corrected r_a.** The TRD gives the neutral form. The code runs 3 vectorised Monin–Obukhov iterations (Businger–Dyer/Paulson ψ, ζ ∈ [−2, 0.5]), and a unit test checks it reduces exactly to the TRD's neutral ln²(z/z₀)/(κ²u). Without the correction, midday dry ground runs 20–40 K too hot. Other choices:
    - z is taken as 10 m above each tile's displacement height.
    - z₀h = z₀m·e^(−kB⁻¹), with kB⁻¹ = 7 for urban and about 2 for natural surfaces.
    - The minimum wind speed is 0.5 m/s.
21. **Semi-implicit integration.** Linearised backward Euler with 10-min steps. Explicit Euler is unstable for low-inertia, high-conductance tiles (trees, grass) at 10 min. The closure diagnostic compares the fluxes at the new state against the storage flux recovered from the temperature tendency; the worst step is about 0.1 W/m² (test < 1).
22. **Shortwave within the hour is shaped by cos(zenith)**, conserving the hourly ERA5 energy, which keeps sunrise and sunset timing right. Longwave is the mid-hour mean, linearly interpolated. Times are UTC internally and IST for outputs.
23. **Water bodies restore to an evaporative equilibrium temperature**: the mean of air and wet-bulb temperature over the day (Stull 2011 wet bulb), not ERA5 soil temperature. Restoring water to soil temperature kept ponds at about 35–40 °C; pre-monsoon water LST is typically about 29–33 °C. Land tiles use ERA5-Land soil temperature level 3, as the TRD says.
24. **2 m air temperature.** The local excess is γ·Σ fᵢ·cᵢ·(Tsᵢ − Ta_ref), with the log-profile coupling cᵢ = ln(z/2)/ln(z/z₀h,ᵢ). It is then spread by a Gaussian kernel displaced one σ downwind, with σ = σ₀·√(u/2)·1.5 when stable. γ and σ₀ are fitted only against real Ta observations; in sample mode they stay at the defaults (1, 200 m). Ta is derived from physics Ts, not ML-corrected Ts.
25. **Calibration uses `scipy.optimize.least_squares` (bounded TRF) instead of L-BFGS-B**, with Gaussian priors.
    - It exploits the least-squares structure and converges in about 10 Jacobian evaluations.
    - The priors keep parameters that one daytime overpass cannot identify at their first guess, and the report says which ones were identified, using standard errors from (JᵀJ)⁻¹.
    - The Jacobian is a forward finite difference that re-runs only the perturbed class's columns, with all 32 perturbations batched into one integration. All scenes are stacked into one problem with block-diagonal forcing.
26. **What-if mechanics, in tile terms:**
    - Trees add canopy from paved, low vegetation and bare ground, and shade the remaining paving.
    - A park converts the non-tree, non-water area to 50 % trees + 50 % irrigated grass, which includes removing roofs.
    - Water converts land to open water.
    - Cool roofs raise roof albedo towards 0.65 and set emissivity to 0.90.
    - Each run also does low- and high-effect assumption sets for a range.
    - Ts changes are exact over the edited cells. ΔTa = K ⊛ ΔA over the edited box plus the kernel radius, which equals a full re-run (tested).
27. **Night-time warming is shown, not hidden**: new water stays warm at night. The server physics can therefore warm some hours. The browser demo's toy model is built so interventions never warm, which is what the frontend brief's test asks for, and DECISIONS notes the difference.
28. **"Minimum before sunrise" is tested as "minimum between 03:00 and sunrise + 45 min".** The surface keeps cooling until net radiation turns positive, a few tens of minutes after sunrise, so a strict "before sunrise" would be physically wrong.
29. **Known limitation: the night-time air UHI is weak** (about 0.2–1 K in sample mode). The model has no anthropogenic heat flux and no street-canyon radiative trapping, both deferred (TRD out-of-scope: street canyons). Night output is therefore modelled and labelled; validate it against loggers before quoting it.
30. **Sample-mode "satellite" scenes** are built from:
    - the physics run with hidden true parameters;
    - a structured error the physics cannot represent (canyon warming over tall dense roofs, river-breeze cooling within about 300 m of the Ganga), so the ML layer has a learnable signal;
    - white and correlated noise;
    - cloud masks.
    Calibration metrics on them are labelled "pipeline test", and the report compares the fitted parameters with the hidden truth.

## Phase 4 — ML correction and metrics

31. **The residual layer is LightGBM on LST − calibrated physics Ts**, using the TRD §7 features. The categorical feature is dominant land cover. Hyperparameters come from **nested spatial CV**: outer GroupKFold(5) and inner GroupKFold(3) over 2 km blocks, searching 8 configurations of num_leaves {7, 15}, min_data_in_leaf {200, 500} and L2 {1, 10}. Seeds are fixed and LightGBM runs deterministic.
32. **Ship rule.** The ML layer ships only if physics + ML (correction clipped to ±5 °C) beats physics-only on the **held-out scenes and** in spatial CV. Otherwise `ml_shipped: false` is recorded with the reason, and the UI says the output is physics-only. In sample mode it ships narrowly (holdout RMSE 0.80 → 0.76 °C on synthetic scenes). The top SHAP feature is distance to water, which correctly picks up the synthetic world's hidden river-breeze term.
33. **Applying a daytime-only model to a whole day.** The correction is computed from the features at the overpass time (≈10:20 IST) and scaled to other daylight hours by SW(h)/SW(overpass). It is zero at night, so night output is physics-only and labelled as such. This scaling is an assumption, shown in the UI.
34. **What-if recomputes the correction from the edited features.** If any feature falls outside the 1st–99th percentile range seen in training, the result carries a low-confidence flag.
35. **SHAP values come from LightGBM's built-in TreeSHAP** (`pred_contrib=True`); the mean |SHAP| per feature goes to the About page.
36. **The "hour of observation" feature is kept** because the TRD lists it, but every Landsat scene is near 10:20, so it carries almost no information. Its SHAP value shows this.
37. **Logger CSVs.**
    - Header: `logger_id,lat,lon,timestamp,temp_c`. Leading `# key=value` lines record height and shielding (TRD §10).
    - Timestamps without a timezone are taken as IST.
    - Bad lines are skipped and reported with their 1-based line number. A file with a bad header or no valid rows gets a 422 with the first failing line. Files over 5 MB are rejected.
    - Comparison uses each logger's hour-of-day means against model Ta at the nearest cell. It is date-matched when a model day exists for the logger dates; otherwise it is a labelled composite against the selected day.
38. **Airport validation** is date-matched hour by hour at the VEPT cell, and also reports bias by hour, night bias (20:00–06:00) and diurnal-range error. It is disabled in sample mode, because real airport records cannot validate a synthetic city and none are ever generated.

## Phase 5 — API

39. **Array envelope**: JSON `{shape, dtype, scale, nodata, data: base64}`. Temperatures are int16 centi-°C, compressed by gzip middleware. A request without `hour` returns all 24 hours, so the browser's hour slider never refetches (FR-11 / NFR-03). Every response carries `data_source` and `run_id`.
40. **Scenario storage is split.** The frontend keeps saved scenarios as *requests* in localStorage and recomputes them on load (the frontend brief asks for this, and it keeps working against read-only demo servers). The API also offers `/scenarios`, backed by SQLite (stdlib) when `save: true`, plus an in-memory LRU of recent results, so `scenario_id` works in `/temperature`, `/hotspots` and `/export`.
41. **Validation errors on `/whatif` map to 400.** The TRD wants 400 for a malformed polygon or unknown type, whereas FastAPI's default is 422. 422 is reserved for bad CSVs and carries the first failing line.
42. **Security hardening** (from an automated review):
    - The body limit is enforced on bytes actually received (a buffering ASGI middleware), not just `Content-Length`.
    - Polygons are capped at 2,000 vertices.
    - What-if jobs run under a semaphore (2 at once) with a cooperative solver deadline, so a timed-out job really stops.
    - Uploads keep only id, location, time and temperature (NFR-15).

## Phase 6 — frontend

43. **One `Backend` interface, two implementations.**
    - `BrowserBackend` is the in-browser synthetic city plus a toy diurnal model.
    - `ApiBackend` talks to FastAPI, which runs the calibrated physics.
    - `VITE_API_URL` picks the backend, and `/` means same origin (Docker).
    - The interface has a few more methods than the brief's three (`day`, `hotspots`, `uploadLoggers`, `about`), so no view ever branches on the mode.
44. **The browser toy model is deliberately not the physics model:**
    - Ts = Ta_ref + a·S(h − 1.5) + n·N(h), with class constants ordered so that every intervention's target surface is at or below its sources. "Never warms" therefore holds by construction, as the brief's test requires.
    - The server physics can show night warming over new water. The toy's assumptions text says so.
    - Toy what-if ranges are the same edit at 70 % and 130 % strength.
45. **Temperature colour scale: inferno** (perceptually uniform), trimmed at both ends. The brief says "light to dark, luminance rising with heat", and these two halves conflict. The code follows the measurable part (luminance rises monotonically with temperature, like thermal imagery), tested against Machado (2009) colour-vision-deficiency simulations for NFR-11. Flipping to dark = hot is one line (reverse `INFERNO`).
46. **Colour ranges are fixed per day and variable** (p1–p99 over all 24 h), so the slider never flickers. Night maps therefore look uniformly dark, which is by design. In the change view, |Δ| < 0.02 °C is transparent so the edit stands out over the base map.
47. **Base map.** CARTO raster tiles now need a (free) API key, so the app uses CARTO light when `VITE_CARTO_KEY` is set and otherwise falls back to OpenStreetMap tiles shown in greyscale. OSM attribution is shown either way.
48. **The date picker is a `<select>` of modelled days.** Only those days have model runs; a free calendar would mostly lead to "no data".
49. **The cell inspector lives in the side panel, not a Leaflet popup**: it is accessible and does not cover the map. A compact hour slider stays on the map in every tab.
50. **No chart library**: the scatter, bias-by-hour and SHAP charts are about 60 lines of SVG.
51. **The Playwright flow** runs on `vite preview` in browser mode by default. `E2E_BASE_URL` runs the same flow against a live API-mode app, and it passes against the sample-mode server.

## Phase 7 — polish

52. **The Docker frontend stage uses Node 26**, the version that generated `package-lock.json`. On Node 22 / npm 10, `npm ci` skipped Rolldown's glibc-only native binding (npm optional-dependency bug), and `vite build` failed inside the container.
53. **The image bakes in the sample pipeline at build time** (data → calibrate with 6 iterations → model), so `docker compose up` starts instantly. A second compose profile serves a cached real run read-only.
54. **CI** (GitHub Actions) runs ruff, pytest with coverage ≥ 70 % on `model/` and `app/` (locally 81.5 %), the NFR benchmark, typecheck, Vitest, build and Playwright. A weekly scheduled job runs `pip-audit` and `npm audit`.
55. **The literature ranges in the what-if panel** are taken from the verified abstracts and labelled by metric, because surface (LST) and air-temperature cooling differ several-fold. The cool-roof figure is 0.1–0.33 K of air per 0.1 roof albedo (Santamouris 2014); 0.3 K average / 0.9 K peak applies to city-wide albedo increases.
56. **The notebooks are optional** (`uv sync --extra notebooks`). They only read cached outputs, and they are not run in CI.
57. **CSV exports quote fields per RFC 4180 and guard against formula injection**, since ward names can come from user-supplied GeoJSON.

## Real data without credentials (after Phase 7)

58. **A credential-free real-data path** (`real_source: open`, now the default) fetches the same kinds of data from public mirrors. No personal data is sent, and everything is cached and reused offline. The Earth Engine path stays available (`real_source: gee`).

    | Input | Source |
    |---|---|
    | Landsat 8/9 C2 L2, WorldCover v200 and Copernicus DEM GLO-30 | Microsoft Planetary Computer (anonymous SAS tokens) |
    | Roof fraction | Microsoft Global ML Building Footprints |
    | Population plus under-5 and over-60 layers | Meta HRSL |
    | Air temperature, dewpoint and soil temperature | ERA5-Land via the Open-Meteo archive |
    | Shortwave, wind and pressure | ERA5 via the Open-Meteo archive |
    | Downward longwave | NASA POWER (hourly; POWER stamps the hour start, which is shifted to the hour end) |
    | Air-temperature validation | Patna airport METAR via IEM |

    WorldPop's server could not serve byte ranges and its India file is 1.8 GB, so HRSL is used instead.
59. **Landsat quality.** Scenes must be ≥ 70 % usable, where *usable* means clear in QA_PIXEL **and** ST_QA (per-pixel uncertainty) < 3 K. Masks are applied at 30 m before averaging to 100 m.
    - Hazy pre-monsoon days often fail the uncertainty test even when cloud-free; they are rejected rather than used.
    - 39 candidates (2021–2025, March–June) → 22 usable → the best 16 kept, one per date.
    - Scale and offset come from each item's `raster:bands` metadata.
60. **No building heights for India** in the Microsoft footprints (every height is −1). Heights now come from GHSL instead (decision 69).
61. **Moisture index NDMI**, (NIR − SWIR1)/(NIR + SWIR1) (Gao 1996), replaces NDWI in the evaporative fraction of low vegetation and bare soil. Diagnosis on real scenes: NDMI correlates with observed LST at r ≈ −0.70 to −0.74, against −0.3 to −0.5 for NDVI, and NDWI has the wrong sign. The first real calibration's residual correlated +0.5 with NDMI. NDMI and observed albedo were also added as ML features.
62. **Nocturnal urban air-temperature term.** At Patna airport, ERA5-Land T2m is about 2 °C too cool at night but only about 0.3 °C too cool by day: a city ERA5 does not contain. The air-temperature model gains + β·N(h)·F, where:
    - F = built-up fraction smoothed at 500 m;
    - N(h) = night weight from incoming shortwave.

    β is fitted jointly with the coupling γ and the mixing width σ₀ (bounded linear least squares per σ₀) on the **calibration days only**; the **held-out days** are the independent check. β = 0 wherever no real air-temperature data exist (sample mode). What-if edits change F, so the term follows built-up changes exactly.
63. **Airport matching fix.** Local IST hours fall at :30 UTC. Rounding METARs to whole UTC hours meant date-matched comparisons silently found no pairs; reports are now matched within ±20 min.
64. **Map overlay.** The heat layer was an opaque alpha overlay that hid the base map. It is now multiply-blended on Leaflet's overlay pane, so streets, labels and the river show through the colours. Blending on the image element itself had no effect, because each pane is its own stacking context.
65. **What-if deltas come from the physics only. The ML residual is held at its baseline in edited cells**, a deliberate departure from TRD §7 ("recompute the correction from the edited features"). On real data, the residual model learned observational correlations: in Patna, bright = dry = hot. Recomputing it made white cool roofs over fields *warm* by about 0.2 °C, and roughly tripled the apparent cooling from trees. It is still evaluated to flag edits that move features outside the conditions seen in calibration. The flag now names only the features *the edit* moved out of range, not cells that were already outside it.
66. **Cool roofs never lower emissivity**: roof ε becomes max(current, 0.90). Lowering ε made the edited surface keep heat at night (+0.02 °C). Real cool coatings are high-emissivity.
67. **Each day's observed water extent replaces the mapped water.** Each scene's water fraction is MNDWI > 0 at 30 m (Xu 2006), averaged to 100 m. Model days and calibration use it; other days use the pre-monsoon composite.
    - Receded water becomes bare sand. New water is taken from bare ground, then low vegetation.
    - Why: WorldCover's "permanent water" cells along the Ganga read 38–45 °C at 10:20 in pre-monsoon scenes, because the river shrinks and exposes sandbars. Calibration then dragged the water class to an implausible thermal inertia (about 2,400).
    - Water's inertia lower bound is now 6,000: even a 0.2 m mixed layer gives about 10⁴.
68. **Free-convection gustiness in rₐ** (Beljaars 1995; ECMWF IFS, the model behind ERA5). In unstable air the wind in rₐ becomes √(u² + (1.2·w*)²), w* = (g/T·⟨w′θ′⟩·zᵢ)^⅓, zᵢ = 1000 m.
    - Why: per-scene offsets tracked the ERA5 wind. Windy days came out too cold and calm days too hot, because plain MOST lets 10 m wind control the heat exchange of hot dry ground even when convection dominates.
    - Effect, recalibrated on the same 12 scenes: held-out RMSE 3.89 → 3.70 °C, bias −2.13 → −1.69 °C, train RMSE 2.81 → 2.54 °C. Roof and paved inertia fell back from the 2200 bound towards the literature (about 1300).
    - Off at night (no upward heat flux), so the stable branch is unchanged.
69. **Building heights from GHSL GHS-BUILT-H ANBH R2023A** (2018, 100 m, JRC open data, one 1000 km Mollweide tile for Patna). 90 % of built cells get a GHSL height; the rest keep the roof-density proxy.
    - Effect on the Landsat fit is neutral (held-out RMSE 3.70 → 3.69 °C; offset-removed pattern RMSE 1.88 → 1.95 °C). It is kept because it is measured, and roughness also drives the air-temperature coupling and what-if results, which Landsat cannot check.
70. **The urban night term's fade-out is fitted.** N(h) = max(0, 1 − SW↓/s), with s chosen from 300–1000 W m⁻² jointly with σ₀ on the calibration days. A fixed s = 300 W m⁻² switched the term off by about 07:30 and left the airport −1.7 °C too cool at 07h and −1.0 °C at 16h: city heat lingers after sunrise and builds before sunset.
71. **The 2.5 °C absolute-Ts target is not met, and no input we have fixes it.** After 68, most of the remaining error is one offset per day (−4.7 and −4.3 °C on 2023-05-06 and 2023-06-07). A leave-one-scene-out regression of the 16 daily offsets (measured before 68) on day-mean wind, humidity and the airport-minus-ERA5 temperature cuts their scatter only from 2.46 to 2.16 °C. Nudging the forcing to the airport was tried before and helped some days while hurting others (net 3.82 → 3.55 °C). We report the error rather than fit a per-day fudge; the offset-removed pattern error is the number that matters for hotspot ranking and what-ifs.
    - The literature priors score slightly better than calibrated physics on held-out absolute RMSE (3.65 vs 3.69 °C) by coincidence: the priors run 1.5 °C warm on the training days, which happens to cancel the two cold held-out days (held-out bias −0.23 vs −1.66 °C). On training days calibration cuts RMSE 3.63 → 2.61 °C, and on held-out days it cuts the pattern error 2.51 → 1.95 °C.
    - With 68–70 the ML residual layer now beats physics-only on the held-out scenes (3.51 vs 3.69 °C; 3.49 after decision 72) and in spatial CV, so under the TRD ship rule it is in use. It was not before (4.17 vs 3.89 °C).

## UrbanClime 2.0 (v2, 2026-12-09)

72. **The ML layer no longer sees the hour, the day's mean wind or the day's mean humidity.** v2's Validation Lab scored the maps the app actually *serves* against the held-out scenes, and they were much worse than the evaluation in training said: RMSE 4.49 against 3.51 °C. With a few dozen training days, the three day-level values act as day identifiers. The trees learned per-day offsets and applied them to unseen days, and serving at a slightly different overpass time moved them further. With only cell properties plus the physics answer, the served maps score 3.53 °C (pattern 1.60 °C) and the training evaluation 3.49 °C (pattern 1.59 °C). The ablation table shows both rows, so a future divergence is visible.
73. **The served surface uses the scene's own NDVI, NDWI and NDMI on clear pixels**, exactly as calibration and training did. Before, serving used the composite indices, which is a second train/serve mismatch.
74. **Array envelope NODATA bug fixed.** Values were clipped to ±32767 *after* blank cells had been set to the NODATA marker −32768, which turned blanks into −32767. Clients then decoded blank cells as real values (−327.67 °C at scale 0.01). Clipping now happens before the marker is set.
75. **`/about` lists the datasets actually used** (open-data mirrors or Earth Engine), not always the Earth Engine catalogue.
76. **"Older residents" is 60+ in the open HRSL data and 65+ in WorldPop.** The risk formula, METHOD and config all said 65+, but the default open mode uses HRSL's 60+ layer.
77. **HVI uses percentile ranks, not min–max scaling.** Ranks are unit-free and one extreme cell cannot compress everyone else. Categories are quintiles, so they are relative to the area and day, and the API says so. Access to cooling, income, housing and health are listed as excluded instead of approximated, because no reliable 100 m open data exists for Patna.
78. **HVI hazard noise equals the measured error.** The Monte Carlo perturbs Ts by the held-out pattern RMSE and Ta by the airport RMSE, so stability reflects how wrong the model actually is, not a guessed spread.
79. **UTCI and PET come from `pythermalcomfort`, the only new runtime dependency.** The UTCI operational procedure is a 210-term polynomial, and re-typing it risks silent errors. Cells outside UTCI's validity range are left blank, never extrapolated.
80. **The optimiser is an exact integer programme, not a heuristic.** Surface columns are independent and the air-temperature step is linear. So a zone's population-weighted benefit is additive, and one adjoint convolution per hour scores every zone exactly. HiGHS (`scipy.optimize.milp`, already installed) returns all four plans in about 0.2–1.2 s on the sample grid (₹5–20 crore budgets).
81. **Unit costs are labelled placeholders.** No sourced Patna schedule of rates was available. Inventing "realistic" costs would break the no-fabrication rule, so `config.yaml` carries illustrative values with `cost_source` saying so, and every cost the app shows repeats it.
82. **The outlook runs physics only.** The ML layer learned Landsat-day residuals and has no basis on forecast weather. The outlook is labelled model output, not an IMD warning, and it only compares modelled maxima with IMD's absolute plains thresholds.
83. **Forecast longwave is parameterised** (Brutsaert clear sky with the Crawford–Duchon cloud term), because Open-Meteo's forecast API has no downward longwave. Its error against NASA POWER on the cached days is measured, not assumed.
84. **Station history is downloaded one year per request.** A single 2000–2026 request to the Iowa Environmental Mesonet was cut off mid-stream twice (about 7 MB received). Yearly requests finish in about 12 minutes.
85. **Corrupt METAR spikes are dropped from the history, but only upward ones.** A report more than 5 °C above the median of its ±90 min neighbours is removed. One such report put 49 °C on 2018-06-16 between 42 °C readings, and would have been the station record. Drops are kept because pre-monsoon squalls really do cool the air that fast. The airport *validation* data is untouched: its three such cases are all drops.
86. **Model uncertainty and data quality are separate maps.** Uncertainty is measured error, per land cover, by day; night is "not validated". Data quality is the share of clear Landsat scenes times optical coverage. Merging them into one score would hide which problem a place has.
87. **The assistant is grounded, not free-form.** It gets a JSON fact sheet built by the same functions as the pages. Every cited run ID is checked against the facts, and unknown IDs are shown as unverified. Without credentials, a rule-based engine answers each topic the question names (up to three). Claude is used whenever the Anthropic SDK's own credential chain finds something on the server (`ant auth login` profile, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`); checking only `ANTHROPIC_API_KEY` would silently ignore a signed-in profile. Credentials never pass through the browser.
88. **One frontend, two backends.** The 12-module UI keeps the v1 `Backend` interface: the browser-only synthetic demo still works with no server. v2 modules need the server and show a "needs the server" notice, rather than a fake panel, when it is absent.
89. **Dark theme by default, light from the sidebar switch.** The heat layer screen-blends in dark mode and multiply-blends in light mode, so streets stay visible in both. Colour scales: inferno for temperature, RdBu for change, viridis for indices, Okabe–Ito for categories and Bröde's class colours for UTCI.
90. **Reports print from the browser** (`window.print()` with a print stylesheet), not from a server PDF library. One less dependency, and the PDF matches what is on screen.
91. **Plans report surface beneficiaries too, and the high-HVI share is weighted by cooling.** On real data every plan showed "0 residents benefit", because no cell's air cooled by 0.1 °C. The fitted coupling is weak, and a cool-roof zone cools the surface by 2.1 °C but the air by only 0.04 °C. The optimiser agrees with an independent what-if on the same zone (632 vs 689 person-°C). The share of benefit in high-HVI cells was computed over those zero residents and read as 0 %. It is now the share of person-°C, the quantity the plans optimise.
92. **Three brief items closed in the UI, each with the smallest change.**
    - *Scenario rename* is an editable name in the saved list, stored in the browser like the rest of the saved scenario.
    - *Atlas context layers* (vegetation cover, built cover, residents) are computed in the browser from the land-cover fractions and population it already holds, so they need no new endpoint or download.
    - *Area reports* take a `zone_id`, so a zone (or a ward, once ward boundaries are configured) gets its own summary, population-exposure and vegetation/buildings sections. Free-drawn areas are not supported, because the HVI and its sensitivity analysis are aggregated by zone.
