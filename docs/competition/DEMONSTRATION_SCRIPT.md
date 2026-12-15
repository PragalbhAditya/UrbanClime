# Demonstration script

Two timed scripts (3 and 5 minutes), the preparation that makes them reliable, and a fallback. The scripts use **real Patna data** for 2024-06-09 (run `8680bfd3f907`), the hottest modelled day. The figures quoted are what the app shows for that run (see [IMPACT_ASSESSMENT.md](IMPACT_ASSESSMENT.md)). If a figure on screen differs (for example after re-running the model), **say what is on screen**, not what is written here.

## Preparation (30 minutes before)

1. **Use a local copy.** Run from a folder outside iCloud or Dropbox (see the README).
2. **Start the app on real data:** `make serve MODE=real`, then open http://localhost:5173. The header badge must read **Real data**.
3. **Warm the caches.** Open each module once on 2024-06-09: Overview, Heat Atlas, Heat Vulnerability, Thermal Comfort, Budget Optimizer, Validation Lab. The first HVI and error-map loads take a few seconds; after that they are instant.
4. **Budget Optimizer.** If it shows **Prepare and find plans**, run it once for 2024-06-09, 14:00 (about 90 s). After that, plans come back in about a second.
5. **Heat Forecast.** Click **Compute the outlook** (or **Refresh the outlook**) if there is internet; it takes about 2 minutes. The station history is already cached; otherwise use **Download the station record** once (about 12 minutes).
6. **AI assistant.**
   - For Claude answers, sign the server in first (`ant auth login`, or `ANTHROPIC_API_KEY` in the shell running `make serve`).
   - Otherwise the rule engine answers, which works offline.
7. **Display.** Use the dark theme (the default; the switch is at the bottom of the sidebar) on a projector and set browser zoom to 90 %.
8. **Base map.** Tiles need internet. Without it the heat layers still work on a blank background.

## 3-minute script

| Time | Screen | Say |
|---|---|---|
| 0:00 | **Overview**, 2024-06-09 | "UrbanClime maps Patna's heat every hour at 100 m, from free satellite, weather and population data. This is 9 June 2024, the hottest day we modelled. Every number here is computed for this run; the run ID is at the bottom." |
| 0:25 | **Heat Atlas**: drag the hour slider from 06:00 to 15:00 to 22:00 | "Surface temperature through the day. The model is physics, calibrated to Landsat, so we see 3 p.m. and 10 p.m., when no satellite passes. Notice the hottest surfaces are dry fields and sandbanks, not the old city. That is the known pre-monsoon daytime cool island." |
| 0:55 | **Heat Vulnerability** → click the top zone | "Hot is not the same as at risk. The HVI combines heat, how many people live there, how many are young children or older, and how little shade and greenery there is. Its top zones are dense central blocks, like this one, with about 8,400 residents. It stays in the top 20 in 99 % of our sensitivity runs. The recommended first action is cool roofs, because roofs cover over half the block." |
| 1:35 | **Cooling Planner**: draw over that block, Cool roofs, Run, toggle Before / After / Change | "Planners can test a measure. Cool roofs here cool the surface by about 2 °C, with a range. Air cooling is only a few hundredths of a degree, because local measures mostly cut radiant heat. We show that honestly instead of inflating it." |
| 2:10 | **Budget Optimizer**: ₹5 crore, switch plan tabs | "Given a budget, an exact optimiser returns four plans. The equity plan sends 82 % of the cooling to high-vulnerability areas for almost the same total cooling. The water-wise plan uses a quarter of the water. Costs are placeholders until we get the municipal schedule of rates, and the app says so." |
| 2:40 | **Validation Lab** | "And we test everything on satellite days the model never saw. The pattern of heat is right to about 1.6 °C, half the error of a land-cover baseline. The absolute level is off by 3.5 °C on some days because of weather-input errors, which misses our 2.5 °C target. We report it." |
| 2:55 | — | "Free data, a laptop, honest numbers: a tool a heat action plan can actually use." |

## 5-minute script (the full demonstration sequence)

