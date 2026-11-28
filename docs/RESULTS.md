# UrbanClime — measured accuracy (real data)

Generated 2026-11-28 08:01 UTC by `python -m validation.report --mode real` from `data/runs/real/`. **Do not edit by hand**; re-run the script after `make calibrate model`.

## Data used

- 16 clear-sky Landsat 8/9 scenes (2021-04-14, 2022-03-24, 2022-04-01, 2022-04-09, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-06, 2023-05-14, 2023-05-22, 2023-05-30, 2023-06-07, 2024-04-30, 2024-06-09, 2025-04-01, 2025-04-25); source: open data (no credentials).
- Calibration scenes: 2021-04-14, 2022-03-24, 2022-04-01, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-14, 2023-05-22, 2023-05-30, 2024-04-30, 2024-06-09, 2025-04-01.
- **Held-out scenes (never used for fitting):** 2022-04-09, 2023-05-06, 2023-06-07, 2025-04-25.

## Surface temperature vs held-out Landsat scenes (~10:20 IST)

| Model | RMSE °C | MAE °C | R² | Bias °C | Cells |
|---|---|---|---|---|---|
| Literature priors (no calibration) | 3.65 | 3.06 | 0.63 | -0.23 | 137744 |
| Calibrated physics | 3.69 | 2.94 | 0.62 | -1.66 | 137744 |
| Physics + ML correction (in use) | 3.51 | 2.78 | 0.66 | -2.09 | 137744 |

TRD target NFR-04: RMSE ≤ 2.5 °C.

### Spatial pattern on the held-out days

After removing each day's overall offset, the model reproduces the pattern of heat across the city with RMSE **1.56 °C**, R² **0.82**, mean spatial correlation **0.89**. The daily offsets come mostly from the weather inputs (ERA5 air temperature, radiation, haze):

| Held-out day | Offset °C | RMSE °C | RMSE after removing the offset °C | Spatial r |
|---|---|---|---|---|
| 2022-04-09 | -0.92 | 1.43 | 1.10 | 0.88 |
| 2023-05-06 | -4.96 | 5.21 | 1.59 | 0.81 |
| 2023-06-07 | -4.00 | 4.37 | 1.77 | 0.93 |
| 2025-04-25 | +0.97 | 1.94 | 1.68 | 0.91 |

Effect of calibration on the held-out spatial pattern: RMSE 2.51 → 1.95 °C, R² 0.52 → 0.71 (literature priors → calibrated physics).

ML spatial cross-validation (2 km blocks, calibration scenes): RMSE 1.39 °C, R² 0.72. Ship decision: ML beats physics-only on held-out scenes and in spatial CV.

## 2 m air temperature vs Patna airport (VEPT METAR)

Fitted on the calibration days (268 hours): coupling γ = 0.17, urban night term β = 4.07 K (fading out by 800 W m⁻² of sunlight), mixing width σ₀ = 200 m.

| Held-out days | RMSE °C |
|---|---|
| ERA5-Land alone | 2.35 |
| Model, default air parameters | 2.51 |
| Model, fitted air parameters | **1.67** |

96 airport hours on 4 held-out days. TRD target NFR-05: RMSE ≤ 1.5 °C. METAR temperatures are whole degrees (±0.5 °C).

Bias by local hour on held-out days (model − airport, °C): 00h +0.1, 01h -0.0, 02h +0.0, 03h +0.3, 04h -0.6, 05h -0.4, 06h -0.6, 07h -0.6, 08h -0.7, 09h -0.5, 10h -0.5, 11h -0.0, 12h -0.3, 13h -0.5, 14h -0.1, 15h -0.0, 16h -0.2, 17h +0.3, 18h +0.0, 19h -0.4, 20h -0.0, 21h -0.3, 22h -0.6, 23h -0.9

## Hotspot ranking robustness (NFR-06)

Top-20 zone overlap at 14:00 on 2021-04-14 when every calibrated parameter moves ±1 standard error: **100%** (target ≥ 80 %).

## Not yet validated

- Street-level air temperature and night cooling across land-cover types: needs the 6–10 shielded loggers.
- What-if cooling magnitudes: compared with published ranges only (see METHOD.md §7).

## Run IDs

| Day | run_id |
|---|---|
| 2021-04-14 | `cee5347a9f0e` |
| 2022-03-24 | `31b62b087f09` |
| 2022-04-01 | `73d0bb5d0b7c` |
| 2022-04-09 | `afce62714a62` |
| 2022-04-25 | `c129bb8b2563` |
| 2023-04-12 | `46fc3cb3669d` |
| 2023-04-20 | `b28aeefe6e5a` |
| 2023-05-06 | `03f0a575d4f1` |
| 2023-05-14 | `819360f30ed2` |
| 2023-05-22 | `3dc6e7910c7e` |
| 2023-05-30 | `da033eb74601` |
| 2023-06-07 | `8caaf7ddb8e7` |
| 2024-04-30 | `97cf9bdb24a6` |
| 2024-06-09 | `ee08225d9f15` |
| 2025-04-01 | `c5593622b2f3` |
| 2025-04-25 | `607a15672990` |
