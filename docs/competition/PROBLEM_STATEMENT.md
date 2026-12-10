# Problem statement

*EYICPS#40: Urban Heat Island and Microclimate Modelling. Pilot city: Patna, Bihar.*

## The problem

Patna sits on the Gangetic plain, where the pre-monsoon months (April to mid-June) bring long runs of very hot, hazy days. Heat varies across the city, street by street:
- dense old-city blocks with little shade;
- new concrete development on former fields;
- river sandbanks;
- tree-lined colonies.

Heat also affects people unequally. Who is exposed depends on where they live, their age, and how much shade and greenery surrounds them.

City and district officials have three main tools today:
1. **IMD forecasts and warnings** for the district. These are essential, but they give one value for a whole city.
2. **Satellite land-surface-temperature maps.** These are a single snapshot around 10:30 in the morning, show surface (not air) temperature, and come with no forecast or uncertainty.
3. **Generic cooling advice** ("plant trees", "paint roofs white"), with no estimate of how much cooling a given measure buys in a given place, for how many people, at what cost.

None of these answers the planning questions: **where, for whom, with which measure, and how sure are we?**

## Measured context: Patna airport, 2016–2026

From the METAR record at Patna airport (VEPT), downloaded and quality-checked by UrbanClime's history module. Daily maxima come from half-hourly reports in whole °C, so the true peak can be slightly higher.

| Year | Days with max ≥ 40 °C | Hottest day (°C) |
|---|---|---|
| 2016 | 27 | 44 |
| 2017 | 19 | 43 |
| 2018 | 22 | 42 |
| 2019 | 38 | 44 |
| 2020 | 3 | 40 |
| 2021 | 0 | 38 |
| 2022 | 17 | 42 |
| 2023 | 40 | 44 |
| 2024 | 51 | 44 |
| 2025 | 13 | 42 |
| 2026 (to 8 Dec) | 12 | 41 |

- **Hot spells.** The longest runs of three or more consecutive days at or above 40 °C were 14 days in June 2023 and 10 days in June 2024.
- **Coverage.** Earlier years are omitted because too few reports exist before 2016.
- **One point only.** The airport is a single open site at the edge of the city. It cannot show how much hotter or cooler individual neighbourhoods are, which is the gap UrbanClime fills.

## Who needs the answer

| User | Question | UrbanClime output |
|---|---|---|
| Municipal planners and the Smart City office | Where should tree planting, cool roofs or parks go first? | Cooling Planner, Budget Optimizer, HVI |
| District disaster management (heat action plan) | Which neighbourhoods need cooling centres, water points and outreach in a heat spell? | HVI, Thermal Comfort, Heat Forecast, action-plan report |
| Health department | Where do young children and older residents face the highest heat stress? | HVI sensitivity component, UTCI exposure by class |
| Researchers and students | How good is a 100 m heat model, and where does it fail? | Validation Lab, error maps, open code and data |

## Constraints that shape the design

- **Free and open data only.** No paid imagery, and no login needed for the default real mode.
- **Runs on a laptop.** A full 24-hour city run takes seconds and a what-if takes well under a second.
- **Honest about uncertainty.**
  - Satellite thermal data exists only at ~10:20 IST on clear days.
  - Air temperature is checked against one station.
  - Street-level loggers are still to be deployed.
  - The app must say all of this, not hide it.
- **No fabricated numbers.** Unit costs for interventions are placeholders until the municipal schedule of rates is supplied, and every cost the app shows says so.
