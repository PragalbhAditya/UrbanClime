# Implementation status

Levels: **Not started**, **In progress**, **Implemented**, **Tested** (automated tests pass), **Validated**
(checked against a reference case or measurements). A screen existing never counts as a feature working.

| Phase | Area | Interface | Backend or engine | Scientific validation |
|---|---|---|---|---|
| 0 | Architecture and conventions | n/a | Implemented | n/a |
| 1 | Accounts | Tested | Tested | n/a |
| 1 | Organizations and roles | Tested | Tested | n/a |
| 1 | Projects | Tested | Tested | n/a |
| 1 | File storage | Tested | Tested | n/a |
| 1 | Dashboard | Tested | Tested | n/a |
| 2 | Plots and measurements | Tested | Tested | Tested against pyproj's ellipsoid |
| 2 | Surroundings from open data | Tested | Tested | Not started |
| 3 | 3D building design | Tested | Tested | Areas, facings and U-values tested against hand calculations |
| 4 | Site objects | Tested | Tested | Ground areas tested against hand calculations |
| 5 | Solar and shadows | Tested | Tested | Method tested against NREL's example, hand calculations and a second ray tracer. No site measurements |
| 6 | Indoor daylight (Radiance) | Tested | Tested | Method tested against a separate integration, sky formulas and trigonometry. No site measurements |
| 6 | Weather for a year | Tested | Tested | Clock and sun checked on a real NASA sample. No comparison with a weather station |
| 7 | Heat in rooms (EnergyPlus) | Tested | Tested | Inside the published ranges of six ASHRAE Standard 140 cases. No site measurements |
| 8 | Heat outdoors (SOLWEIG) | Tested | Tested | Compared with measurements at one square in Gothenburg: typical error 3.7 °C. None in a hot climate |
| 8 | ENVI-met | Tested | Site file only, never opened in ENVI-met | Not started |
| 9 | Monitoring stations | Tested | Tested with real readings from a public sensor | Comparison with NASA POWER and room studies tested. No station of our own has been calibrated |
| 9 | Software for the ESP32 | n/a | Tested under MicroPython on a computer, never on a board | Not started |
| 10 | Comparing designs, costs and limits | Tested | Tested | Amounts tested against hand counts. Results are those of the studies above |
| 10 | Suggestions | Tested | Tested | Rules with our own thresholds. What a change brings is only known after simulating it |
| 10 | Automatic optimisation (NSGA-II) | Not started | Not started | Not started |
| 11 | Heat across a city | Tested | Tested with real images of Patna | Pattern agrees with NASA's MODIS (MOD21, r = 0.86). The level is less certain. No thermometers on the ground |
| 11 | Checking interventions | Tested | Tested with made-up readings | False alarms measured with simulated days and between airports. No real intervention checked yet |
| 12 | Reports (PDF and data) | Tested | Tested | Repeats the studies above and says how far each was checked |
| 12 | Plans, limits, records of payments | Tested | Tested | n/a |
| 12 | Online payment | Not started | Not started, needs an account with a payment provider | n/a |
| 12 | HTTPS, backups, error mails | n/a | Tested on one computer, including a restore after losing everything. Never on a public server | n/a |

Phase 12 gaps: nobody can pay online, and what is listed isn't a tax invoice. UrbanClime hasn't run on a public server yet. There is no
privacy policy and there are no terms of use. Errors in a visitor's browser aren't reported. Drawings in reports are plans and side views, without
perspective. See [reports](scientific-methodology/reports.md) and [putting it on a server](deployment.md).

Phase 11 gaps: a city study shows surfaces, not air, on clear mornings at one time of day. Its residents are modelled and its land cover is of 2021. It isn't
an assessment of risk to health. The area is chosen by searching or clicking and by its size, not by drawing. The terms of the service that Landsat is read from couldn't be read and
must be before customers use it. No real intervention has been checked yet, and the usual drift between untouched places is known only for outdoor air temperature. Outdoor
simulations can't serve as a prediction for a thermometer. See [heat across a city](scientific-methodology/city-heat.md) and [interventions](scientific-methodology/interventions.md).

Phase 10 gaps: nothing searches for better designs by itself, so the choice is between designs people made or took from a
suggestion. Prices and limits have to be entered by hand, and no building rules are built in. Runs from before Phase 10 have no record of
their conditions and must be run again to be compared. See [how designs are compared](scientific-methodology/comparing-designs.md).

Phase 9 gaps: no ESP32 was available, so the station's software hasn't run on a real board. Nobody is told when a station falls silent; the
page only shows it. Rainfall isn't supported, and stations use HTTPS, not MQTT. See [how measurements are treated](scientific-methodology/measurements.md).

Phase 8 gaps: air temperature, humidity and wind are the same everywhere on the site, so wind around buildings and cooling by plants
aren't shown. Surface temperature isn't given by SOLWEIG and isn't shown. Ground curves come from Sweden, and the site is flat. SOLWEIG is a
test release under GPL-3.0, which needs legal review before the service is sold. See
[the method and what ENVI-met would need](scientific-methodology/outdoor-heat.md).

Phase 7 gaps: each room is one average, with doors closed. Heating and cooling always manage to hold their setting, at one
efficiency. Hours of use are our own starting values and soil is not measured. OpenStudio isn't used. At most 100 rooms in one
study. See [the method](scientific-methodology/indoor-heat.md).

Phase 6 gaps: rooms are empty, glass is clean, doors are closed and blinds never close, so results aren't LM-83 certificates.
Reflectances are entered by hand, not taken from materials. Glare is judged from one seat. Weather is one real modelled year for an
area tens of kilometres across, without the city's own heat. See [the method](scientific-methodology/daylight.md) and
[weather](scientific-methodology/weather.md).

Phase 5 gaps: results are for a clear sky on a flat site. Nearby trees, and nearby buildings without a recorded height, cast no
shadow, and each result says how many were left out. Results cover the ground, roofs and outside walls, not rooms or balconies.
See [the method](scientific-methodology/direct-sun.md).

Phase 4 gaps: the site is flat at the ground height of the plot, so slopes aren't modelled. Hedges and flower beds
have no height of their own. A solar carport shades the ground, but its electricity isn't calculated.

Phase 3 gaps: there are no columns, balconies, skylights, sloping roofs or curved walls yet. Stairs and lift
shafts are rooms with that use, without steps or an opening in the floor. Nothing checks a design against building
rules or for structural safety. The studio works by touch, but drawing precisely needs a mouse.

Phase 2 gaps: most buildings in OpenStreetMap around Patna have no height, and UrbanClime says so instead of
guessing. Ground heights come from a 30 m terrain model, too coarse for the slope of a small plot. Outlines
drawn on the map are not a land survey. The satellite layer is off until a provider licensed for commercial use
is configured. KML, Shapefile and CAD plots can't be imported yet, only GeoJSON.

Phase 1 gaps: long lists of files and people aren't split into pages.
