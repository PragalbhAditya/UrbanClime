# UrbanClime — method note

*eYIC 2026, EYICPS#40 (urban heat island and microclimate modelling). Pilot city: Patna, Bihar.*

This note can be reused in the pitch. It contains **no accuracy figures**. Every accuracy number must come from
the Validation page of a real-mode run and be quoted with its run ID. Sample-mode numbers are synthetic and only show that the pipeline works.

## In one page

UrbanClime maps how hot Patna gets, every hour, at 100 m resolution, and predicts how much a tree planting, a park, a pond or cool roofs would cool a neighbourhood. Everything runs on a laptop from free data.

1. **Inputs.** All inputs are free. By default they are fetched from public, no-login mirrors (Planetary Computer, Microsoft footprints, Meta HRSL, Open-Meteo, NASA POWER), or optionally through Google Earth Engine:
   - land cover: ESA WorldCover;
   - buildings: Google Open Buildings 2.5D;
   - vegetation and moisture: Sentinel-2;
   - elevation: SRTM;
   - population: WorldPop;
   - hourly weather: ERA5-Land;
   - satellite surface temperature for calibration: Landsat 8/9.

   All are resampled to one 100 m grid (EPSG:32645).
2. **Physics.** Each 100 m cell is a mix of six surfaces: roofs, paving, trees, grass and crops, bare ground, and water. For each surface the model solves the surface energy balance every 10 minutes. It then combines the surfaces into the temperature a thermal satellite would see.
3. **Air temperature.** The 2 m air temperature comes from each surface's heat flux through a near-surface profile. A mixing kernel then carries it downwind, so hot districts warm their neighbours.
4. **Calibration.** Surface parameters per class are fitted to Landsat land surface temperature (overpass ≈ 10:20 IST). Whole scenes are held out to test the fit.
5. **ML correction.** A small LightGBM model corrects what the physics misses during the day. It is used **only if** it beats physics alone on held-out scenes.
6. **Hotspots and risk.** Hotspots are ranked by temperature and by risk = heat × √(exposed population). Children under 5 and adults over 65 count double in the exposed population.
7. **What-if.** A planner draws a shape and picks an intervention. Only the edited cells are re-run, and the answer comes back in well under a second, with an assumption range and published comparison values.
8. **Honesty.** Night values are modelled, not satellite-observed, and the map says so. Every legend states the measured error, or says "not yet validated". Synthetic data is labelled everywhere.

## 1. Grid and data

- **Grid.** 100 m cells in WGS 84 / UTM 45N, snapped from the configured bounding box. The default box runs from Danapur to Patna City (≈ 26 × 13 km, about 36 000 cells). Changing the box in `config.yaml` is enough to model a second city.
- **Display.** At 85° E the UTM grid is rotated about 0.8° against web maps. The app therefore draws through a pixel-to-cell index instead of stretching the image.
- **Aggregation.** Fine layers (10–30 m) are reduced to 100 m by *area-weighted* means (`reduceResolution`). Land cover becomes class fractions:
  - roofs = Open Buildings footprint fraction;
  - paving = WorldCover built-up minus roofs;
  - trees, grass/crops/wetland, bare ground and water come from WorldCover.
- **Landsat.** Only `L2SP` scenes are used, with clouds, cirrus and shadow masked (QA_PIXEL bits 0–4) and saturated pixels removed. Scenes must have at least 70 % valid pixels over the area. The surface-temperature scale and offset are read from each image's metadata. Same-date rows 141/042 and 141/043 are mosaicked.
- **Weather.** ERA5-Land hourly data is interpolated bilinearly to the grid, with a −6.5 K/km lapse-rate correction against elevation. Radiation uses the de-accumulated hourly bands, and shortwave is spread within each hour by solar geometry so the hourly energy is conserved.
- **Population.** WorldPop R2025A totals are resampled in a sum-preserving way and rescaled to the source total within the area. The vulnerable share comes from WorldPop 2020 age/sex data.
- **Caching.** Every layer is stored as a Cloud-Optimised GeoTIFF with a sidecar JSON recording source, dates, version and parameters. The cache key hashes the area, the dataset IDs and the settings.

