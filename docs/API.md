# UrbanClime API contract

Base path: `/api/v1`. Interactive OpenAPI docs: `http://localhost:8000/docs`.

## Common rules

- **Every JSON response** carries `data_source` (`"synthetic"` or `"real"`) and `run_id`. Responses that refer to a model day or hour also carry `date` and `hour`.
- **Array envelope.** Grids are returned as `{"shape": [..], "dtype": "int16", "scale": 0.01, "nodata": -32768, "data": "<base64, little-endian>"}`.
  - Decode with `value = int16 * scale` (°C).
  - Arrays are in **model cell order**, row-major with row 0 at the north edge.
  - Fractions use `dtype: "uint8"` with `scale: 1/255`. Cell-id indexes use `dtype: "int32"` with `scale: 1`.
- **Errors** always return `{"code": str, "message": str, "detail": any}`.

| Status | When | `code` |
|---|---|---|
| 400 | malformed polygon, unknown intervention type, bad query value | `bad_request` |
| 403 | write attempted while `URBANCLIME_READ_ONLY=1` | `read_only` |
| 404 | unknown scenario id, or a date with no model run | `not_found` |
| 413 | polygon > 25 km², or upload > 5 MB | `too_large` |
| 422 | bad CSV (`detail.line` is the first failing line) | `bad_csv` |
| 503 | real mode with no downloaded data / no model run | `no_data` |
| 504 | what-if took longer than 30 s | `timeout` |

## Endpoints

### `GET /health`

Returns `{status: "ok", mode, data_source, run_id, read_only, ee_configured, version}`.

### `GET /grid`

```jsonc
{
  "data_source": "synthetic", "run_id": "…",
  "crs": "EPSG:32645", "cell_size_m": 100, "shape": [120, 160],
  "transform": [100, 0, x0, 0, -100, y_top],
  "bounds_wgs84": [lon_min, lat_min, lon_max, lat_max],
  "display": { "bounds": [[lat_s, lon_w], [lat_n, lon_e]], "width": W, "height": H,
               "index": <int32 envelope, shape [H, W]; -1 = outside grid> },
  "classes": ["roof", "paved", "tree", "lowveg", "bare", "water"],
  "fractions": <uint8 envelope, shape [6, ny, nx]>,
  "population": <float32 envelope, shape [ny, nx]>,
  "vulnerable": <float32 envelope, shape [ny, nx]>,
  "dates": [{"date": "2025-05-20", "label": "Hot clear day (synthetic weather)"}],
  "overpass_ist": "10:20",            // local clock time of the Landsat pass (also for non-IST places)
  "uncertainty": { "ts_day": "…", "ts_night": "…", "ta": "…" },
  "ml": { "shipped": false, "reason": "…" },
  "place_name": "Patna", "tz": "IST",  // local-time label for every hour in the API
  "place": null                        // or {id, name, bbox, crs, tz, overpass_local} while a map view is served
}
```

Population arrays use `dtype: "float32"` with `scale: 1`; `data` holds base64 float32 values.

### `POST /place` · `GET /place` · `DELETE /place` — model any map view

`POST {"bbox": [lon_min, lat_min, lon_max, lat_max], "name"?: "…"}` → `202` and starts one background build: the box
is shrunk around its centre to ≤ 400 km² (grown to ≥ 3 km a side), the open real-mode inputs are downloaded for it
(3 clearest warm-season Landsat days), and 24 h maps are run with **Patna's calibrated parameters, physics only, no ML,
not validated there**. When it finishes the API serves that place (every endpoint, kept across restarts); a place
already built switches instantly. `GET` → `{status: idle|running|done|error, step, message?, place?, active}`.
`DELETE` → back to the configured AOI. `409 busy` while a build runs, `400` for views outside 60° S–75° N,
`403` when read-only.

### `GET /temperature?date=YYYY-MM-DD&variable=ts|ta[&hour=0..23][&scenario_id=…]`

Returns `{data_source, run_id, date, variable, hours: [..], range: [min, max], array: <int16 envelope>}`.

- Without `hour`, `array` has shape `[24, ny, nx]`: the whole day in one request, so the slider never refetches.
- With `hour`, it has shape `[ny, nx]`.
- `range` holds the fixed colour range (p1–p99 over all 24 hours) for that date and variable.

### `GET /hotspots?date&hour[&n=20][&by=temperature|risk][&scenario_id]`

Returns `{data_source, run_id, date, hour, by, items: [ZoneRow]}`. Each `ZoneRow` is:

```jsonc
{ "rank": 1, "zone_id": "R03C07", "name": "Block R03-C07",
  "mean_ts": 41.2, "peak_ts": 44.0, "mean_ta": 38.1,
  "population": 41250, "vulnerable": 5400, "exposed": 46650, "risk": 87.3,
  "polygon": [[lon, lat], …], "center": [lat, lon] }
```

