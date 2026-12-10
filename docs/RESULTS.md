# UrbanClime — measured accuracy (real data)

Generated 2026-12-09 18:00 UTC by `python -m validation.report --mode real` from `data/runs/real/`. **Do not edit by hand**; re-run the script after `make calibrate model`.

## Data used

- 16 clear-sky Landsat 8/9 scenes (2021-04-14, 2022-03-24, 2022-04-01, 2022-04-09, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-06, 2023-05-14, 2023-05-22, 2023-05-30, 2023-06-07, 2024-04-30, 2024-06-09, 2025-04-01, 2025-04-25); source: open data (no credentials).
- Calibration scenes: 2021-04-14, 2022-03-24, 2022-04-01, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-14, 2023-05-22, 2023-05-30, 2024-04-30, 2024-06-09, 2025-04-01.
- **Held-out scenes (never used for fitting):** 2022-04-09, 2023-05-06, 2023-06-07, 2025-04-25.

## Surface temperature vs held-out Landsat scenes (~10:20 IST)

| Model | RMSE °C | MAE °C | R² | Bias °C | Cells |
|---|---|---|---|---|---|
| Literature priors (no calibration) | 3.65 | 3.06 | 0.63 | -0.23 | 137744 |
| Calibrated physics | 3.69 | 2.94 | 0.62 | -1.66 | 137744 |
| Physics + ML correction (in use) | 3.49 | 2.80 | 0.66 | -1.62 | 137744 |

TRD target NFR-04: RMSE ≤ 2.5 °C.

### Spatial pattern on the held-out days

After removing each day's overall offset, the model reproduces the pattern of heat across the city with RMSE **1.59 °C**, R² **0.81**, mean spatial correlation **0.88**. The daily offsets come mostly from the weather inputs (ERA5 air temperature, radiation, haze):

| Held-out day | Offset °C | RMSE °C | RMSE after removing the offset °C | Spatial r |
|---|---|---|---|---|
| 2022-04-09 | +0.49 | 1.49 | 1.41 | 0.84 |
| 2023-05-06 | -4.23 | 4.52 | 1.58 | 0.82 |
| 2023-06-07 | -4.51 | 4.83 | 1.73 | 0.94 |
| 2025-04-25 | +1.27 | 2.08 | 1.64 | 0.92 |

Effect of calibration on the held-out spatial pattern: RMSE 2.51 → 1.95 °C, R² 0.52 → 0.71 (literature priors → calibrated physics).

ML spatial cross-validation (2 km blocks, calibration scenes): RMSE 1.93 °C, R² 0.45. Ship decision: ML beats physics-only on held-out scenes and in spatial CV.

## 2 m air temperature vs Patna airport (VEPT METAR)

Fitted on the calibration days (268 hours): coupling γ = 0.17, urban night term β = 4.07 K (fading out by 800 W m⁻² of sunlight), mixing width σ₀ = 200 m.

| Held-out days | RMSE °C |
|---|---|
| ERA5-Land alone | 2.35 |
| Model, default air parameters | 2.51 |
| Model, fitted air parameters | **1.67** |

96 airport hours on 4 held-out days. TRD target NFR-05: RMSE ≤ 1.5 °C. METAR temperatures are whole degrees (±0.5 °C).

Bias by local hour on held-out days (model − airport, °C): 00h +0.1, 01h -0.0, 02h +0.0, 03h +0.3, 04h -0.6, 05h -0.4, 06h -0.6, 07h -0.6, 08h -0.7, 09h -0.5, 10h -0.5, 11h -0.0, 12h -0.3, 13h -0.5, 14h -0.1, 15h -0.0, 16h -0.2, 17h +0.3, 18h +0.0, 19h -0.4, 20h -0.0, 21h -0.3, 22h -0.6, 23h -0.9

## The served maps (what the app shows) vs held-out scenes

Every held-out pixel, scored on the exact maps the API serves (physics + ML as applied over the day): RMSE **3.53 °C**, bias -1.68 °C, R² 0.65, pattern RMSE (each day's offset removed) **1.60 °C**, 137744 pixels.

| Pattern RMSE °C on held-out days | |
|---|---|
| UrbanClime served maps | **1.60** |
| Land-cover regression fitted on the 12 calibration scenes | 3.26 |
| Uniform (same temperature everywhere) | 3.62 |

| Land cover (dominant in cell) | RMSE °C | Bias °C | Pixels |
|---|---|---|---|
| roof | 3.43 | -2.00 | 13027 |
| paved | 3.43 | -1.97 | 32746 |
| tree | 3.44 | -1.66 | 17214 |
| lowveg | 3.70 | -1.77 | 58714 |
| bare | 3.51 | -0.87 | 2391 |
| water | 3.24 | -0.45 | 13652 |

## Heat Vulnerability Index stability

200 draws of random component weights plus hazard noise equal to the measured error: Spearman rank correlation with the equal-weight ranking, median **0.90**, 5th percentile 0.78 (day 2021-04-14, 14:00). HVI is a relative ranking, not a probability of harm.

## Hotspot ranking robustness (NFR-06)

Top-20 zone overlap at 14:00 on 2021-04-14 when every calibrated parameter moves ±1 standard error: **100%** (target ≥ 80 %).

## Not yet validated

- Street-level air temperature and night cooling across land-cover types: needs the 6–10 shielded loggers.
- What-if cooling magnitudes: compared with published ranges only (see METHOD.md §7).

## Run IDs

| Day | run_id |
|---|---|
| 2021-04-14 | `722b2a5f005f` |
| 2022-03-24 | `5d17030a15fa` |
| 2022-04-01 | `d8657127d564` |
| 2022-04-09 | `f21c521164d0` |
| 2022-04-25 | `2bb19a7b6713` |
| 2023-04-12 | `08c2dff7693d` |
| 2023-04-20 | `013afe2c6726` |
| 2023-05-06 | `f2d26ed75c24` |
| 2023-05-14 | `a280ff0b4c02` |
| 2023-05-22 | `de1890873ecf` |
| 2023-05-30 | `54c42269252b` |
| 2023-06-07 | `d2a7c685e642` |
| 2024-04-30 | `60f81b6d88bf` |
| 2024-06-09 | `8680bfd3f907` |
| 2025-04-01 | `c7913b9fed79` |
| 2025-04-25 | `65c71964b266` |
