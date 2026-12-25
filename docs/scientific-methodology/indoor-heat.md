# Heat in rooms

**What it is:** the temperature, sun, heating and cooling of every room, hour by hour through a year of [weather](weather.md).
Each room is one thermal zone, so every result is **an average over the room**. It can't show that a seat by the window is warmer
than the far corner, and the interface colours each room evenly for that reason.

[EnergyPlus](https://github.com/NatLabRockies/EnergyPlus/releases/tag/v26.2.0) version 26.2.0 does the calculation. Our part is the
model it is given, the shadows, and the measures made from its answers. Code: `services/api/worker/engines/energyplus.py`,
`exposure.py` and `energy.py`.

## What is shown

| Shown as | Unit | Meaning |
|---|---|---|
| Operative temperature | °C | Average of the air and the surfaces around you. Close to what people feel |
| Air temperature, radiant temperature | °C | The two halves of it. Never shown as one another |
| Relative humidity | % | From weather, people and cooling |
| Heat removed by cooling, heat added by heating | W | What a room needs to hold its setting. Not electricity |
| Sun's heat through windows | W | Sunlight that comes through the glass |
| Heat from people, lights and equipment | W | From each room's properties and hours of use |
| Too hot | h | Hours in use with an operative temperature above a limit, 30 °C unless changed. **Not** a comfort standard |
| Electricity | kWh | Lights, equipment, and heating and cooling divided by their efficiency |

## The model

- **Rooms** meet on the centre lines of walls. Floor area and air volume are those inside the walls. Where two rooms touch,
  heat passes between them through the wall, floor or closed door.
- **Walls, roofs and floors** use the design's own layers, with their heat storage. Glass uses its U-value and solar gain.
- **Ground:** floors on the ground use EnergyPlus's Kiva model of the soil. Buried walls use a simple rule from ASHRAE 90.1.
  The soil starts the year as if the room had been as warm as the outdoor air of the month before, kept within its heating and
  cooling settings. Without this, EnergyPlus starts from the machine's settings alone. Up to version 1.0 of our model, that put a
  ground-floor room with only cooling about 9 °C too cold on 1 January. It recovered within three weeks, and a year's cooling
  changed by about 1%. Studies made before then keep their results and say 26.2.0 without a model number: run them again.
- **Hours of use** for each kind of room are our own starting values, not a survey or a standard. People change them in the form.
- **Windows** open while a room is in use, is above 24 °C and is warmer than outside, and bring in a chosen number of air
  changes. Rooms with cooling keep them shut.
- **Machines** always manage to hold the setting, at one efficiency all year.
- **Clocks:** hours of use follow the clock on the wall, while weather keeps its own.

## Our own shadows

EnergyPlus gives up on shadows when many things lie behind one another. Ten trees were enough to halve a window's sun by mistake.
So we work out how much of each outside surface is in the sun, every quarter of an hour, with the exact shadows used for
[direct sun](direct-sun.md), and how much of the sky it sees. EnergyPlus is given both as thin sheets in front of each surface that let through
that share. In its input, `model.epJSON`, outside walls therefore stand apart from each other: it is a description for the
engine, not a picture of the building.

Shadows are calculated for every seventh day and interpolated, at 16 to 100 points on each surface. This relies on how version
26.2.0 reads the sheets, so the version is pinned and tests guard it.

The largest study, 100 rooms among 105 neighbours, took 56 seconds and 1.2 GB of memory in the worker's container.

## What was checked

**ASHRAE Standard 140** is the usual test for programs like this. Its cases are simple buildings that many programs have calculated.
Our whole chain, from a design to a result, falls inside the published range for each case tried:

| Case | Heating, MWh | Range | Cooling, MWh | Range |
|---|---|---|---|---|
| 600, light walls | 4.01 | 3.99 to 4.50 | 5.93 | 5.43 to 6.16 |
| 620, windows east and west | 4.20 | 4.09 to 4.72 | 4.08 | 3.84 to 4.40 |
| 900, heavy walls | 1.53 | 1.38 to 1.81 | 2.44 | 2.27 to 2.71 |
| 920, heavy, east and west | 3.15 | 2.96 to 3.61 | 2.78 | 2.55 to 3.13 |

| Left to itself | Highest, °C | Range | Lowest, °C | Range | Average, °C | Range |
|---|---|---|---|---|---|---|
| 600FF, light | 63.7 | 62.4 to 68.4 | −11.8 | −13.8 to −9.9 | 25.6 | 24.3 to 26.1 |
| 900FF, heavy | 44.1 | 43.3 to 46.0 | 1.8 | 0.6 to 2.2 | 25.4 | 24.5 to 25.7 |

The ranges come from [published results](https://www.trane.com/content/dam/Trane/Commercial/software/trace-3d-plus/TRACE3DPV5-10-57_Std140-2020Results.pdf)
for the 2020 edition. We don't own the standard itself, so the layers of the heavy walls were entered from memory of it. This is
our own check, not a certificate. The weather file is from [BESTEST-GSR](https://github.com/NatLabRockies/BESTEST-GSR).

| Other checks | Result |
|---|---|
| Steady heat loss, against a hand calculation from U-values and air changes | Within 1% |
| Heat lost through a floor on the ground, against the formula in ISO 13370 | Within 20% |
| Sun on a window with a city, 10 trees and 100 trees around, against exact shadows | Hourly errors mostly below 0.07 of the unshaded sun, worst 0.15 |
| Overhangs, fins, deep walls, blinds, frames, neighbours, hours of use, cooling, airing | All change the result the right way |

Nothing has been compared with a thermometer in a real room, so results are `benchmarked`, not `field_validated`.

## Left out

- Air moving between rooms, furniture, and wind or window size when airing. Doors are closed.
- Moisture from cooking, washing and walls.
- The limits of real machines, and their lower efficiency on hot days.
- The soil of this site: values are from EnergyPlus's manual, with no ground water.
- Nearby trees, and nearby buildings with no recorded height. Each result lists how many were left out.
- The U-value used for uPVC frames (2.2 W/m²K) is often quoted from ISO 10077-1. We haven't been able to confirm it.

## Why not OpenStudio

The specification names EnergyPlus and OpenStudio. OpenStudio is a toolkit for writing EnergyPlus input and running it. Our exporter
writes that input directly, so OpenStudio would add a large dependency and no calculation. It becomes worthwhile if customers need
`.osm` files, or detailed heating and cooling systems.