### `GET /risk?date&hour[&scenario_id]`

Returns the same rows for **all** zones, sorted by risk, plus a `formula` string.

### `POST /whatif`

Request body:

```json
{ "date": "2025-05-20", "type": "trees|park|water|cool_roof|green_roof|depave|greening", "intensity": 0.4,
  "polygon": {"type": "Polygon", "coordinates": [[[lon, lat], …]]},
  "save": false, "name": "optional label" }
```

Response:

```jsonc
{
  "data_source": "synthetic", "run_id": "…", "scenario_id": "sha-…", "date": "…", "type": "trees", "intensity": 0.4,
  "area_km2": 0.82, "affected_cells": 84, "runtime_ms": 640,
  "mean_delta_c": {"ts": -2.1, "ta": -0.6},     // edited cells, coverage-weighted, at the baseline's hottest hour
  "peak_delta_c": {"ts": -4.3, "ta": -1.1},     // most negative cell change at any hour
  "range_c": {"ts": [-2.7, -1.5], "ta": [-0.8, -0.4]},   // low/high-effect assumption sets
  "peak_hour": 14,
  "mean_by_hour": {"ts": [24 numbers], "ta": [24 numbers]},
  "window": {"row0": 30, "col0": 40, "nrows": 25, "ncols": 31},
  "delta_ts": <int16 envelope [24, nrows, ncols]>,
  "delta_ta": <int16 envelope [24, nrows, ncols]>,
  "assumptions": ["tree fraction +0.32 from paved/low vegetation/bare", "…"],
  "low_confidence": {"flag": false, "reasons": []},
  "uncertainty_note": "…",
  "literature_range": "Parks ~0.9 °C cooler air (Bowler et al. 2010) …",
  "water": {"added_et_litres_per_day": 41000, "range": [lo, hi], "note": "…"},
  "benefit": {"population_air_cooled": 5200, "range": [lo, hi], "vulnerable_air_cooled": 640, "person_degc": 812.4,
              "air_threshold_c": -0.1, "population_surface_cooled": 7000, "surface_threshold_c": …, "hour": 14, "note": "…"},
  "cost": {"available": true, "currency": "INR", "treated_m2": 26000, "capital": 1820000, "maintenance_per_year": 260000,
           "unit_capital": 70, "unit_maintenance": 10, "basis": "m² of added tree canopy", "source": "Illustrative placeholder …"},
  "maintenance": "Watering for 2-3 years, pruning, …"
}
```

`green_roof`, `depave` and `greening` need the server model; the in-browser demo serves the first four types only.
Unit costs come from `config.yaml: interventions.unit_cost` and are **placeholders** (the `source` field says so).

Delta is scenario − baseline, so negative means cooling. Outside the window the delta is 0.

### `GET /scenarios` · `GET /scenarios/{id}` · `DELETE /scenarios/{id}`

Saved scenarios (stored when `save: true`; SQLite). The list returns `{items: [{scenario_id, name, date, type, intensity, area_km2, mean_delta_c, created}]}`. `GET /scenarios/{id}` returns the full what-if response.

### `GET /validation[?source=landsat|airport|loggers][&date=…]`

```jsonc
{
  "data_source": "synthetic", "run_id": "…", "notice": "Sample mode: metrics only test the pipeline …",
  "landsat": { "available": true, "note": "…", "n_scenes": {"train": 6, "holdout": 2},
               "holdout": {"physics": Metrics, "physics_ml": Metrics}, "train": {"physics": Metrics},
               "scatter": [[obs, model], …], "by_class": {"paved": Metrics, …} },
  "airport": { "available": false, "note": "No airport records in data/ground/airport.csv …" },
  "loggers": { "available": false, "note": "…", "items": [LoggerResult] },
  "ml": { "shipped": true, "reason": "…", "cv": {"physics": Metrics, "physics_ml": Metrics} },
  "robustness": { "top20_overlap": 0.9 }
}
```

`Metrics` is `{n, rmse, mae, r2, bias}`, with bias = model − observed in °C.

### `POST /loggers` (multipart)

- Fields: `file` (CSV), plus optional `logger_id`, `lat`, `lon` and `date` (the model day to compare against).
- CSV header: `logger_id,lat,lon,timestamp,temp_c`. Leading `# key=value` lines (height, shield) are allowed. If the CSV omits the id, lat or lon columns, the form fields supply them.
- Response: `{data_source, run_id, accepted, rejected: [{line, error}], items: [LoggerResult], overall: Metrics, note}`.
- Each `LoggerResult` is `{logger_id, lat, lon, cell: [row, col], n, metrics: Metrics, by_hour: [{hour, obs, model, bias}]}`.
- A file with a bad header, or with no valid rows, returns 422 with the first failing line.

