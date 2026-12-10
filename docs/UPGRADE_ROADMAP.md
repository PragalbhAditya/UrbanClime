# UrbanClime 2.0 — upgrade roadmap

Built in dependency order: nothing in a later phase starts until the phase it reads from works and is tested.
Status is kept current in [`COMPETITION_READINESS.md`](COMPETITION_READINESS.md).

## Phase 1 — Foundation
| Task | Depends on | Done when |
|---|---|---|
| Audit (this folder) | — | IMPLEMENTATION_AUDIT.md, ARCHITECTURE_V2.md, this file |
| Baseline tests green | — | pytest, Vitest, tsc pass on the audited commit |
| Provenance block on every response | manifests, sidecars | data mode, sources + acquisition dates, AOI, grid, model version, processed time, run ID in every JSON |
| Cache integrity | `core/io.write_layer` | sha256 recorded in each sidecar; `/datasets` reports any mismatch |
| Keep the repo out of iCloud | — | documented in README (operational) |

## Phase 2 — Scientific credibility
| Task | Depends on | Done when |
|---|---|---|
| Per-cell uncertainty map | calibration report | `/uncertainty` returns a Ts error map from held-out errors by land cover + extrapolation flags |
| Data-quality score | scene valid masks, layer sources | documented indicators, separate from model confidence |
| Validation Lab: error map, residual histogram, ablation table | held-out scenes | computed by code, each metric with dataset, period, n, split |
| Logger metadata kept | upload handler | sensor height, shield, type, calibration stored with the file |

## Phase 3 — Intelligence
| Task | Depends on | Done when |
|---|---|---|
| Heat Vulnerability Index | runs, population | per-cell + per-zone HVI, categories, dominant factor, Monte Carlo weight sensitivity |
| Thermal comfort | forcing, runs | Tmrt + UTCI maps for 24 h; PET for a clicked cell; validity masking |
| Interventions extended | whatif | green roof, depaving, greening; cost, maintenance, ET water demand, population benefited |
| Budget optimiser | interventions, HVI | ≥ 3 alternative portfolios from an integer programme with budget/water/area constraints |
| Heat forecast | physics, comfort | modelled 1–7 day heat risk from Open-Meteo forecast, labelled not-official; historical heat days from METAR |

## Phase 4 — User experience
| Task | Depends on | Done when |
|---|---|---|
| 12-module shell, dark/light theme | — | nav rail, top bar with data badge and run ID, keyboard accessible |
| Heat Atlas | v1 map | layers (Ts, Ta, UTCI, NDVI, population, buildings, HVI, uncertainty), opacity, time slider, inspector with provenance |
| Cooling Planner | interventions | draw → run → before/after/difference, save/rename/compare/delete, export |
| Reports + Heat Action plan | all above | printable reports (browser "Save as PDF") with maps, sources, assumptions, run IDs |
| UrbanClime Intelligence | all above | grounded answers with citations; rule-based without Anthropic credentials |

## Phase 5 — Competition readiness
| Task | Done when |
|---|---|
| End-to-end tests | Playwright flow through atlas → HVI → planner → optimiser → report → validation |
| Performance | NFR benchmark still passes; optimiser tables cached per run |
| Reproducible demo | sample mode, fixed seed, offline; real-mode script with run IDs |
| Competition docs | `docs/competition/` (12 files), `COMPETITION_READINESS.md` |

## Team split (3–4 students)

| Member | Owns | Shared contracts |
|---|---|---|
| 1 — Geospatial & data | `pipeline/`, `core/`, provenance, integrity, uncertainty/data quality, ward boundaries, HRSL under-5/60+ split | layer names + sidecar schema |
| 2 — Modelling & ML | `model/`, `ml/`, comfort, forecast physics, calibration, Validation Lab metrics | run outputs (`ts.tif`, `ta.tif`, manifest) |
| 3 — Frontend & GIS | `frontend/`, map layers, modules, reports, e2e | `docs/API.md` |
| 4 — Integration & intelligence | `app/`, HVI, optimiser, assistant, tests, competition docs | `docs/API.md`, `config.yaml` sections `hvi`, `interventions` |

With three people, member 4's work splits: HVI + optimiser to member 2, API + assistant + docs to member 3.
Every change to `docs/API.md` is reviewed by the frontend owner and one backend owner before merge.

## Outside the code (owner actions)

1. Ward boundaries: obtain the PMC 75-ward GeoJSON (no open, current file was found), set `zones.wards_geojson`.
2. Loggers: 6–10 shielded loggers, ≥ 4 land-cover types, ≥ 2 weeks with clear days (TRD §10).
3. Unit costs: replace the illustrative defaults in `config.yaml → interventions` with Bihar/PMC schedule-of-rates figures.
4. Move the repository off the iCloud-synced Desktop before the demo.
