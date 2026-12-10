# Limitations

What UrbanClime cannot do, or cannot yet claim. Each limitation is also stated inside the app where it applies (legends, notes, the assistant's "limits" answer, the action-plan report).

## Accuracy

1. **Absolute surface temperature misses the design target.**
   - Held-out RMSE is 3.53 °C against a 2.5 °C target.
   - The error is mostly one offset per day from the weather inputs (ERA5 air temperature, radiation, haze), reaching −4.5 °C on some days.
   - The spatial pattern is much better (1.60 °C).
   - Use the maps for *where* and *how much hotter than elsewhere*, not for absolute degrees on a given day.
2. **Air temperature misses its target narrowly.** RMSE is 1.67 °C against 1.5 °C, on one airport station. How air temperature varies across neighbourhoods is **not validated** until street-level loggers are deployed.
3. **Night is modelled, never observed.** Landsat passes only at about 10:20 IST. The model has no anthropogenic heat (traffic, AC exhaust) and no street-canyon radiation trapping, so night-time air heat islands are probably underestimated.
4. **Thermal comfort is computed, not measured.**
   - UTCI and PET come from modelled temperatures and reanalysis wind, humidity and radiation.
   - Wind is the 10 m value from the forcing, not street-level wind, so canyons and courtyards are not resolved.
5. **The reference itself has error.** Landsat surface temperature is accurate to about 1–2 K, and more in hazy, humid air. Accuracy cannot be proven tighter than that.

## Resolution and scope

6. **100 m is neighbourhood scale.** It cannot show the street, the courtyard or the building. Inputs coarser than 100 m (weather, Landsat thermal) are not resolved more finely by resampling.
7. **One calibrated city.**
   - Patna's parameters are fitted on 12 pre-monsoon days of 2021–2025.
   - Other seasons (monsoon, winter) are not calibrated.
   - "Model this view" elsewhere uses Patna's parameters and says "not validated here".
8. **Zones are 1 km blocks, not wards.** No open, current ward GeoJSON for Patna's 75 wards was found; the code accepts one.

## Interventions and optimiser

9. **What-if effects are model estimates, not guarantees.**
   - Every effect has a low–high range and a published comparison.
   - Effects larger than a neighbourhood, such as boundary-layer or regional circulation changes, are ignored. Large edits are flagged as low confidence.
10. **Daytime air cooling from local measures is small in this model.**
    - On real data the fitted air coupling is weak (γ = 0.17). A 1 km² cool-roof programme cools the surface by about 2 °C but the 2 m air by about 0.04 °C in the afternoon.
    - Measures that replace paving with vegetation lower the modelled night-time air temperature by up to about 0.7 °C in the treated cells, through the fitted urban night term, which falls as impervious cover falls (trees over R05-C15: −0.7 °C at 20:00–04:00, ±0.00 °C at 10:00–14:00). That night effect comes from a term fitted to built density at the airport, not from measurements of a greened area, so it is not validated.
    - This may underestimate local air cooling, because the coupling is fitted to an open airport site. Street-level loggers inside a treated area would settle it.
11. **Costs are placeholders.** The unit costs in `config.yaml` are illustrative, not sourced. Every cost in the app says so. Replace them with the municipal schedule of rates before any budgeting.
12. **Benefits are counted at one hour of one day.** They are modelled counts of affected residents, not health outcomes. Rain-fed greening and depaving cool little in the dry pre-monsoon season, and the model shows that.

## Vulnerability and population

13. **The HVI is relative and partial.**
    - Categories are quintiles within Patna on the chosen day; the index is not a probability of illness or death.
    - It omits access to cooling, income, housing quality and health status, because no reliable 100 m data exists.
    - Under-5 and older residents come from one combined layer.
14. **The population data is modelled too.**
    - Meta HRSL (2015–2020, census-based) cannot separate "nobody lives here" from "no data", so population is not scored for data quality.
    - "Older" means 60+ in HRSL and 65+ in WorldPop.

## Forecast and history

15. **The outlook is not a warning.**
    - It is UrbanClime model output from a public forecast blend, physics only, and its skill has not been scored.
    - It is not an official warning. Official heat warnings come from the IMD and BSDMA.
16. **The station history is one point.**
    - Patna airport METAR gives half-hourly whole degrees, so daily maxima can miss the true peak slightly.
    - Coverage is sparse before 2016.
    - Corrupt upward spikes are filtered out, as described in DECISIONS 85.

## Software

17. **Most modules need the server.** The in-browser demo covers the Atlas, the Planner (four measures) and basic validation.
18. **Some steps need internet.** Real-data acquisition, the forecast and the history need internet once. After that, real mode works offline, except for base-map tiles.
19. **The assistant can be unavailable.** With Anthropic credentials it depends on the API being reachable. Without them, or if the API is unavailable, a rule-based engine answers from the same facts and says so.
