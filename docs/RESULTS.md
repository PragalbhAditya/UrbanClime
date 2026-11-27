# UrbanClime — measured accuracy (real data)

Generated 2026-11-27 15:19 UTC by `python -m validation.report --mode real` from `data/runs/real/`. **Do not edit by hand**; re-run the script after `make calibrate model`.

## Data used

- 16 clear-sky Landsat 8/9 scenes (2021-04-14, 2022-03-24, 2022-04-01, 2022-04-09, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-06, 2023-05-14, 2023-05-22, 2023-05-30, 2023-06-07, 2024-04-30, 2024-06-09, 2025-04-01, 2025-04-25); source: open data (no credentials).
- Calibration scenes: 2021-04-14, 2022-03-24, 2022-04-01, 2022-04-25, 2023-04-12, 2023-04-20, 2023-05-14, 2023-05-22, 2023-05-30, 2024-04-30, 2024-06-09, 2025-04-01.
- **Held-out scenes (never used for fitting):** 2022-04-09, 2023-05-06, 2023-06-07, 2025-04-25.

## Surface temperature vs held-out Landsat scenes (~10:20 IST)

| Model | RMSE °C | MAE °C | R² | Bias °C | Cells |
|---|---|---|---|---|---|
| Literature priors (no calibration) | 3.71 | 3.12 | 0.62 | 0.29 | 137744 |
| Calibrated physics | 3.89 | 3.01 | 0.58 | -2.13 | 137744 |
| Physics + ML correction (not in use) | 4.17 | 3.25 | 0.52 | -2.65 | 137744 |

TRD target NFR-04: RMSE ≤ 2.5 °C.

### Spatial pattern on the held-out days

After removing each day's overall offset, the model reproduces the pattern of heat across the city with RMSE **1.90 °C**, R² **0.73**, mean spatial correlation **0.84**. The daily offsets come mostly from the weather inputs (ERA5 air temperature, radiation, haze):

| Held-out day | Offset °C | RMSE °C | RMSE after removing the offset °C | Spatial r |
|---|---|---|---|---|
| 2022-04-09 | +0.61 | 1.43 | 1.29 | 0.84 |
| 2023-05-06 | -5.16 | 5.48 | 1.82 | 0.73 |
| 2023-06-07 | -4.70 | 5.27 | 2.39 | 0.89 |
| 2025-04-25 | +0.15 | 1.90 | 1.89 | 0.88 |

Effect of calibration on the held-out spatial pattern: RMSE 2.60 → 1.90 °C, R² 0.48 → 0.73 (literature priors → calibrated physics).

ML spatial cross-validation (2 km blocks, calibration scenes): RMSE 1.39 °C, R² 0.76. Ship decision: ML does not beat physics-only on held-out scenes.

## 2 m air temperature vs Patna airport (VEPT METAR)

Fitted on the calibration days (268 hours): coupling γ = 0.29, urban night term β = 4.22 K, mixing width σ₀ = 350 m.

| Held-out days | RMSE °C |
|---|---|
| ERA5-Land alone | 2.35 |
| Model, default air parameters | 2.51 |
| Model, fitted air parameters | **1.73** |

96 airport hours on 4 held-out days. TRD target NFR-05: RMSE ≤ 1.5 °C. METAR temperatures are whole degrees (±0.5 °C).

Bias by local hour on held-out days (model − airport, °C): 00h +0.2, 01h +0.0, 02h +0.1, 03h +0.4, 04h -0.5, 05h -0.3, 06h -0.9, 07h -1.7, 08h -1.3, 09h -0.6, 10h -0.3, 11h +0.1, 12h -0.1, 13h -0.4, 14h +0.0, 15h -0.2, 16h -1.0, 17h -0.5, 18h -0.1, 19h -0.4, 20h -0.0, 21h -0.3, 22h -0.5, 23h -0.8

## Hotspot ranking robustness (NFR-06)

Top-20 zone overlap at 14:00 on 2021-04-14 when every calibrated parameter moves ±1 standard error: **85%** (target ≥ 80 %).

## Not yet validated

- Street-level air temperature and night cooling across land-cover types: needs the 6–10 shielded loggers.
- What-if cooling magnitudes: compared with published ranges only (see METHOD.md §7).

## Run IDs

| Day | run_id |
|---|---|
| 2021-04-14 | `50b3ce94cb5a` |
| 2022-03-24 | `7225929231a3` |
| 2022-04-01 | `261807c2569d` |
| 2022-04-09 | `bd4f1860f6d9` |
| 2022-04-25 | `ceb5ab78d3b0` |
| 2023-04-12 | `0f232b017dad` |
| 2023-04-20 | `e74d49dd89ce` |
| 2023-05-06 | `1aba91be410e` |
| 2023-05-14 | `9a68f93a5553` |
| 2023-05-22 | `405600bc14c4` |
| 2023-05-30 | `0706971d4ab6` |
| 2023-06-07 | `750ce3f33a1c` |
| 2024-04-30 | `9a649964eb3c` |
| 2024-06-09 | `3fd733b9d449` |
| 2025-04-01 | `92833cfc6f8d` |
| 2025-04-25 | `33f0f5985160` |
