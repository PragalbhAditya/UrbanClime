# Daylight in rooms

**What it is:** light from the sky and sun that reaches a level plane in a room, 0.8 m above the floor unless changed, with
every reflection. It is light for eyes, in lux. It says nothing about temperature or heat, and it is not the same as
[hours of direct sun](direct-sun.md), which is only geometry.

[Radiance](https://github.com/LBNL-ETA/Radiance) does the calculation. Our part is the geometry, materials, sky and units it
is given, and the measures made from its answers. Code: `services/api/worker/engines/radiance.py` and `daylight.py`.

## The model

- Storeys with a room being studied are written in full: walls with their real thickness, sills and reveals, glass, a 6 cm
  frame, floors and ceilings. Everything else that stands in the light is a solid block; tree crowns let part of it through.
- Glass uses the visible transmittance of its construction. Reflectances (ceilings 70%, walls 50%, floors 20%, ground 20%,
  buildings outside 30%) are common design values, **not** taken from the design's materials. People can change them.
- Light is followed for 4, 6 or 8 bounces (quick, standard, fine). Quick results move by about 2% by chance, and were 10%
  too low in a test room with very light walls.

## One moment

The sky is the CIE clear sky with sun, or the CIE overcast sky, drawn by `gensky`. For an overcast sky the result includes the
**daylight factor**: light indoors as a share of light on open ground.

`gensky` turns light into Radiance's units with 203 lumens per watt for the sky and 208 for the sun, but Radiance turns it back
with 179. Left alone, that makes every result 12 to 14% too low, so we scale it back.

**Glare** is the daylight glare probability from `evalglare`, for someone in the middle of the room, eyes at 1.2 m, facing the
largest outside window. Below 0.35 it is hard to notice, below 0.40 noticeable, below 0.45 disturbing, and above that
intolerable. Another seat or direction gives another answer.

## Working hours of a year

Each point sees 145 patches of sky, worked out once. Every hour's sky is then those patches with that hour's brightness from
the [weather file](weather.md), by the Perez model. The sun is taken out of the patches and calculated in its exact place.

| Shown as | Usual name | Meaning |
|---|---|---|
| Enough daylight to work by | Daylight autonomy | Share of working hours with 300 lux or more |
| Enough light, for a room | sDA 300/50% | Share of floor with that for at least half the hours |
| Strong direct sun indoors | | Working hours with more than 1,000 lux straight from the sun |
| Strong sun, for a room | ASE 1000/250 | Share of floor with more than 250 such hours |
| Useful daylight | UDI | Share of working hours from 300 to 3,000 lux |

Hours run from 8:00 to 18:00 every day unless changed. **These are not LM-83 certificates:** that method closes the blinds when
the sun comes in. Here blinds always stay open, so sDA comes out higher than a certificate would show.

## What was checked

| Check | Result |
|---|---|
| Skylight through a window at each point, against a separate integration of the CIE sky with Fresnel's equations | Within 1% on average, with and without a frame |
| Outdoor light against the formula of the CIE overcast sky | Within 1% |
| Where the patch of sun falls, morning, noon and afternoon, against trigonometry | Within 6 cm in the morning and afternoon, 12 cm at noon |
| The yearly method against single hours with their sky drawn exactly | Room averages within 12% |
| Outdoor light in the yearly method against the sunlight in the weather file | 90 to 130 lumens per watt, the usual range for daylight |
| Overhangs, trees, neighbours, storeys above and each reflectance | All change the result the right way |

Nothing has been compared with a light meter in a real room, so results are `benchmarked`, not `field_validated`.

## Left out

- Furniture, people, curtains, blinds and dirt on the glass. Doors are closed.
- Colour: surfaces reflect all colours equally.
- Hills, nearby trees, and nearby buildings with no recorded height. Each result lists how many were left out.
- Clouds in the clear sky of a single moment. The yearly method uses the real sunlight of each hour.
