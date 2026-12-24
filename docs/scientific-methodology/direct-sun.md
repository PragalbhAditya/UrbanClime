# Hours of direct sun

**What it is:** how long a point can see the middle of the sun on one day, under a sky without clouds. It is geometry.
It is not daylight, irradiance, temperature or heat, and the interface says so beside every result.

## Method

1. **Sun position:** NREL's Solar Position Algorithm through `pvlib`, with air refraction at sea-level pressure and 25 °C,
   at the design's origin.
2. **Sampling in time:** the middle of every step of the local day (10 minutes unless changed), in the site's own time zone.
3. **Sampling in space:** a grid on the ground, on each roof and on each outside wall, 1 cm off the surface.
4. **Shading:** for each point and moment, exact tests along the line to the sun. Buildings, walls and boxes are outlines
   between two heights; tree crowns are ellipsoids that let through their own share of light (3% unless changed, the
   default in SOLWEIG's manual). No triangles or pixels are involved.

Code: `services/api/worker/engines/shade.py` and `solar.py`.

## What was checked

| Check | Result |
|---|---|
| Sun position against the worked example in NREL/TP-560-34302, table A5.1 | Within 0.0002° |
| Blocks, trees, canopies, overhangs and raised buildings against answers worked out by hand | Match |
| 6,000 rays through random boxes against a separately written ray tracer | Match |
| The browser's quicker sun formula against the engine at 57 places and times | Within 0.05° |

Nothing has been compared with measurements on a real site, so results are `benchmarked`, not `field_validated`.

## Left out

- Clouds, haze and reflected light.
- Slopes and hills: the ground is flat at the height of the plot.
- Tree trunks and canopy posts. Light that passes through a building by two windows.
- Nearby buildings with no recorded height, and nearby trees. Each result lists how many were left out.

The shadows drawn live in the browser use the same shapes but are only a picture. Numbers always come from the engine.
