# Heat outdoors

**What it is:** how hot it feels to stand at each spot on a plot, hour by hour through one day of [weather](weather.md).
[SOLWEIG](https://github.com/UMEP-dev/solweig) 0.1.0b106 does the calculation. Our part is the site it is given and the measures made
from its answers. Code: `services/api/worker/engines/outdoor.py` and `services/solweig/run.py`.

## What is shown

| Shown as | Unit | Meaning |
|---|---|---|
| How hot it feels | °C, UTCI | Air, sun, warmth from surfaces, humidity and wind together, for someone walking at 4 km/h |
| Mean radiant temperature | °C | Sun and warmth from every direction, as one number. Often far above the air temperature |
| Shade | % | Direct sun kept off, in the middle of the hour |
| Sunlight reaching the ground | W/m² | Direct and scattered, averaged over the hour |
| Hours of strong heat stress | h | Hours in the day with a UTCI of 32 °C or more |

**Surface temperature is not shown.** SOLWEIG doesn't give it, and none of these numbers may stand in for it. PET isn't offered either.
UTCI is only defined for some conditions. Outside them the map is left blank and the result says so.

## The model

- **Heights:** the site becomes a grid of square cells, 0.5 to 10 m wide, with the height of what stands on each. Buildings, walls,
  hedges and blocks come from the design. Nearby buildings within 100 m come from the [surroundings](../architecture/overview.md#open-data).
- **Trees** are rounded crowns with open space below. So are canopies, carports and storeys that jut out, which let no light through.
- **Ground:** each surface keeps the design's own reflectance and emissivity. How warm it gets follows SOLWEIG's curve for paving,
  asphalt, grass, soil or water. Ground without a drawn surface is what the person chose in the form.
- **Weather** is the same everywhere on the site, and wind is kept within the 0.5 to 17 m/s that UTCI is made for.
- **The day** is the one asked for, or the one with the highest average air temperature. It is a day of the weather file's own clock,
  and hours are named by the clock on the wall.

Version 0.1.0b106 ignores a surface's own reflectance whenever ground kinds are given, though its documentation says otherwise.
`run.py` corrects that, and a test guards it. The version is pinned.

## What was checked

| Check | Result |
|---|---|
| Mean radiant temperature measured at Gustav Adolfs torg, Gothenburg, 43 hours on 3 days in 2005 and 2006 | Typical error (RMSE) 3.7 °C, on average 1.8 °C too warm, r² 0.97 |
| SOLWEIG's shadows against our exact ones, for a turned building, a tree, a canopy and a thin wall | 1 m cells: 0.3 to 2.7% of cells differ. 0.5 m cells: 0.6 to 1.7% |
| UTCI against a [published table](https://github.com/FedericoTartarini/validation-data-comfort-models) | Within the table's own 0.1 °C |
| Sunlight on open ground against the weather file | Equal |
| Shade, trees, darker and lighter ground | All change the result the right way |

A plot of 198 by 198 m with 1 m cells, 20 buildings and 64 trees took 11 seconds and 430 MB in the worker's container.

SOLWEIG's authors [report](https://github.com/UMEP-dev/solweig/blob/main/VALIDATION.md) errors of 3.3 to 4.9 °C for the same square. The field data isn't stored here:
`infrastructure/solweig-field.sh` downloads it and checks its SHA-256.

**Gothenburg is cool. Nothing has been compared with measurements in Patna or anywhere hot**, so results are `benchmarked`, not
`field_validated`. Use them to compare designs and places on a plot, more than as exact temperatures.

## Left out

- **Wind around buildings, and air cooled by plants, soil or water.** A lawn or pool looks better here only because it warms less.
  These need ENVI-met, below.
- The heat of a canopy's own underside, so the space below sheet metal is hotter than shown.
- Different walls: all reflect 20% of sunlight and warm in the same way.
- Different trees: all crowns let the same share of light through, their average by area. A result says when that matters.
- Slopes, tree trunks, window overhangs and fins, and things under 1 m or smaller than a cell. A result counts the small ones.
- Nearby buildings without a height, trees without a size and roads without a width. Results say so.
- Shadows while the sun is less than 3° high.

## ENVI-met

ENVI-met also models airflow, humidity and cooling by plants. It is a commercial program for Windows, so it can't run here, and nothing
we show pretends to be its result. Each study instead offers `site.INX`, an ENVI-met area file with the heights, ground and position
of the site. **We have not been able to open that file in ENVI-met.** Trees are listed in its description, because ENVI-met
needs a species for each.

To run ENVI-met from UrbanClime, this is missing:

1. a licence that allows running it on a server, and a Windows computer with ENVI-met installed
2. a worker there that starts `envicore_console.exe`. The [manual](https://envi-met.info/doku.php?id=apps%3Aenvimet_core) gives a workspace, project and
   simulation file as its input, and we'd have to confirm the form of the command for the licensed version
3. a writer for that simulation file (`.simx`) from our weather
4. a species for each tree in the design
5. a reader for its results (`.EDX` and `.EDT`)

## Licence

SOLWEIG is under GPL-3.0, so `services/solweig` is too. It is a separate program: the worker starts it and exchanges files with
it, and nothing else in the repository imports it. **Have a lawyer confirm that this is enough before selling the service.** It is the
one engine that can be left out: without its image, only this study stops working.

## Sources

- Lindberg, Holmer and Thorsson (2008), [SOLWEIG 1.0](https://doi.org/10.1007/s00484-008-0162-7), International Journal of Biometeorology
- Lindberg and others (2018), [Urban Multi-scale Environmental Predictor (UMEP)](https://doi.org/10.1016/j.envsoft.2017.09.020), Environmental Modelling & Software