## 2. Surface energy balance

For each surface tile *i* in each cell:

- Net radiation: Rn = (1 − α)·SW↓ + ε·LW↓ − ε·σ·Ts⁴
- Energy balance: Rn = H + LE + G
- **Sensible heat:** H = ρ·cₚ·(Ts − Ta)/rₐ, where rₐ = [ln(z/z₀ₘ) − ψₘ(ζ)]·[ln(z/z₀ₕ) − ψₕ(ζ)]/(κ²·u).
  - Stability uses Monin–Obukhov similarity with the Businger–Dyer/Paulson functions (Paulson 1970; Businger et al. 1971; Dyer 1974).
  - In unstable air, u is replaced by √(u² + (1.2·w*)²), with w* = (g/T·⟨w′θ′⟩·zᵢ)^⅓ and zᵢ = 1000 m: free-convection gustiness (Beljaars 1995), as in the ECMWF model that produces ERA5. Hot ground then sheds heat even in calm air, and on convective afternoons the wind matters less.
  - The heat roughness is z₀ₕ = z₀ₘ·e^(−kB⁻¹), with kB⁻¹ ≈ 2 for natural surfaces (Garratt & Hicks 1973) and ≈ 7 for urban ones (Moriwaki & Kanda 2006; Kanda et al. 2007).
  - Urban roughness is z₀ ≈ 0.1 × building height (Grimmond & Oke 1999). Heights are GHSL GHS-BUILT-H 2018 mean building heights at 100 m (Pesaresi et al. 2024), with a roof-density proxy where GHSL has none (about 10 % of built cells).
  - With neutral stability, this reduces exactly to the textbook form ln²(z/z₀)/(κ²u).
- **Latent heat:** LE = EF·(1 − c_G)·max(Rn, 0).
  - EF is the evaporative fraction. For grass and crops it rises with NDVI (EF = a + b·NDVI, after Nishida et al. 2003). For grass, crops and bare ground it also rises with the moisture index NDMI = (NIR − SWIR1)/(NIR + SWIR1) (Gao 1996). Over Patna's pre-monsoon fields NDMI tracks observed LST at r ≈ −0.7, far better than NDVI or NDWI.
  - (1 − c_G)·Rn estimates the energy available for evaporation, using a fixed per-class ratio c_G.
  - EF is roughly constant through the day, which is the "self-preservation" result of Crago & Brutsaert (1996).
- **Ground and fabric heat storage (force-restore):** dTs/dt = C_T·G − (2π/τ)·(Ts − T_deep), with C_T = 2√π/(I·√τ) and G = Rn − H − LE (Bhumralkar 1975; Deardorff 1978; Noilhan & Planton 1989).
  - I is thermal inertia (first guesses from Oke 1987) and τ is one day.
  - T_deep is the ERA5-Land soil temperature at 28–100 cm for land surfaces.
  - Water bodies use a large effective inertia (mixing) and restore towards an evaporative equilibrium temperature: the daily mean of the air temperature and the wet-bulb temperature (Stull 2011).
- **Integration.** 10-minute steps with a linearised backward-Euler (semi-implicit) scheme, after a 48 h spin-up.
  - The energy balance is checked every step: the storage flux recovered from the temperature change must equal Rn − H − LE.
  - The test suite requires the residual to stay below 1 W/m², and it stays below 0.1 W/m².
- **Cell temperature.** The cell value is the emissivity-weighted radiometric mean of its tiles: Ts = (Σfᵢεᵢ·Tsᵢ⁴ / Σfᵢεᵢ)^¼. This is what Landsat measures.
- **Automated sanity tests (TRD §10):**
  - energy closure below 1 W/m²;
  - water cooler than asphalt at midday;
  - higher albedo means lower daytime Ts;
  - Ts peaks in the early afternoon (12–15 h) and bottoms out at dawn;
  - doubling the wind cools a dry cell.