### `GET /export/zones.csv?date&hour[&scenario_id][&by]`

- CSV columns: `rank,zone_id,name,mean_ts_c,peak_ts_c,mean_ta_c,population,exposed_population,risk,date,hour,scenario,data_source`.
- File name: `urbanclime_zones_{date}_{HH}00_{scenario|baseline}_{data_source}.csv`.

### `GET /about`

Returns `{data_source, run_id, datasets: [{name, provides, resolution, date, version}], parameters, shap: [{feature, mean_abs}], limits: [..], risk_formula, method}`.


## v2 endpoints (UrbanClime 2.0)

Same base path, same error format, and every response is tagged by `tag()`. v2 adds a **`provenance`** block to
every JSON response:

```jsonc
"provenance": {"run_id": "…", "data_source": "real|synthetic", "synthetic": false, "data_mode": "open|gee|sample",
               "aoi": {"name": "Patna", "bbox": [lon0, lat0, lon1, lat1], "crs": "EPSG:32645"},
               "grid_m": 100, "resolution_note": "100 m model grid; inputs are resampled (native 10–100 m) …",
               "model": {"version": "2.0.0", "git_commit": "…", "config_hash": "…", "ml": "physics + ML residual …"},
               "processed": "…", "sources": [{"name": "…", "acquired": "…"}]}
```

Modules that need real inputs return `400 synthetic` or `503 no_data` with the missing input named, never
synthetic stand-ins.

### Background jobs: `POST /jobs/{kind}` · `GET /jobs/{kind}`

`kind` ∈ `optimizer | forecast | history`. One job of each kind at a time.

| Kind | Body | What it does | Typical time |
|---|---|---|---|
| `optimizer` | `{date?, hour = 14}` | Computes the per-cell response tables the optimiser needs, for one day and hour | ~1 min (sample grid) |
| `forecast` | none | Downloads the Open-Meteo forecast for the AOI and runs the calibrated physics for each day. Real data only | ~2 min |
| `history` | none | Downloads the Patna airport (VEPT) METAR record from 2000, one year per request. Real Patna only | ~12 min |

- `POST` returns `202 {kind, status: "running", step}`, `200 {status: "done"}` if the result already exists, or `409 busy`.
- `GET` returns `{kind, status: idle|running|done|error, step, message?, result?}`.
- Writes are refused when `URBANCLIME_READ_ONLY=1` (`403`).

### `GET /provenance[?date]`

Returns the provenance block for a day, plus `integrity_hint`.

### `GET /hvi?date[&hour][&hazard&exposure&sensitivity&adaptive]`

Heat Vulnerability Index. Weights are optional and non-negative; they are renormalised to sum to 1, and all zero gives `400`.
- **Maps** (envelopes): `hvi`, `category` (0–4), `dominant`, `stability`, and `component_<name>` for each of the four components.
- **`zones`** (ranked): `zone_id, name, rank, hvi, category, dominant, dominant_label, components, population, vulnerable, confidence_top20, recommendation, polygon, center, mean_ts, fractions, exposed_high, vulnerable_high`.
- **`sensitivity`**: `draws, spearman_median, spearman_p05, hazard_noise_c, one_at_a_time[{dropped, spearman}]`.
- Also returned: `weights, indicators, excluded, categories, cuts, labels, valid_cells, note`.

HVI is a relative ranking, not a probability of harm (METHOD §11).

### `GET /comfort?date&hour=14[&shade=false]` · `GET /comfort/point?date&lon&lat&hour=14`

**Map response:**
- `maps`: `utci`, `utci_max` (daily worst) and `tmrt`.
- `classes[{name, min_c, max_c, cells, population, vulnerable}]`, `classes_daily_max`.
- `hourly_pop_mean_utci[24]`, `outside_validity_share`, `method`, `note`.

**Point response:**
- `cell, ts_c, ta_c, rh_pct, wind10_ms, pet_person`.
- `sun` and `shade`, each `{tmrt_c, utci_c, utci_category, pet_c}`.

### `POST /optimizer`

Request body:

```json
{ "date": "2025-05-20", "hour": 14, "budget": 50000000,
  "types": ["trees", "cool_roof"], "zone_ids": ["…"],
  "caps": {"water_lpd": null, "area_m2": null, "canopy_m2": null, "maintenance": null, "max_zones": 20} }
```

