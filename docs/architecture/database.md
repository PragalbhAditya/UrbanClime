# Database design

PostgreSQL 18 with PostGIS. UUIDv7 primary keys, `timestamptz` everywhere, foreign keys on every
relationship, Alembic for every change. Tables are created by the phase that first uses them, so the
schema never contains tables nothing writes to.

## Phase 1 (built)

| Table | Purpose |
|---|---|
| `users` | Account, password hash, email verification time, platform administrator flag |
| `sessions` | Hashed session token, expiry |
| `auth_tokens` | Hashed single-use tokens for email verification and password reset |
| `organizations` | Tenant. Everything a customer owns belongs to one |
| `memberships` | User + organization + role, unique per pair |
| `invitations` | Hashed token, invited email, role, expiry |
| `projects` | Belongs to one organization. Type, description, archive time, and the prices and limits its designs are compared with |
| `project_members` | Assignment that gives designers, analysts and viewers access |
| `project_files` | Metadata for an object in storage |
| `audit_logs` | Who did what, to which record, when. Append-only by convention |

## Phase 2 (built)

| Table | Purpose |
|---|---|
| `sites` | One row per saved plot, never changed: `geometry(Polygon, 4326)`, revision number, how it was made, who saved it |
| `site_features` | Buildings, roads, trees, water, ground heights and so on, each with source, licence, dates, resolution and where its height came from |

## Phase 3 (built)

| Table | Purpose |
|---|---|
| `designs` | One alternative for a project: its name, whether it is archived, and which version it was copied from |
| `design_revisions` | One row per save, never changed: the whole [scene](scene-model.md) as JSON, a note, and who saved it |
| `materials`, `constructions` | An organization's own, never changed after adding. The built-in ones live in `app/library.py` |

## Phase 5 (built)

| Table | Purpose |
|---|---|
| `weather_datasets` | A year of hourly weather for a project: source, place, clock, summary, SHA-256. The EPW file is in storage |
| `simulation_jobs` | One run of one engine on one design version: settings, input checksum, checksum of the conditions that must be equal to compare results, status, progress, engine version, assumptions, warnings, summary |
| `simulation_outputs` | Files a job read or wrote, each with its size and SHA-256. The files are in storage |

## Phase 9 (built)

| Table | Purpose |
|---|---|
| `devices` | A monitoring station: place, height, hardware, shield, SHA-256 of its key, corrections with their date and reference, health, when it was last heard |
| `sensor_readings` | One value of one variable at one moment, as it was sent, with the correction in force then and any problem. Its key is station, variable, time |

`sensor_readings` is one plain table: three years of one station's readings every five minutes take about 100 MB. Split it by month when it passes some hundred million rows.

## Phase 11 (built)

| Table | Purpose |
|---|---|
| `interventions` | Something really built or planted: kind, place, dates of the works and of measuring, what is compared, the prediction as it was entered, cost and saving as entered |
| `intervention_devices` | Which stations stand at it and which are its control |

What the stations show isn't stored. It is worked out from the readings each time, so it is never older than they are. A city heat study is a row in `simulation_jobs` without a design, and its
rasters are `simulation_outputs` in storage, so the planned `raster_datasets` wasn't needed.

## Phase 12 (built)

| Table | Purpose |
|---|---|
| `plans` | What the platform offers: price, and how many people, projects, simulations a month and megabytes it includes. Empty means no limit. At most one is for everyone without a plan |
| `subscriptions` | An organization's plan, its last day, and the plan it asks for |
| `billing_records` | An invoice or a payment that was made elsewhere. Never changed or erased, only marked void with a reason |

A report is a row in `simulation_jobs` too, with its PDF and data as `simulation_outputs`, so the planned `reports` table wasn't needed.

The spec lists buildings, floors, rooms, walls, openings, trees, roads, parking, gardens and pools as
separate entities. They will be typed objects inside a design revision, each with its own ID and
validated by a schema. A revision is then saved, restored and compared as one unit. Objects that need
querying across projects can be projected into tables later.

## Tenant isolation

Every customer record reaches an organization through `projects.organization_id` or its own
`organization_id`. Isolation is enforced in `app/auth/permissions.py` and covered by tests for access
across organizations.
