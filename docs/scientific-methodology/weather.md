# Weather

Simulations of a whole year need weather for every hour. A project can hold several sets, and each keeps its source, place,
distance from the plot, clock and checksum. A job stores which set it used, and stops if the file has changed since.

| Source | What it is |
|---|---|
| NASA POWER, one real year | Modelled from satellites and weather reanalysis. **Not measured at the site** |
| An EPW file uploaded to the project | Whatever its maker says it is. We check that it is complete, in order and physically possible |

## NASA POWER

- One value covers an area tens of kilometres across. The extra heat of a city doesn't show, and neither does a river.
- It is one real year, not a typical year made from many. Try several years before drawing conclusions.
- Hours are averages from one whole hour of UTC to the next. EPW files need a clock a whole number of hours from UTC, so for
  India (UTC+5:30) the file runs on UTC+5. The sun is then exactly where it should be, and working hours are still counted on
  Indian clocks. NASA's own EPW export says UTC+5:30 over hours that fit UTC+5, which would move the sun by half an hour.
- 29 February is left out, because the engines expect 8,760 hours. A year with gaps is refused, never filled in.
- In the 2025 data for Patna, sunlight on the ground is 1,606 kWh/m² over the year, while its direct and diffuse
  parts add up to 1,507. The values are kept as they came.

We send NASA the plot's position rounded to 0.1°, about 10 km, and the year. Nothing else.

NASA [asks to be credited](https://power.larc.nasa.gov/docs/referencing/) in any publication, with the service's version and the
day the data was fetched. Each weather set keeps both, and shows NASA's own wording.

## Still missing

A typical year for Indian cities, measured weather from a station, and the city's own heat. [PVGIS](https://joint-research-centre.ec.europa.eu/photovoltaic-geographical-information-system-pvgis_en)
offers typical years but was closed for maintenance in December 2026.