- Returns `409 needs_precompute` until `POST /jobs/optimizer` has run for that day and hour.
- Response: `plans`, an object keyed by alternative (`max_cooling`, `equity`, `cost_effective`, `water_wise`). Each plan has:
  - `label`, `capital`, `maintenance_per_year`, `water_lpd` and `water_lpd_range`, `treated_m2`;
  - `population_benefited` and `population_benefited_range` (air ≥ 0.1 °C cooler), `vulnerable_benefited`;
  - `population_surface_cooled` and `population_surface_cooled_range` (surface ≥ 1 °C cooler), `thresholds_c`;
  - `person_degc` and `person_degc_range`, `max_cooling_c`, `cost_per_person_benefited`;
  - `high_hvi_share`: the share of person-°C falling in High/Very high HVI cells (`null` if the plan cools nothing);
  - `zones`, `by_type`;
  - `allocation[{zone_id, name, type, capital, maintenance_per_year, treated_m2, water_lpd, person_degc, hvi, center, polygon}]`;
  - `delta_ta` and `delta_ts` envelopes: the change in air and surface temperature at the scoring hour if the plan is built.
- Also returned: `available`, `cost_source` (placeholder warning), `currency`, `hour`, `budget`, `intensities`, `notes`.

### `GET /forecast?day=0` · `GET /forecast/history`

**Outlook** (`available: false` until the forecast job has run):
- `disclaimer`: model output, not an IMD warning.
- `weather` (source, issue time, lattice).
- `days[]`, each with:
  - `max_ta_c, mean_max_ta_c, max_utci_c, top_category, peak_hour`;
  - population by UTCI class, `advice`, priority zones;
  - `imd_reference {reaches_40c_plains_threshold, …}`.
- The `utci_max` and `ta_max` maps for the selected `day`.

**History** (measured):
- `station, source, period, days`.
- `by_year{year: {days_with_data, ge40, ge45, ge47, max}}`.
- `hottest[{date, max_c}]`, `spells[{start, end, days, max_c}]`, `note`.

### `GET /validation/errormap`

The served maps scored against held-out Landsat scenes (METHOD §18):
- `split`, `days[]`;
- `pooled{rmse, mae, r2, bias, n}`, `pooled_pattern_rmse`;
- `by_class`, `histogram`, `scatter` (subsample);
- `baselines{model, uniform, landcover_regression, landcover_coefficients, train_days}`;
- `ablation[{stage, rmse, mae, r2, bias, pattern_rmse, n}]`;
- `maps.mean_residual`, `maps.count`, `n_pixels`, `notice`.

### `GET /uncertainty?date`

Model uncertainty and data quality, **kept separate**.
- **Maps:** `ts_day_rmse`, `extrapolation`, `data_quality`, `dq_thermal`, `dq_optical`.
- **Summaries:** `ts_day`, `ts_night` (not validated), `ta`, `extrapolation`, `data_quality`, and `distinction`, a text explaining the difference.

### `GET /datasets[?verify_hashes=true]` · `GET /datasets/download?layer=…`

`/datasets` returns:
- `catalogue`: the sources actually used.
- `files[{layer, source, created, bytes, integrity}]`: cached layers and Landsat scenes. `created` is when the layer was written or the scene acquired.
  - `integrity` is `null` unless `verify_hashes=true`. Each file is then re-hashed against the SHA-256 recorded when it was written: `ok`, `mismatch`, or `unrecorded` (cached before v2).
- `runs`, `download`, `integrity_note`.

`/datasets/download` streams one cached GeoTIFF. Only `layer` names of the forms listed in `files` and `runs` are accepted, so there is no path traversal.

### `POST /assistant`

`{question (1–1000 chars), date?, history[≤ 12 turns]}` → `{answer, engine: "claude"|"rules", model, note, citations[], unverified_citations[], facts_sections[]}`.

- When the Anthropic SDK finds credentials on the server (an `ant auth login` profile, `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`), Claude answers from a JSON fact sheet built from the same functions as the pages. `URBANCLIME_ASSISTANT=rules` forces the rule engine.
- Without credentials, or if the model declines, a rule-based engine answers from the same facts.
- Credentials stay inside the SDK on the server: never logged or returned.

### `GET /actionplan[?date][&zone_id]`

The "Patna Heat Action Intelligence" report: `{title, generated_utc, zone_id, zones[{zone_id, name, category}], sections[{id, title, text, table?}]}`, 14 numbered sections. The Reports page renders it for printing or saving as PDF.

- Without `zone_id` it covers the whole area.
- With the `zone_id` of a populated zone (from `zones`), the summary, population-exposure and vegetation/buildings sections describe that zone, and the city-wide tables stay as context. An unknown or unpopulated zone gives 404.

### Scenarios and loggers

- `PATCH /scenarios/{id}` with `{name}` renames a scenario.
- `GET /scenario-comparison?ids=a,b,…` compares 2–6 scenarios side by side.
- `GET /scenarios/{id}/export` downloads one scenario as JSON, including its provenance.
- `GET /loggers` lists uploaded street-level logger files with their metadata.
