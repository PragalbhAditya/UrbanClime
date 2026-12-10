# Impact assessment

What UrbanClime's outputs say about Patna, and how a city could use them. All figures are **real-mode model outputs** for 2024-06-09, the hottest of the 16 modelled Landsat days, run `8680bfd3f907`. They are modelled estimates with the measured errors in [VALIDATION_RESULTS.md](VALIDATION_RESULTS.md); they are not observations or outcomes.

**Area.** Danapur to Patna City, with the Ganga on the north edge: bbox 85.00–85.26 °E, 25.54–25.66 °N, on a 100 m grid. Meta HRSL puts 2.68 million residents in the area.

## 1. Heat exposure on a hot pre-monsoon day

**Thermal comfort (UTCI) for residents' locations:**

| Local time | Population-weighted mean UTCI | Residents by heat-stress class |
|---|---|---|
| 08:00 | 41.9 °C | all in very strong heat stress |
| 14:00, in sun | 47.9 °C | all 2.68 million in **extreme** heat stress (UTCI > 46 °C) |
| 14:00, in shade | — | 0.29 million extreme, 2.40 million very strong |
| 15:00 | 48.4 °C (daily peak) | — |
| 21:00 | 36.1 °C | all in strong heat stress |

- **Shade is the cheapest protection.** At 14:00 it moves about 2.4 million people down one class, from extreme to very strong heat stress.
- **Nights stay hot.** At 21:00 everyone is still in strong heat stress, so there is no night-time recovery on such days.
- **Caveat.** These are modelled comfort indices, computed from modelled temperatures and reanalysis humidity, wind and radiation. They have not been checked against street-level globe-thermometer measurements.

## 2. Where the hottest *surfaces* are is not where people are

- **Hottest surfaces.** At 14:00 the hottest 1 km zones by surface temperature (up to 55.7 °C) are dry fields and river sandbanks, with 0–26 residents each.
- **Highest risk.** Ranking by risk (heat × √ exposed population) instead brings up dense central blocks with 33,000–40,000 residents each, at a surface temperature of about 48 °C and air temperature of about 43 °C.

This is the pre-monsoon *daytime surface cool island* also reported for other Indian cities (Shastri et al. 2017). It is why UrbanClime ranks by exposure and vulnerability, not by temperature alone.

## 3. Heat vulnerability

320 populated 1 km zones were scored on four components: hazard, exposure, sensitivity and lack of adaptive capacity.

- **High or Very high HVI.** 128 zones, holding 1.70 million residents, of whom 0.32 million are under 5 or older (60+). Categories are quintiles of populated cells, so they are *relative to Patna on that day*. HVI is a ranking, not a probability of illness.
- **What drives it** in those 128 zones:

  | Main driver | Zones |
  |---|---|
  | Population exposure | 49 |
  | Social sensitivity (share of young children and older residents) | 38 |
  | Heat hazard | 24 |
  | Low adaptive capacity (little vegetation, much impervious cover) | 17 |

- **The top five zones** are all Very high: blocks R05-C14, R05-C15, R05-C16, R05-C18 and R09-C06, with 6,700–9,800 residents each.
  - Each stays in the top 20 in 94–99 % of the 200 sensitivity draws.
  - The first action recommended is cool roofs, since roofs cover 37–57 % of those blocks.
  - Where sensitivity dominates, people-centred measures come next: cooling centres, and outreach to young children and older residents.

## 4. What cooling a budget can buy

The optimiser runs on 2024-06-09 at 14:00, with the four plans computed exactly by integer programming.

> **Costs use illustrative placeholder unit costs, not a sourced schedule of rates.** The rupee figures show how the tool works. They are not a budget estimate.

| ₹5 crore (placeholder costs) | Max cooling | Equity first | Cost-effective | Water-wise |
|---|---|---|---|---|
| Zones treated | 31 | 28 | 38 | 14 |
| Residents in cells whose surface cools ≥ 1 °C | 21,800 (14,600–25,200) | 27,200 (21,100–30,600) | 21,500 | 23,500 (18,800–29,300) |
| Share of air cooling in High/Very high HVI cells | 66 % | 82 % | 66 % | 89 % |
| Added water use | 419 m³/day | 254 m³/day | 1,023 m³/day | 98 m³/day |
| Largest cooling, surface / air | 2.5 / 0.03 °C | 2.2 / 0.03 °C | 2.5 / 0.03 °C | 2.0 / 0.03 °C |

At ₹20 crore, the max-cooling plan reaches about 105,000 residents with ≥ 1 °C surface cooling (92,000–114,000), with 83 % of its air cooling in High/Very high HVI cells.

**What this shows:**
- **The equity and water-wise alternatives cost almost nothing in total cooling.** They give 3–10 % fewer person-degrees than max cooling. In exchange, the equity plan aims the cooling far better at vulnerable areas (82 vs 66 %), and the water-wise plan uses a quarter of the water. These trade-offs are what a city council needs to see.
- **Air cooling from neighbourhood-scale measures is small.** Surface temperatures in treated cells drop by 2–3 °C, but the model gives at most a few hundredths of a degree of 2 m air cooling at 14:00. That is because the air temperature measured at the airport responds only weakly to local surface heating (fitted coupling γ = 0.17). In practice:
  - The benefit of these measures is mainly **lower radiant heat** (roofs, pavements, the rooms below a roof). It is not a cooler neighbourhood-wide air temperature.
  - Large daytime air cooling would need city-scale change.
  - At night the picture differs for greening: replacing paving with vegetation lowers the modelled night-time air temperature by up to about 0.7 °C in the treated cells, through the fitted urban night term, which falls as impervious cover falls (trees over R05-C15: −0.7 °C at 20:00–04:00, ±0.00 °C at 10:00–14:00). The optimiser scores 14:00, so its plans do not count this. It is a fitted-term estimate, not validated.

  UrbanClime reports this result rather than inflating it.

## 5. How a city could use it

| Decision | Output | Who |
|---|---|---|
| Where to put cooling centres, drinking-water points and outreach during a heat spell | HVI map, UTCI exposure classes, priority zones in the Heat Forecast | District disaster management, health department |
| Which wards get cool-roof or tree programmes first | HVI recommendations, Cooling Planner, Budget Optimizer | Municipal corporation, Smart City office |
| Which measures fit a water-scarce summer | Added water use per measure, water-wise plan | Municipal corporation, water utility |
| Evidence for funding proposals | Action-plan report with run IDs, Validation Lab | Planning department |

**Before operational use, three things are needed:**
1. the municipal schedule of rates, to replace the placeholder costs;
2. ward boundaries, instead of 1 km blocks;
3. a street-level logger campaign, to validate air temperature and comfort in the neighbourhoods.

No partnership or endorsement exists or is claimed.
