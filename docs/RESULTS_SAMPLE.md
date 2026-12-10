# UrbanClime — measured accuracy (synthetic data)

Generated 2026-12-09 18:10 UTC by `python -m validation.report --mode sample` from `data/runs/sample/`. **Do not edit by hand**; re-run the script after `make calibrate model`.

> ⚠️ SYNTHETIC: these numbers test the pipeline on a generated city. They are not Patna results.

## Data used

- 8 clear-sky Landsat 8/9 scenes (2024-03-25, 2024-04-10, 2024-04-26, 2024-05-12, 2025-03-24, 2025-04-09, 2025-04-25, 2025-05-11); source: see index.json.
- Calibration scenes: 2024-03-25, 2024-04-10, 2024-04-26, 2025-03-24, 2025-04-09, 2025-04-25.
- **Held-out scenes (never used for fitting):** 2024-05-12, 2025-05-11.

## Surface temperature vs held-out Landsat scenes (~10:20 IST)

| Model | RMSE °C | MAE °C | R² | Bias °C | Cells |
|---|---|---|---|---|---|
| Literature priors (no calibration) | 0.85 | 0.68 | 0.97 | -0.10 | 33234 |
| Calibrated physics | 0.80 | 0.63 | 0.98 | 0.03 | 33234 |
| Physics + ML correction (in use) | 0.76 | 0.60 | 0.98 | 0.05 | 33234 |

TRD target NFR-04: RMSE ≤ 2.5 °C.

### Spatial pattern on the held-out days

After removing each day's overall offset, the model reproduces the pattern of heat across the city with RMSE **0.75 °C**, R² **0.96**, mean spatial correlation **0.98**. The daily offsets come mostly from the weather inputs (ERA5 air temperature, radiation, haze):

| Held-out day | Offset °C | RMSE °C | RMSE after removing the offset °C | Spatial r |
|---|---|---|---|---|
| 2024-05-12 | +0.10 | 0.75 | 0.75 | 0.98 |
| 2025-05-11 | +0.02 | 0.76 | 0.76 | 0.98 |

Effect of calibration on the held-out spatial pattern: RMSE 0.85 → 0.79 °C, R² 0.95 → 0.96 (literature priors → calibrated physics).

ML spatial cross-validation (2 km blocks, calibration scenes): RMSE 0.75 °C, R² 0.08. Ship decision: ML beats physics-only on held-out scenes and in spatial CV.

## The served maps (what the app shows) vs held-out scenes

Every held-out pixel, scored on the exact maps the API serves (physics + ML as applied over the day): RMSE **0.75 °C**, bias 0.00 °C, R² 0.98, pattern RMSE (each day's offset removed) **0.75 °C**, 33234 pixels.

| Pattern RMSE °C on held-out days | |
|---|---|
| UrbanClime served maps | **0.75** |
| Land-cover regression fitted on the 6 calibration scenes | 0.91 |
| Uniform (same temperature everywhere) | 3.83 |

| Land cover (dominant in cell) | RMSE °C | Bias °C | Pixels |
|---|---|---|---|
| roof | 0.72 | 0.09 | 2853 |
| paved | 0.75 | -0.02 | 1803 |
| tree | 0.84 | 0.37 | 370 |
| lowveg | 0.77 | -0.01 | 16741 |
| bare | 0.75 | -0.02 | 8102 |
| water | 0.72 | 0.02 | 3365 |

## Heat Vulnerability Index stability

200 draws of random component weights plus hazard noise equal to the measured error: Spearman rank correlation with the equal-weight ranking, median **0.96**, 5th percentile 0.87 (day 2025-05-20, 14:00). HVI is a relative ranking, not a probability of harm.

## Hotspot ranking robustness (NFR-06)

Top-20 zone overlap at 14:00 on 2025-05-20 when every calibrated parameter moves ±1 standard error: **95%** (target ≥ 80 %).

## Not yet validated

- Street-level air temperature and night cooling across land-cover types: needs the 6–10 shielded loggers.
- What-if cooling magnitudes: compared with published ranges only (see METHOD.md §7).

## Run IDs

| Day | run_id |
|---|---|
| 2025-05-20 | `3e5212a6735a` |
| 2025-05-28 | `4bae33221498` |
| 2025-06-05 | `2a3f4568abb4` |