| # | Time | Action | Point to make |
|---|---|---|---|
| 1 | 0:00 | **Heat Atlas** opens on Patna | 100 m grid from Danapur to Patna City. Real-data badge. Provenance (run, sources, model version) under every panel. |
| 2 | 0:20 | Header: select the historical date **2024-06-09** | 16 real Landsat days, March–June 2021–2025. Four of them were never used for fitting. |
| 3 | 0:35 | Drag the hour slider; switch **Surface temperature** ↔ **Air temperature (2 m)** | Surface vs air temperature are different quantities: surface reaches about 48 °C in dense blocks at 14:00, air about 43 °C. The legend states the measured error. |
| 4 | 1:05 | **Heat Vulnerability** | Four components, adjustable weights (move one slider and the map updates). Categories are relative to Patna. 128 zones with 1.7 million residents are High or Very high. Main-driver map. |
| 5 | 1:40 | Click the top zone in the table | The map flies to it. Its detail shows the components, the main driver, 99 % rank confidence and a recommendation. |
| 6 | 2:00 | Its population exposure: zone detail, then **Thermal Comfort**, click a street in it | Residents and under-5/older counts. UTCI in sun vs shade at that spot: shade drops one heat-stress class. At 14:00 every resident is in "extreme" heat stress in sun. |
| 7 | 2:35 | **Cooling Planner**: Plant trees, draw over the zone, Run | Exact re-run of only the edited cells, under a second. Surface and air change with low–high range, residents benefiting, added water, placeholder cost, upkeep. |
| 8 | 3:05 | Toggle **Before / After / Change**; drag the hour | Cooling by hour. The published comparison is labelled by metric (surface vs air). Trees cool the surface by day while the afternoon air barely changes; drag to night and the model's air is up to about 0.7 °C cooler in the planted cells, from the fitted night term (not validated). |
| 9 | 3:30 | **Budget Optimizer**: ₹5 crore, compare the 4 plan tabs; click an allocation row | Exact integer programme over every zone and measure. Trade-offs: equity 82 % vs max-cooling 66 % of cooling in high-HVI cells; water-wise uses 98 vs 419 m³/day. Costs are labelled placeholders. |
| 10 | 4:05 | **Reports** → *Report for*: the zone from step 5 → *Print or save as PDF* | "Patna Heat Action Intelligence" for that zone: 14 sections, every figure with its run ID. |
| 11 | 4:25 | **Validation Lab** | Held-out split; ablation (priors → calibrated → ML → served); baselines (1.60 vs 3.26 vs 3.62 °C); error map; uncertainty and data quality as separate maps. **Limits**: absolute Ts 3.5 °C misses the 2.5 °C target; night and street-level air temperature are not validated yet; loggers are the next step. |
| — | 4:55 | Close | "Everything you saw is reproducible from free data with one command, and every number traces to a run." |

**Optional, if time allows:**
- **AI Intelligence:** ask *"Which zones are hottest this afternoon, and how sure is the model?"* The answer cites the run ID, and the app notes that the citation was checked against the facts.
- **Heat Forecast:** the outlook carries its "not an IMD warning" label, and the airport record shows 51 days ≥ 40 °C in 2024.

## Fallback plan

| Problem | Do this |
|---|---|
| No internet | Real mode still works from the cache; only base-map tiles and the forecast update need internet. Skip the forecast. |
| Real data missing or broken on the demo laptop | `make serve`, which runs sample mode. **Say clearly: "This is the synthetic demo city; numbers are not Patna results."** The SYNTHETIC banner stays on screen. |
| No Python at all | `make demo`: the in-browser demo, with Atlas, Planner and basic validation (synthetic). |
| Optimizer shows "Prepare and find plans" | Click it (about 90 s on real data). Meanwhile, show the Planner. |
| Assistant has no credentials | The rule engine answers; it says "Rule-based mode". Grounding and citations work the same way. |

## Do not say

- "Accurate to 1.6 °C" without "for the spatial pattern". The absolute error is 3.5 °C.
- "Validated" about night-time maps, street-level air temperature, comfort, what-if magnitudes or the forecast.
- Any rupee figure as a cost estimate. The costs are placeholders.
- "Heat warning" about the outlook. It is model output, not an IMD warning.
- Anything implying a partnership, pilot or endorsement. None exists.
