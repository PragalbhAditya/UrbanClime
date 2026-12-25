# Heat across a city

A city heat study shows which parts of an area have hotter ground, what covers them, how many people live there and what changed. The initial area is Patna, but any place between 60° south and
north works. The code is in [`worker/engines/city.py`](../../services/api/worker/engines/city.py) and [`landsat.py`](../../services/api/worker/engines/landsat.py).

**It is the temperature of surfaces, not of the air**, seen from above on clear mornings. The two are never mixed: stations measure air, and the page shows them in their own column.

## Sources

| Data | Used for | Size | Licence |
|---|---|---|---|
| [Landsat 8 and 9, Collection 2 Level-2](https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-temperature) by USGS and NASA | Surface temperature, vegetation (NDVI), built-up index (NDBI), water | 30 m; the thermal camera sees 100 m | No restrictions. Credit "USGS/NASA Landsat Program" |
| [ESA WorldCover 2021](https://esa-worldcover.org/en/data-access) | Land cover | 10 m | CC BY 4.0 |
| [High Resolution Settlement Layer](https://registry.opendata.aws/dataforgood-fb-hrsl/) by Meta and CIESIN | Residents | 30 m | CC BY 4.0 |

Landsat is read through [Microsoft's Planetary Computer](https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2). We couldn't read its terms of use or its limits on requests, because that page only
shows in a browser. **Read them before serving customers.** Every address is a setting.

## Method

1. Find the passes in the chosen months and years, on the one track that covers the area best, so that every image is taken at the same time of day.
2. Leave out cloud, cloud shadow, thin cirrus and snow by USGS's quality band. A pass must show 60% of the area. The clearest eight are used, spread over the years.
3. On each pass, subtract the median of the area's land. What remains is how much hotter or cooler a place is than typical land that morning.
   Passes are compared where both could see (Tukey's median polish), so clouds over one part don't make the rest look hotter.
4. Take the median over the passes, then the average over cells of 480 or 960 m. Water is left out.
5. Add the land cover and residents of each cell.
6. **History:** the same for earlier years. A change is called clear at 1 °C or more that also stands out from the differences between passes, with a limit on false alarms over all cells
   (Benjamini and Hochberg, 5%).
7. **Where to look first:** cells that are at once in the hottest, the most populated and the least green quarter of lived-in cells. From 300 people per km², a cell counts as lived in.

Every study keeps its images, versions, formulas, assumptions and limits in `dataset.json`, and its layers as GeoTIFF, GeoJSON and CSV.

## How far to trust it

**Against another satellite.** We compared the Patna study (March to May, 2024 to 2026) with NASA's MODIS on Terra, over the same months, in 400 cells of 1 km.

| Compared with | Agreement of the pattern |
|---|---|
| MOD21, which measures how well each surface gives off heat | r = 0.86 |
| MOD11, which assumes it from the type of ground | r = 0.42 |
| The two MODIS products with each other | r = 0.62 |
| Our map mirrored, as a check of the check | r = 0.04 and −0.03 |

- The pattern agrees well with MOD21 and only weakly with MOD11. Around Patna the hottest cells are bare fields and sandbanks, where an assumed emissivity is most easily wrong. That is our likely
  explanation, not something we have shown. Landsat and MOD21 both rest on measured emissivity, so they aren't fully independent of each other.
- Contrasts in our map are about twice as strong. MODIS sees 1 km at best and more at the edges, which blurs them.
- **The level is less certain than the pattern.** On seven mornings that both saw, MODIS (MOD11) read 0.8 to 6.0 °C less, 4.2 °C on average. It passed 10 to 80 minutes earlier, while the ground was warming, which
  explains only part of it. USGS gives about 2 °C as the error of one of these temperatures. That is why the page leads with differences from typical land.

**Not checked:** against thermometers on the ground, in any city.

## Limits

- One time of day, about 10:20 in Patna. In the afternoon and at night the order of places differs. Water and heavy buildings change most.
- Emissivity comes from images of 2000 to 2008. Places built up since can be off, and metal roofs look cooler than they are.
- Land cover is of 2021 and right for about 77% of places worldwide. Residents are modelled, not counted, and not split by age or income.
- If a whole area warmed alike, the history doesn't show it.
- "Where to look first" is a way to sort places. It isn't an assessment of risk to health.
- At most 40 × 40 km, and not across the 180° meridian.