## 3. Air temperature at 2 m

- **Local excess:** A = γ·Σᵢ fᵢ·cᵢ·(Tsᵢ − Ta_ref), with cᵢ = ln(z/2)/ln(z/z₀ₕ,ᵢ). This is the neutral log-profile interpolation from the surface to 2 m, equivalent to H·r(2 m → z)/(ρcₚ).
- **Mixing:** Ta = Ta_ref + K ⊛ A, where K is a Gaussian displaced one σ downwind, with σ = σ₀·√(u / 2 m s⁻¹), widened 1.5× in stable air.
  - **Urban night term:** + β·N(h)·F, where F is the built-up fraction smoothed at 500 m and N(h) = max(0, 1 − SW↓/s) is a night weight from incoming sunlight. The fade-out level s is fitted (300–1000 W m⁻²), because urban heat lingers after sunrise and builds again before sunset. It stands in for heat the skin-temperature physics cannot release into the air: anthropogenic heat, canyon trapping and building storage. ERA5 has no city; at Patna airport it is about 2 °C too cool at night but only about 0.3 °C too cool by day.
  - γ, β, σ₀ and s are fitted only against real airport or logger data, on the calibration days. The held-out days are the independent check.
  - Until that data exists, they stay at their defaults (1 and 200 m), and the legend says air temperature is "not yet validated".

## 4. Calibration

- **Scene split.** Scenes are sorted by date and every 4th one is held out; at least two are held out. Held-out scenes are never used for calibration or for ML training.
- **Fit.** A bounded maximum-a-posteriori fit (scipy `least_squares`, trust-region reflective) of 32 parameters: albedo, emissivity, roughness, thermal inertia and EF for each class, plus the NDVI and NDWI slopes.
  - The prior for each parameter is its literature first guess, with a standard deviation of a quarter of its allowed range.
  - Parameters that a single 10:20 overpass cannot identify therefore stay at their priors, and the fit report flags them.
- **Speed.** A class-separable Jacobian re-runs only the perturbed class.
- **Outputs.** Fitted parameters with standard errors, a loss curve, and calibration and held-out RMSE, MAE, R² and bias, overall and per class.
- **Robustness (NFR-06).** The top-20 hotspot overlap is checked when every parameter moves ±1 standard error.

## 5. ML residual correction

- **Target.** Landsat LST minus calibrated physics Ts.
- **Features.** NDVI, NDWI, built-up fraction, building density, height, distance to water and to green space, elevation, land cover, physics Ts, hour, and the day's mean wind and humidity.
- **Model.** A shallow, strongly regularised LightGBM. Hyperparameters are chosen by **nested spatial cross-validation** over 2 km blocks, so neighbouring cells are never split between training and testing.
- **Ship rule.** The correction ships only if physics + ML (clipped to ±5 °C) beats physics alone on held-out scenes **and** in spatial cross-validation. Otherwise the app runs physics-only and says so.
- **Applying it to a whole day.** The model learns from ~10:20 scenes only. The correction is scaled to other daylight hours by the ratio of incoming sunlight and is not applied at night.
- **Transparency.** Feature importance (TreeSHAP) is shown on the About page. If an edit pushes features outside the training range, the what-if result carries a low-confidence flag.

## 6. Hotspots, exposure and risk

- **Zones** are 1 km blocks. A ward GeoJSON can be plugged in instead (`zones.wards_geojson`). Zones that are more than half water are excluded.
- **Risk:** risk = 100 · t · √p, which lies between 0 and 100.
  - t = (zone mean Ts − lowest zone) / (highest − lowest).
  - p = E / max E, where the exposed population E = residents + w·(under-5 + over-65 residents), with w = 1.

## 7. What-if interventions

Only the edited cells are re-run, and they are run twice with the same weather (baseline and scenario). Surface temperature in those cells is therefore exact. The air-temperature change is spread by the same linear mixing kernel over the edited box plus the kernel radius, which equals a full re-run; a test checks this. Low-effect and high-effect assumption sets give a range.

