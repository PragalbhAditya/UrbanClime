# Scene model

A design is one JSON document. `services/api/app/scene.py` defines it, checks it and measures it. The web app and
every simulation read the same document, so no engine works from a different building than the one on screen.

## Coordinates

- Metres. X points east, Y points to true north, Z points up.
- The origin is a longitude and latitude, fixed when the design is created (the middle of the plot).
- A building has a position, a rotation (degrees anticlockwise) and the height of its ground floor. Its rooms are
  drawn in the building's own axes, so turning a building changes one number.

## Buildings

- Storeys follow one another. Level 0 is the ground floor and negative levels are basements. Height is measured
  from floor to floor.
- A room is a closed outline of walls, listed anticlockwise. Lengths run along the middle of each wall.
- What lies on the other side of a wall is worked out from the geometry (`stretches`) and never typed in. One
  wall can be partly outside and partly shared.
- A window or door belongs to one wall. It also cuts the wall of the room behind it.
- A room's roof construction is used only where nothing stands above it.

## Checks before saving

The server refuses rooms that overlap or cross themselves, gaps between storeys, openings that don't fit or
overlap, constructions outside the organization's library, and repeated IDs. It never fixes a design silently.
These checks are about geometry. They say nothing about building rules or structural safety.

## Materials

Heat properties are kept apart from colours, which are only for drawing. Each built-in value names its source in
`app/library.py`: the Bureau of Energy Efficiency's Eco-Niwas Samhita tables for Indian masonry, and the
ASHRAE and glazing datasets distributed with EnergyPlus for the rest. A construction's U-value is calculated from its
layers with ISO 6946 surface resistances for a wall. Materials never change once added, so an old design keeps
meaning what it meant.

## Same maths in two places

The browser needs instant feedback, so `apps/web/src/features/studio/plan.ts` repeats the geometry. Both are
tested against `services/api/tests/data/house.json`, an example whose answers were worked out by hand.
