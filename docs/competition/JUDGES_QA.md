# Likely judge questions, with evidence-based answers

Answers cite measured results ([`../RESULTS.md`](../RESULTS.md), [VALIDATION_RESULTS.md](VALIDATION_RESULTS.md)) or the method ([`../METHOD.md`](../METHOD.md)). Where the honest answer is "not yet", it says so.

## Scientific validity

**Q: Is this a real physical model or a statistical map?**
A physical one.
- A surface energy balance (net radiation = sensible + latent + ground heat) is solved every 10 minutes for six surface types per 100 m cell. It uses Monin–Obukhov stability, free-convection gustiness and force-restore ground storage.
- Parameters are fitted to Landsat with literature priors, and the code reports which ones the data can identify.
- Energy closure is tested (< 0.1 W/m²).
- Where we departed from the TRD, for example in the force-restore coefficient and the latent-heat closure, METHOD §9 explains why with references.

**Q: How do you know you are not overfitting?**
- Four whole Landsat days were held out from every fitting step: physics parameters, the ML layer and the baselines.
- The ML layer is tuned with nested spatial cross-validation (2 km blocks) and ships only if it beats physics on the held-out days.
- We score the maps the app *serves*, not just the training run. That check caught a real overfitting bug: day-level features let the ML memorise days (served RMSE 4.49 vs 3.51 °C evaluated). We removed them; served is now 3.53 and evaluated 3.49.

## The 100 m resolution

**Q: Landsat thermal is 100 m and ERA5 is 9 km. How can you claim 100 m?**
100 m is the *model grid*, not a claim about every input.
- The physics runs per 100 m cell, using land cover (10 m), buildings (vector), heights (100 m) and population (about 30 m).
- So the surface temperature at 100 m comes from each cell's own surface mix under shared weather.
- Weather is interpolated from the 0.1° lattice and lapse-rate corrected; it is not "downscaled" statistically.
- The app's provenance block states this on every response ("100 m is the computational grid; native input resolution differs").

**Q: Landsat thermal (TIRS) is natively 100 m but delivered at 30 m. Which do you use?**
- The Collection 2 surface-temperature band is resampled by USGS to 30 m.
- We mask clouds and shadows at 30 m (QA_PIXEL, plus ST_QA < 3 K), then average to 100 m, which is close to the native thermal footprint.
- A scene is used only if at least 70 % of its pixels are clear.

## Air versus surface temperature

**Q: People feel air temperature, not surface temperature. Which do you show?**
Both, always labelled, plus felt temperature.
- **Surface (Ts)** is what Landsat sees. It drives radiant heat and is what we calibrate.
- **Air temperature at 2 m (Ta)** comes from the surface heat flux through a near-surface coupling and a downwind mixing kernel, fitted to the Patna airport.
- **UTCI and PET** combine air temperature, radiant temperature, humidity and wind into what a person feels.
- Every literature comparison names its metric. Surface cooling figures are several times larger than air cooling figures, so we never mix them.

**Q: Why is the hottest surface in the fields, not the old city?**
- Pre-monsoon dry fields and sandbanks heat faster than shaded, moist built areas at 10:20. This is the documented *daytime surface cool island* of Indian cities (Shastri et al. 2017).
- At night the pattern reverses for air temperature.
- That is why risk and HVI rank by heat *and* people, not heat alone.

## Model accuracy

**Q: What is your accuracy?**
On four held-out Landsat days:

| Measure | Result | Target | Met? |
|---|---|---|---|
| Spatial pattern of surface temperature (served maps, daily offset removed) | **1.60 °C** RMSE; mean spatial correlation 0.88 | — | — |
| Same, land-cover regression baseline | 3.26 °C | — | — |
| Same, uniform-map baseline | 3.62 °C | — | — |
| Absolute surface temperature | 3.53 °C RMSE | 2.5 °C | **No** |
| Air temperature vs the airport (96 held-out hours) | 1.67 °C RMSE | 1.5 °C | **No** (narrowly) |

The absolute surface error is mostly one offset per day from the weather inputs (−4.2 and −4.5 °C on two days).

**Q: Why not just correct the daily offset?**
- That would need the answer: the satellite scene of that day.
- A regression of the offsets on weather variables explained little: scatter 2.46 → 2.16 °C.
- Nudging the weather to the airport helped some days and hurt others.
- So we report the error rather than fit a fudge (DECISIONS 71). For ranking places and comparing scenarios, the pattern error is the relevant one.

**Q: How reliable are the rankings?**
- **Hotspots.** The top-20 hot zones overlap 100 % when every calibrated parameter moves ±1 standard error.
- **HVI.** Across 200 random weightings plus hazard noise equal to the measured error, the median Spearman correlation is 0.87–0.90. The top five zones stay in the top 20 in 94–99 % of draws.

## Data availability