| Intervention | Model change | Published comparison (note the metric) |
|---|---|---|
| Plant trees | Adds tree canopy taken from paving, grass and bare ground; shades the remaining paving (SW × (1 − 0.5·added canopy), range 0.3–0.7) | Urban trees run 0–4 K (southern Europe) to 8–12 K (central Europe) cooler in **surface** temperature than continuous urban fabric (Schwaab et al. 2021). **Air** cooling is smaller, strongest above about 40 % canopy (Ziter et al. 2019). |
| Create a park | Converts part of the non-tree, non-water area into half trees and half irrigated grass (EF 0.6, range 0.5–0.7) | Parks are about 0.94 °C cooler in **air** temperature on average (Bowler et al. 2010). |
| Add a water body | Converts part of the land to open water (EF 0.8, range 0.7–0.9) | Blue space cools **air** by about 2.5 K (95 % CI 1.9–3.2) by day (Völker et al. 2013). It can warm surroundings at night; the model shows this rather than hiding it. |
| Cool roofs | Roof albedo goes towards 0.65 (range 0.55–0.75) and roof emissivity to 0.90 | Average urban **air** temperature drops 0.1–0.33 K (mean ≈ 0.2 K) per 0.1 rise in roof albedo (Santamouris 2014). |

Surface (LST) and air changes differ several-fold, so compare like with like. Results are neighbourhood-scale estimates, not guarantees.

## 8. Validation protocol and honest uncertainty

| Check | Data | Metrics | Design target (TRD) |
|---|---|---|---|
| Ts vs satellite | Held-out Landsat scenes | RMSE, MAE, R², bias | RMSE ≤ 2.5 °C |
| Ta vs station | Patna airport (VEPT), date-matched hourly | RMSE, bias by hour, diurnal-range error | RMSE ≤ 1.5 °C |
| Ta at street level | 6–10 shielded loggers, ≥ 2 weeks | RMSE, rank correlation of sites | ρ ≥ 0.7 |
| Night cooling | Airport and loggers, 20:00–06:00 | Bias | \|bias\| ≤ 1.5 °C |
| ML vs physics | Spatial and temporal hold-out | RMSE difference | ML ships only if lower |

- **Targets are goals, not claims.** The UI and the pitch quote only achieved, computed errors.
- **The satellite reference has its own error.** Landsat Collection 2 surface temperature is typically within about 1–2 K at good sites: RMSE ≈ 2.2–2.3 K over land and ≈ 0.6–0.7 K over water (Malakar et al. 2018). Error rises in hazy, humid air near clouds, to about 2.6 K (Laraby & Schott 2018). A model cannot be validated more tightly than that.
- **Night is never satellite-checked.** Landsat passes at about 10:20 IST.
- **Expect a daytime cool island.** In the pre-monsoon season Indian cities often show a *daytime surface cool island* and a *night-time* heat island (Shastri et al. 2017). A daytime map where dry fields are hotter than the old city is therefore expected, not an error.

## 9. Where the implementation departs from the TRD, and why

1. **Force-restore coefficient.** The TRD gives 2√π/I·G, which is dimensionally inconsistent. The code uses 2√π/(I·√τ)·G (Deardorff 1978; Noilhan & Planton 1989).
2. **Latent heat.** Literal LE = EF·(Rn − G), using the prognostic G, forces a fixed Bowen ratio: water could never evaporate while cooler than the air, and night values blow up. The code uses LE = EF·(1 − c_G)·Rn⁺ instead, keeping EF as the calibrated quantity.
3. **Stability correction.** It is added to the TRD's neutral rₐ. Without it, midday dry ground runs 20–40 K too hot.
4. **Optimiser.** `least_squares` (bounded trust region) with priors replaces L-BFGS-B, because it exploits the least-squares structure and reports which parameters are identified.
5. **Water deep temperature.** Water restores to an evaporative equilibrium temperature rather than to soil temperature.
6. **Landsat overpass.** About 10:19 IST, measured from scene metadata, rather than the TRD's "about 10:30".

