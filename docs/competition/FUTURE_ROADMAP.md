# Future roadmap

What comes next, in the order the evidence needs it. Nothing below is done, funded or agreed with any organisation. The engineering backlog is in [`../UPGRADE_ROADMAP.md`](../UPGRADE_ROADMAP.md); the current state is in [`../COMPETITION_READINESS.md`](../COMPETITION_READINESS.md).

## Stage 1: close the validation gaps

These are the claims we cannot make yet.

| Work | Why | What it needs | Done when |
|---|---|---|---|
| **Street-level logger campaign** | Air temperature is checked at one airport only; neighbourhood air, night-time heat and what-if magnitudes are unvalidated | 6–10 shielded loggers, at least 4 land-cover types (dense old city, new apartments, a park, the riverfront), at least 2 weeks with clear days in April–June. The upload and scoring code already exists | RMSE of air temperature at street level reported in the Validation Lab, by land cover and hour |
| **Before/after at one intervention site** | Cooling magnitudes are physics estimates compared with literature only | Loggers on and under a roof (or street) before and after a cool coating or tree planting, plus a nearby control | Measured surface and air change against the model's range |
| **Comfort check** | UTCI and PET are computed, not measured | Globe thermometer, anemometer and humidity at 3–4 logger sites | Measured mean radiant temperature and UTCI against the model's |
| **Forecast skill** | The outlook is not scored | Archive the outlook every day of one pre-monsoon season and compare it with airport observations | Skill vs persistence and vs raw forecast, reported |
| **More held-out days** | Four held-out scenes give wide confidence intervals | Re-run calibration after each new clear Landsat pass (8-day revisit with Landsat 8 and 9) | Held-out set of at least 8 days |

## Stage 2: make outputs usable by a municipal team

| Work | What it needs |
|---|---|
| Ward boundaries instead of 1 km blocks | The current 75-ward GeoJSON of Patna Municipal Corporation. The code reads `zones.wards_geojson` |
| Real unit costs | Bihar or PMC schedule of rates for coatings, planting, depaving and maintenance, entered in `config.yaml` |
| Separate under-5 and older-resident layers | HRSL or WorldPop age layers kept apart (today they are combined in one sensitivity layer) |
| Adaptive-capacity data | Any reliable, spatially explicit data on cooling-centre locations, AC access or housing type. Kept out of the HVI until it exists |
| Hindi interface and report | Translation of the UI strings and report template |
| Shared deployment | Read-only public instance (`URBANCLIME_READ_ONLY=1`) on a small server, with the real-data cache pre-built |

## Stage 3: improve the physics where the errors are

| Known error | Planned fix |
|---|---|
| Daily offset of up to −4.5 °C in surface temperature, from weather inputs | Test assimilating the airport observations into the forcing, and higher-resolution reanalysis (IMDAA, 12 km) |
| Night-time air heat island probably too weak | Add anthropogenic heat (traffic, AC exhaust) from building density, and street-canyon longwave trapping |
| Weak fitted air coupling (γ = 0.17) at an open airport site | Refit with street-level loggers inside the city; the coupling may differ in dense blocks |
| Only pre-monsoon days calibrated | Add monsoon-break and winter scenes; season-specific parameters if the data supports them |
| Wind is the 10 m reanalysis value | Use building morphology to reduce wind in street canyons (roughness sub-layer) |

## Stage 4: other cities

The pipeline needs only a new AOI to run; validation needs local data.
- **Candidates.** Indian cities with an airport METAR and clear pre-monsoon Landsat scenes, for example other Indo-Gangetic plain cities with similar climate.
- **Per city.** About 30 minutes of data download and calibration, plus a held-out check, before results can be called validated there.
- **Without calibration.** The "model this view" mode stays available, labelled "not validated here".

## What we will not do

- Present uncalibrated or unvalidated outputs as validated.
- Add a black-box model in place of the physics for what-if scenarios.
- Claim partnerships, pilots or endorsements before they exist in writing.
