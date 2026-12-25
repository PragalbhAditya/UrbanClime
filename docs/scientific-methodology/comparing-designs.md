# Comparing designs and suggesting changes

**What it is:** up to six designs of one project side by side, a way to choose between them, and suggestions for what to try next.
Nothing on the page is a new calculation of climate. Every climate number comes from a finished simulation of that exact design.
Code: `services/api/app/comparison.py`, `services/api/app/advice.py` and `apps/web/src/features/comparison/`.

## When results may stand side by side

Two results are compared only when all of this is the same:

- the settings of the study, such as dates, hours of use, efficiencies and spacing of points
- the content of the weather file
- the plot, and the surroundings if the study includes them
- the simulation program and its version

A checksum of the first three is stored with every run. If a project has runs under several sets of conditions, the page uses the set that
covers most of the chosen designs. A design that was changed after its run, or was run differently, shows "Not known" and what
differs. One button runs the same study, with the same settings, for the designs that lack it. Daylight is studied in the same rooms,
or in all rooms people spend time in when a design has none of those.

## What is compared

| From | Shown |
|---|---|
| The drawing | Floor area, share of the plot built on, green share, trees |
| Prices you enter | Construction cost, upkeep, electricity bill |
| Heat in rooms | Time too hot, hottest hour, cooling, heating, electricity |
| Daylight through a year | Floor with enough daylight, time with useful daylight, floor with too much direct sun |
| Heat outdoors | How hot it feels in the hottest hour, hours of strong heat stress, shaded ground |
| Sun and shadows | Shade in the garden and on the parking, direct sun on walls and roofs |

- Time too hot and daylight are averages over the rooms people spend time in, by floor area. Bathrooms, stores and corridors are left out.
  Energy covers every room.
- Shade in the garden and on the parking is the average over all moments of the study with the sun up.
- A wall between two rooms counts half for each room's construction. Openings are taken out of walls. A roof is only what no storey
  covers. Ground under a building isn't green. What stands outside the plot is named, and isn't counted as built on it.

## Costs

The app has no prices. A construction cost shows only when **everything** in a design has a price, and names what lacks one. It is
amount times price and nothing else: no structure, foundations, services, labour, tax or changes over time, unless they are in the
prices you give. Upkeep covers only the things you gave a yearly price.

## Choosing

There is no score. You pick the goals, and one design beats another only when it is at least as good on every goal and better on one.
The designs nobody beats are the real choice between goals (a Pareto front). Three rules are our own judgement:

- Differences under 1 % count as the same.
- A design that breaks one of your limits can't beat another.
- A design with a missing result isn't judged.

Limits, such as the smallest room or the share of a plot built on, are entered by you. **They aren't building rules, and nothing here checks
a design against the law or for safety.** That takes a qualified architect and a structural engineer.

## Suggestions

Suggestions are rules, not results, and the page says so. Each names what it found in the design, what it should bring, what it
costs in return, and how sure that is. It never predicts a number. "Make this design" saves a copy with the one change, and
simulating the copy shows what the change does.

| Suggestion | When it appears | What it makes |
|---|---|---|
| Shade the windows | Window toward the noon sun without a 0.3 m overhang, or toward east or west without overhang and fins | 0.6 m overhangs, and fins to the east and west |
| Insulate the roof | Roof over a used room above 1.0 W/(m²K) | 75 mm of polystyrene |
| Paint the roof white | Roof that takes in 60 % of sunlight or more | A white coating that takes in 37 % |
| Better glass | Glass that lets in 0.6 of the sun's heat or more | Low-e double glazing |
| Turn the building | More glass to the east and west than to the north and south, and it fits when turned | A quarter turn |
| Plant trees | Crowns over less than 30 % of the lawn and garden | Up to 12 trees, 5 m apart, 3 m from buildings |
| Roof over the parking | Less than half shaded | A canopy |
| Widen windows | A daylight study found under 55 % of the floor well lit | Windows up to half as wide again |
| Give rooms a window, let air pass through | No window, or windows on one side only | Only advice |

The thresholds are ours, except 55 %, which IES LM-83 calls nominally accepted. The white coating has the least reflectance (0.63 after three years)
and emittance (0.75) that [California's 2025 Energy Code](https://www.energy.ca.gov/2025-nonresidential-cool-roofs) accepts for low-sloped roofs.
Wind isn't simulated, so nothing can show how much air passing through helps.

## What was checked

| Check | Result |
|---|---|
| Amounts for the example house | Equal to a hand count, among them shared walls, covered roofs and basements |
| Two designs simulated separately with the real solar engine | Compared, and the shaded parking is the one with more shade |
| Heat in rooms for a house and its copy with an insulated roof, in a browser with EnergyPlus | The copy is cooler in its hottest hour |
| Every design a suggestion makes | Can be built by the studio's rules, and nothing but the change differs |
| Different weather, dates, version, plot or surroundings | Never compared |

## Left out

- **Finding a design by itself.** No optimisation such as NSGA-II runs yet. The choice is between designs that people made.
- Text written by a language model. All sentences come from the rules above.
- Lifetime cost, carbon in materials, and prices from any list.
- Uncertainty. A small difference between two designs may be smaller than the error of the method, whose size is in each study's own page.