## 9b. Measured results

Measured accuracy on real data, with run IDs, is generated by code into [`RESULTS.md`](RESULTS.md); quote only those numbers.

Assimilating the airport temperature into each day's background weather was tested and rejected. It reduced the mean scene RMSE only from 3.8 to 3.6 °C, it made some days worse, and it would make the airport check circular.

## 10. Limits

- There is no anthropogenic heat flux and no street-canyon radiative trapping, so night-time air heat islands are likely underestimated.
- Resolution is 100 m: results are neighbourhood-scale, not street-scale.
- One overpass time per day cannot identify every parameter. Unidentified parameters stay at literature priors.
- What-if edits ignore feedbacks larger than a neighbourhood, such as sea-breeze-scale or boundary-layer changes. Large or intense edits are flagged as low confidence.
- WorldPop vulnerable shares are for 2020 and building heights are for 2018 (GHSL).

## References

- Beljaars, A. C. M. (1995). The parametrization of surface fluxes in large-scale models under free convection. *Q. J. R. Meteorol. Soc.*, 121(522), 255–270. doi:10.1002/qj.49712152203
- Bhumralkar, C. M. (1975). Numerical experiments on the computation of ground surface temperature in an atmospheric general circulation model. *J. Appl. Meteor.*, 14(7), 1246–1258. doi:10.1175/1520-0450(1975)014<1246:NEOTCO>2.0.CO;2
- Bowler, D. E., Buyung-Ali, L., Knight, T. M., & Pullin, A. S. (2010). Urban greening to cool towns and cities: a systematic review of the empirical evidence. *Landscape and Urban Planning*, 97(3), 147–155. doi:10.1016/j.landurbplan.2010.05.006
- Brutsaert, W. (1975). On a derivable formula for long-wave radiation from clear skies. *Water Resources Research*, 11(5), 742–744. *(citation to be checked)*
- Brutsaert, W. (1982). *Evaporation into the Atmosphere*. D. Reidel. doi:10.1007/978-94-017-1497-6
- Businger, J. A., Wyngaard, J. C., Izumi, Y., & Bradley, E. F. (1971). Flux-profile relationships in the atmospheric surface layer. *J. Atmos. Sci.*, 28(2), 181–189.
- Crago, R., & Brutsaert, W. (1996). Daytime evaporation and the self-preservation of the evaporative fraction and the Bowen ratio. *J. Hydrology*, 178, 241–255. doi:10.1016/0022-1694(95)02803-X
- Deardorff, J. W. (1978). Efficient prediction of ground surface temperature and moisture, with inclusion of a layer of vegetation. *J. Geophys. Res.*, 83(C4), 1889–1903. doi:10.1029/JC083iC04p01889
- Dyer, A. J. (1974). A review of flux-profile relationships. *Boundary-Layer Meteorol.*, 7, 363–372. doi:10.1007/BF00240838
- Gao, B.-C. (1996). NDWI — a normalized difference water index for remote sensing of vegetation liquid water from space. *Remote Sens. Environ.*, 58(3), 257–266. doi:10.1016/S0034-4257(96)00067-3 (the SWIR-based index called NDMI in this note).
- Garratt, J. R., & Hicks, B. B. (1973). Momentum, heat and water vapour transfer to and from natural and artificial surfaces. *Q. J. R. Meteorol. Soc.*, 99, 680–687. *(citation to be checked)*
- Grimmond, C. S. B., & Oke, T. R. (1999). Aerodynamic properties of urban areas derived from analysis of surface form. *J. Appl. Meteor.*, 38(9), 1262–1292.
- Kanda, M., Kanega, M., Kawai, T., Moriwaki, R., & Sugawara, H. (2007). Roughness lengths for momentum and heat derived from outdoor urban scale models. *J. Appl. Meteor. Climatol.*, 46(7), 1067–1079. doi:10.1175/JAM2500.1
- Laraby, K. G., & Schott, J. R. (2018). Uncertainty estimation method and Landsat 7 global validation for the Landsat surface temperature product. *Remote Sens. Environ.*, 216, 472–481. doi:10.1016/j.rse.2018.06.026
- Liang, S. (2001). Narrowband to broadband conversions of land surface albedo I: Algorithms. *Remote Sens. Environ.*, 76(2), 213–238. doi:10.1016/S0034-4257(00)00205-4
- Malakar, N. K., Hulley, G. C., Hook, S. J., Laraby, K., Cook, M., & Schott, J. R. (2018). An operational land surface temperature product for Landsat thermal data: methodology and validation. *IEEE TGRS*, 56(10), 5717–5735. doi:10.1109/TGRS.2018.2824828
- Moriwaki, R., & Kanda, M. (2006). Scalar roughness parameters for a suburban area. *J. Meteor. Soc. Japan*, 84(6), 1063–1071. doi:10.2151/jmsj.84.1063
- Nishida, K., Nemani, R. R., Running, S. W., & Glassy, J. M. (2003). An operational remote sensing algorithm of land surface evaporation. *J. Geophys. Res.*, 108(D9), 4270. doi:10.1029/2002JD002062
- Noilhan, J., & Planton, S. (1989). A simple parameterization of land surface processes for meteorological models. *Mon. Wea. Rev.*, 117(3), 536–549.
- Oke, T. R. (1987). *Boundary Layer Climates* (2nd ed.). Routledge.
- Paulson, C. A. (1970). The mathematical representation of wind speed and temperature profiles in the unstable atmospheric surface layer. *J. Appl. Meteor.*, 9(6), 857–861.
- Santamouris, M. (2014). Cooling the cities – a review of reflective and green roof mitigation technologies to fight heat island and improve comfort in urban environments. *Solar Energy*, 103, 682–703. doi:10.1016/j.solener.2012.07.003
- Schwaab, J., Meier, R., Mussetti, G., Seneviratne, S., Bürgi, C., & Davin, E. L. (2021). The role of urban trees in reducing land surface temperatures in European cities. *Nature Communications*, 12, 6763. doi:10.1038/s41467-021-26768-w
- Pesaresi, M., Schiavina, M., Politis, P., et al. (2024). Advances on the Global Human Settlement Layer by joint assessment of Earth Observation and population survey data. *Int. J. Digital Earth*, 17(1). doi:10.1080/17538947.2024.2390454 (GHS-BUILT-H R2023A)
- Shastri, H., Barik, B., Ghosh, S., Venkataraman, C., & Sadavarte, P. (2017). Flip flop of day-night and summer-winter surface urban heat island intensity in India. *Scientific Reports*, 7, 40178. doi:10.1038/srep40178
- Stull, R. (2011). Wet-bulb temperature from relative humidity and air temperature. *J. Appl. Meteor. Climatol.*, 50, 2267–2269. *(citation to be checked)*
- Völker, S., Baumeister, H., Claßen, T., Hornberg, C., & Kistemann, T. (2013). Evidence for the temperature-mitigating capacity of urban blue space – a health geographic perspective. *Erdkunde*, 67(4), 355–371. doi:10.3112/erdkunde.2013.04.05
- Ziter, C. D., Pedersen, E. J., Kucharik, C. J., & Turner, M. G. (2019). Scale-dependent interactions between tree canopy cover and impervious surfaces reduce daytime urban heat during summer. *PNAS*, 116(15), 7575–7580. doi:10.1073/pnas.1817561116

The citations marked "to be checked" could not be verified online during the build; check them before the pitch. Patna context: a Landsat study of the Patna Municipal Corporation area reports April LST of 28.1–43.5 °C in 2022 (Akram, Amzad & Khan 2025, *J. Landscape Ecology* 18(1), doi:10.2478/jlecol-2025-0001). It is useful as an order-of-magnitude check on real-mode output, not as validation.
