# Architecture

UrbanClime has two product divisions, Design Studio and City Intelligence. They share one set of
projects, locations, geometry, weather, materials, simulations and reports.

```text
Browser (React) ──HTTPS──> nginx ──/api──> FastAPI ──> PostgreSQL + PostGIS
                             │                │  ├───> Redis (rate limits, simulation queue)
                             │                │  ├───> second Redis (disposable copies of map data)
                             │                │  ├───> Photon, Overpass, terrain tiles, NASA POWER (addresses are settings)
                             └─ static app    │  ├───> S3-compatible storage
                                              │  └───> SMTP
Browser ──signed link, minutes only──> S3-compatible storage
Stations ──HTTPS, key in a header──> nginx ──/api/v1/readings──> FastAPI
Simulation workers, one per engine ──files in, files out──> storage + job records
On a server: Caddy in front, for HTTPS. A backup service copies the database and the storage every night.
```

## Rules that hold in every phase

- **The API stays light.** It never imports a simulation engine, and never runs heavy work in a request.
- **PostgreSQL holds facts and references.** Large geometry, rasters and engine output go to object
  storage, with their metadata in the database.
- **The scene model is data, not meshes.** From Phase 3, the design is stored as versioned JSON in
  metres. Three.js draws it and is never the source of truth.
- **Coordinates.** Geographic data is stored as EPSG:4326. Areas and lengths are computed on the
  ellipsoid or in the local UTM zone, never from raw degrees. Patna is in UTM zone 45N (EPSG:32645).
- **One gate for project access:** `app/auth/permissions.py`. No route checks roles on its own.
- **No invented results.** A feature without a working engine says it is unavailable.

## Open data

| Service | Used for | Terms, checked December 2026 |
|---|---|---|
| [OpenFreeMap](https://openfreemap.org/tos/) | Street map, loaded by the browser | Commercial use allowed, no guarantees |
| [Photon](https://photon.komoot.io/) | Place search | Fair use of a shared demo server |
| [Overpass](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) | Buildings, roads, trees, water | About 10,000 requests and 1 GB a day |
| [Terrain tiles](https://github.com/tilezen/joerd/blob/master/docs/attribution.md) | Ground height, hillshade | Attribution required |
| [NASA POWER](https://power.larc.nasa.gov/docs/referencing/) | A year of weather, and recent hours to compare stations with | Free, credit requested. We found no statement by NASA about commercial use |
| [Landsat Collection 2](https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-temperature), by USGS and NASA | Heat of the ground, plants, buildings and water in a city study | No restrictions. Credit "USGS/NASA Landsat Program" |
| [Planetary Computer](https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2), by Microsoft | Where Landsat's files are read from | **We couldn't read its terms or limits.** Read them before serving customers |
| [ESA WorldCover 2021](https://esa-worldcover.org/en/data-access) | Land cover | CC BY 4.0 |
| [High Resolution Settlement Layer](https://registry.opendata.aws/dataforgood-fb-hrsl/), by Meta and CIESIN | Modelled residents | CC BY 4.0 |

OpenStreetMap data is under ODbL 1.0: credit it, and share improvements to the data itself. These are free shared
servers, so **run your own or pay a provider before serving customers**; every server-side address is a setting. The public
Nominatim server isn't used because its policy forbids building it in through AI coding tools.

What leaves our servers: the search text, a box rounded outwards to about 100 m, for weather a position rounded to about 10 km, and for a city study which parts of the images cover its area. Never the outline, the
project's name or who asked. The browser loads map tiles directly, so that provider sees the visitor's IP
address and which area they look at.

## Licensing of scientific engines

Licences as declared on PyPI in December 2026. This is an engineering note, not legal advice.

| Package | Licence | Planned use |
|---|---|---|
| `pvlib` | BSD-3-Clause | Solar position, in the solar worker |
| `pyradiance`, with Radiance itself | BSD style, the [Radiance Software License](https://github.com/LBNL-ETA/Radiance/blob/master/License.txt) | Daylight, in the daylight worker |
| EnergyPlus | BSD style, [its own licence](https://raw.githubusercontent.com/NREL/EnergyPlus/develop/LICENSE.txt). Its name may not be used in advertising without permission | Heat in rooms, in the energy worker |
| `ladybug-core`, `honeybee-*` | AGPL-3.0 | Not used. We drive Radiance and EnergyPlus directly |
| `umep` | AGPL-3.0 | Not used. `solweig` has the part we need |
| `solweig` | GPL-3.0 | Heat outdoors. Runs as its own GPL-3.0 program, `services/solweig`, in the outdoor worker |
| ENVI-met | Commercial | Not included. We write a site file for customers who have it |

Copyleft engines run in their own container and exchange files with the platform. The app never imports
them. Whether that separation is enough for a commercial service **needs legal review before selling it**. SOLWEIG is the only one
in use. Leaving out `worker-outdoor` and `services/solweig` removes it, and only the outdoor study stops working.
That is why daylight drives Radiance from our own exporter instead of through Honeybee.

## Decisions

| Decision | Reason | Revisit when |
|---|---|---|
| Opaque session cookie, not JWT | Immediate revocation, nothing readable by scripts | Third parties need API access |
| Synchronous SQLAlchemy | Storage and mail clients are synchronous too | Request threads become a bottleneck |
| Official `postgres:18` plus the PostGIS package | The official PostGIS image has no arm64 build | It gains one |
| SeaweedFS for storage | Any S3 service works through configuration | One server isn't enough |
| One server with Docker Compose | The same files run everywhere, and one person can look after it | One server isn't enough, or an hour's outage costs too much |
| Reports are set by Typst (Apache-2.0) | A small program without a browser, and the same input gives the same file | |
| No online payment | Needs the owner's account with a provider. Plans and hand-written records work without | There is one |
| Every saved plot is a new revision | Simulations must be traceable to the exact outline | Never |
| MapLibre with Terra Draw | Open source, no map account needed | |
| A design is one JSON document, never a mesh | Every engine needs rooms and walls, not triangles | Files pass 5 MB |
| Results are compared only under equal conditions, by checksum | Side by side, different weather looks like a better design | Never |
| No overall score for a design | How goals weigh against each other is the user's decision | |
| Stations send over HTTPS, not MQTT | No broker to run and secure, and it passes any firewall | Thousands of stations, or messages to stations |
| An effect needs a control station and must exceed the usual drift | Weather and seasons alone look like effects, see [interventions](../scientific-methodology/interventions.md) | Drift is measured between the customers' own stations |
| A city study keeps files, not rasters in the database | They are read whole and never queried by place | Customers search across cities |
| Projects are archived, never hard-deleted | Results must stay traceable | A data-erasure policy is written |