**Q: Can you get the data again, or for another city?**
- Every input is free and downloaded by code from no-login mirrors: Planetary Computer, Microsoft footprints, GHSL, Meta HRSL, Open-Meteo and NASA POWER.
- `make data MODE=real` reproduces Patna in about 7 minutes; the cache key is a hash of the AOI, dataset IDs and settings.
- The "model this view" button runs any area of 400 km² or less. It is not validated there, and the app says so.

**Q: What data is missing?**
- Street-level air temperature, which needs 6–10 shielded loggers for at least 2 weeks. The upload and validation code exists; the loggers do not yet.
- Ward boundaries: no open, current GeoJSON for Patna's 75 wards was found.
- A municipal schedule of rates for costs.
- Access to cooling, income and health data at 100 m.

## ML versus physics

**Q: Why not train a deep network on Landsat and skip the physics?**
1. **Sixteen clear scenes are too few** for a data-hungry model to generalise across days. Even a shallow model memorised days until we removed day-level features.
2. **Landsat is only at 10:20.** A statistical model cannot predict 3 p.m. or 3 a.m.; physics can.
3. **What-ifs need causality.** A model trained on Patna learns "bright = dry = hot" and would make white roofs look warmer. Our what-if deltas use physics only (DECISIONS 65).

The ML layer corrects the physics residual only, and only because it measurably helps: 3.69 → 3.49 °C held-out.

## Population estimates

**Q: Where do the population and vulnerable counts come from?**
- Meta's High Resolution Settlement Layer: about 30 m, census-based (2015–2020), with general, under-5 and 60+ layers. It is sum-preserved onto the 100 m grid.
- With Earth Engine, WorldPop (100 m, 65+) is used instead.
- These are modelled population distributions, not a census, and they do not separate "nobody lives here" from "no data".
- Beneficiary counts are therefore *modelled residents of affected cells*, not health outcomes.

## Intervention impact

**Q: How much does planting trees actually cool Patna?**
On the hottest modelled day:
- **Surface.** Cool roofs over a dense 1 km block cool the surface by about 2.1 °C (range 1.7–2.5 °C); trees cool it by about 1.3 °C.
- **Air at 2 m, afternoon.** Only a few hundredths of a degree, because the fitted coupling at the airport site is weak.
- **Air at 2 m, night.** Trees replace paving, which lowers the fitted urban night term: up to about 0.7 °C cooler air from 20:00 to 04:00 in the planted cells. Cool roofs do not change it.

So by day local measures mainly reduce radiant heat: roofs, pavements and the rooms below. That is a real benefit for comfort and indoor heat. The night-time air effect of greening is a model estimate from a term fitted at the airport; no measurement in a greened area supports it yet. We show both numbers and compare each with published values *of the same metric*:
- Bowler 2010 for parks (air);
- Schwaab 2021 for trees (surface);
- Santamouris 2014 for cool roofs (air, per 0.1 albedo).

What-if magnitudes are not validated by measurement; before/after loggers at a real site would do that.

**Q: Are the costs real?**
No. The unit costs are illustrative placeholders, and every cost in the app and reports says so. The optimiser's *structure* is real: exact, with budget, water and area constraints. Its rupee outputs become meaningful once the municipal schedule of rates is entered in `config.yaml`.

## Deployment and scalability

**Q: Does it scale?**
- **Speed.** A 24-hour run for the whole Patna grid (36,000 cells) takes about 6 s on a laptop; a what-if about 0.15 s. Optimiser tables take about 90 s once per day and hour, then plans take about 1 s.
- **Deployment.** One Docker image with the sample pipeline baked in; the real-data cache is portable.
- **Other cities.** Each needs its own calibration (Landsat scenes plus a station) to be validated. The pipeline does this with no code change; only the AOI changes.

**Q: What does it cost to run?**
Nothing beyond a laptop. Data and software are free and open; there is no paid API in the core. The optional assistant uses the Anthropic API if the server has credentials, and works offline without them.

## Real-world municipal use

**Q: Who would use this, and has anyone?**
- The intended users are the municipal corporation, the Smart City office, district disaster management (heat action plan) and the health department.
- **No partnership, pilot or endorsement exists, and we claim none.**
- The outputs map to concrete decisions (see [IMPACT_ASSESSMENT.md](IMPACT_ASSESSMENT.md) §5).
- A real deployment would need, first: a schedule of rates, ward boundaries and a logger campaign.

**Q: Is the outlook a heat warning?**
- No. It is UrbanClime model output from a public forecast blend, labelled as such on every screen and in the API.
- Official warnings come from the IMD and the Bihar State Disaster Management Authority.
- We only show whether the modelled maximum reaches IMD's absolute plains thresholds (40 / 45 °C), and we say that is not an IMD declaration.

**Q: Can officials trust the AI assistant?**
- It answers only from a fact sheet built by the same code as the pages, and cites run IDs, which the server checks.
- With no credentials it is a deterministic rule engine. A test checks that every number the rule engine quotes comes from the facts.
- With Claude, the system prompt restricts it to the facts and its citations are checked. Its wording is not number-checked, so officials should confirm key figures on the module pages, which the answer points to.
