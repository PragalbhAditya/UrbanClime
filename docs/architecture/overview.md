# Architecture

UrbanClime has two product divisions, Design Studio and City Intelligence. They share one set of
projects, locations, geometry, weather, materials, simulations and reports.

```text
Browser (React) ──HTTPS──> nginx ──/api──> FastAPI ──> PostgreSQL + PostGIS
                             │                │  ├───> Redis (rate limits; job queue from Phase 5)
                             └─ static app    │  ├───> S3-compatible storage
                                              │  └───> SMTP
Browser ──signed link, minutes only──> S3-compatible storage
Simulation workers (Phase 5+) ──files in, files out──> storage + job records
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

## Licensing of scientific engines

Licences as declared on PyPI in December 2026. This is an engineering note, not legal advice.

| Package | Licence | Planned use |
|---|---|---|
| `pvlib` | BSD-3-Clause | Solar position, can be used in the main app |
| `ladybug-core`, `honeybee-*` | AGPL-3.0 | Isolated worker only |
| `umep` | AGPL-3.0 | Isolated worker only |
| `solweig` | GPL-3.0 | Isolated worker only |
| ENVI-met | Commercial | Customer brings a licence; adapter only |

Copyleft engines run in their own container and exchange files with the platform. The app never imports
them. Whether that separation is enough for a commercial service **needs legal review before Phase 6**.
The fallback is to drive Radiance and EnergyPlus directly from our own exporters; check their licences
at that point.

## Decisions

| Decision | Reason | Revisit when |
|---|---|---|
| Opaque session cookie, not JWT | Immediate revocation, nothing readable by scripts | Third parties need API access |
| Synchronous SQLAlchemy | Storage and mail clients are synchronous too | Request threads become a bottleneck |
| Official `postgres:18` plus the PostGIS package | The official PostGIS image has no arm64 build | It gains one |
| SeaweedFS for local storage | Any S3 service works through configuration | Choosing production hosting |
| Projects are archived, never hard-deleted | Results must stay traceable | A data-erasure policy is written |
