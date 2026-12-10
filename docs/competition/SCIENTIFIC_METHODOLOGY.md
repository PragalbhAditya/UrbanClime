# Scientific methodology (summary)

The full method with equations and references is in [`../METHOD.md`](../METHOD.md). Departures from the TRD are listed there (§9) and in [`../DECISIONS.md`](../DECISIONS.md).

## Model chain

```
Free data ──► 100 m grid ──► surface energy balance ──► calibration to Landsat ──► ML residual (if it helps)
                                   │                                                     │
                                   ▼                                                     ▼
                          2 m air temperature ◄── fitted to Patna airport        served Ts / Ta maps (24 h)
                                   │
          ┌───────────────┬────────┴─────────┬────────────────┬─────────────────┐
          ▼               ▼                  ▼                ▼                 ▼
        HVI         Thermal comfort     What-if (7 types)   Budget optimiser   Heat outlook
   (hazard, exposure,  (Tmrt → UTCI, PET)  (exact Ts, linear  (exact MILP over   (forecast weather →
    sensitivity,                           Ta kernel, ranges)  per-cell responses) same physics)
    adaptive capacity)
```

## 1. Grid and inputs

- **Grid.** 100 m cells in UTM 45N (EPSG:32645) covering Danapur to Patna City.
- **Inputs, all resampled to the grid:**
  - land-cover fractions (ESA WorldCover, 10 m);
  - building footprints (Microsoft) and heights (GHSL, 100 m);
  - elevation (Copernicus DEM, 30 m);
  - population (Meta HRSL, about 30 m);
  - optical indices from each Landsat scene;
  - hourly weather (ERA5-Land and ERA5, 0.1–0.25°).
- **Resolution caveat.** 100 m is the *output* grid, not the native resolution of every input (see [DATA_SOURCES.md](DATA_SOURCES.md)).

## 2. Surface temperature

- **Six surface tiles per cell.** For each tile, a surface energy balance:

  `Rn = H + LE + G`

  with:
  - net radiation from shortwave, albedo, emissivity and longwave;
  - sensible heat H, with Monin–Obukhov stability and free-convection gustiness;
  - latent heat LE, from an evaporative fraction tied to the moisture index;
  - ground heat G, by Deardorff force-restore.
- **Integration.** Every 10 minutes, after a 48 h spin-up.
- **Cell value.** The cell surface temperature is the radiometric mean of its tiles: what a thermal satellite would see.

## 3. Calibration and ML

- **Calibration.** Per-class parameters are fitted by bounded maximum-a-posteriori least squares, with literature priors, against Landsat 8/9 surface temperature. The fit uses 12 scenes; 4 more are held out. An identifiability report says which parameters the data can constrain.
- **ML residual.**
  - **Model.** A shallow LightGBM trained on cell properties plus the physics answer.
  - **Tuning.** Nested spatial cross-validation over 2 km blocks.
  - **Ship rule.** It must beat physics on held-out scenes and in CV.
  - **Use over the day.** Applied by day only, scaled by sunlight; not used in what-ifs.

## 4. Air temperature at 2 m

- **Formula.** Ta = background reanalysis temperature + coupling γ × local surface excess. The excess is spread by a downwind mixing kernel. An urban night term follows built-up density.
- **Fit.** γ, the night term and the mixing width are fitted to Patna airport METAR on the calibration days and checked on the held-out days.

## 5. Decision layers

| Layer | Method | Key reference |
|---|---|---|
| Heat Vulnerability Index | Percentile-rank components, weighted sum, quintile categories, 200-draw Monte Carlo (weights ~ Dirichlet; hazard noise = measured error) | IPCC AR5 risk framing |
| Thermal comfort | Tmrt (standing person, direct and diffuse split, surface longwave) → UTCI (Bröde scale) and PET via `pythermalcomfort` | Di Napoli et al. 2020; Bröde et al. 2012 |
| Interventions | Edited surface fractions and properties re-run with the same weather; low/high assumption sets; water from latent heat flux | Schwaab 2021, Ziter 2019, Bowler 2010, Völker 2013, Santamouris 2014 |
| Optimiser | Per-cell response tables, adjoint-kernel zone scores, 0/1 integer programme (HiGHS), four alternatives | — |
| Outlook | Open-Meteo forecast → same physics (no ML); longwave by Brutsaert + Crawford–Duchon; UTCI per cell | Brutsaert 1975; Crawford & Duchon 1999 |
| Uncertainty | Held-out RMSE per land cover; ML extrapolation flags; data quality = clear-scene share × optical coverage | Malakar et al. 2018 (Landsat ST error) |

## 6. Validation protocol

- **Surface temperature.**
  - Held-out whole scenes (temporal hold-out).
  - Spatial-block CV for the ML layer.
  - Served-map scoring, ablation, and baselines (uniform, land-cover regression).
- **Air temperature.** Date-matched airport hours on held-out days.
- **Rankings.** Parameter perturbation for hotspots; Monte Carlo for HVI.
- **Not yet validated.** Street-level air temperature and comfort, night-time surfaces, what-if magnitudes, and forecast skill. See [VALIDATION_RESULTS.md](VALIDATION_RESULTS.md) for what each would need.

## Scientific stance

- **Report, don't tune for the demo.** Accuracy is reported as measured, including targets that are missed (absolute Ts 3.5 vs 2.5 °C; Ta 1.67 vs 1.5 °C).
- **No per-day fudge factors.** None are fitted to hide weather-input errors.
- **Compare like with like.** Surface and air temperature are never mixed; every literature comparison names its metric.
- **No invented coefficients.** Every intervention effect comes from the physics with stated assumptions, never from a typed-in cooling value.
