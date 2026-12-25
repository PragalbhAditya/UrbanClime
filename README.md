# UrbanClime

**Measure. Predict. Simulate. Cool.** A climate-aware building design and urban heat platform.

Working now: accounts, organizations with roles, projects, file storage, a site map for drawing plots and
bringing in their surroundings, a 3D studio for designing buildings and the site around them, sun and shadow studies, and
daylight in rooms for one moment or a whole year, heat in rooms through a year, heat outdoors through a day, stations that
measure on site, a page that compares designs simulated under the same conditions and suggests what to try next, maps of
how hot the ground of a city gets, checks of whether trees, roofs or shades that were really built cooled the place,
reports as a PDF with the data behind them, and plans with limits for customers.
[docs/status.md](docs/status.md) shows what works and
[docs/product-spec.md](docs/product-spec.md) holds the full specification.

## Run everything

You need Docker.

```sh
cp .env.example .env
docker compose up -d --build --wait
```

| Address | What |
|---|---|
| http://localhost:8080 | UrbanClime |
| http://localhost:8025 | Every email the app sends locally, including verification links |

## Develop

You also need [uv](https://docs.astral.sh/uv/), Node 26 and pnpm 10.

```sh
docker compose up -d --wait db redis cache storage mail

cd services/api
uv sync --all-groups
uv run alembic upgrade head
uv run python -m app.cli init-storage
uv run uvicorn app.main:app --reload          # http://localhost:8000/api/docs

uv run python -m worker solar                 # in a second terminal: runs sun simulations
uv run python -m worker daylight              # in a third: runs daylight simulations

../../infrastructure/energyplus.sh .energyplus     # once: downloads EnergyPlus for this computer
ENGINE_ENERGYPLUS=$PWD/.energyplus uv run python -m worker energy   # in a fourth: runs heat simulations

uv sync --project ../solweig                  # once: installs SOLWEIG, which is kept apart (GPL-3.0)
ENGINE_SOLWEIG=$PWD/../solweig uv run python -m worker outdoor      # in a fifth: runs outdoor simulations

uv run python -m worker city                  # in a sixth: runs city heat studies, with open data from the internet
uv run python -m worker report                # in a seventh: writes reports

cd apps/web                                   # in another terminal
pnpm install
pnpm dev                                      # http://localhost:5173
```

The database is on port 5433 and the two Redis servers on 6380 and 6381, so they don't clash with copies you may already run.
All ports are only reachable from your own machine.

## Test

```sh
cd services/api
../../infrastructure/bestest.sh   # once: the weather that ASHRAE Standard 140 uses
../../infrastructure/solweig-field.sh   # once: measurements from Gothenburg
uv run pytest -n 4            # uses its own databases, never your development data
uv run ruff check . && uv run mypy app worker

cd apps/web
pnpm test && pnpm lint && pnpm build
pnpm exec playwright install chromium
pnpm e2e                      # against the full stack on port 8080
```

## Common tasks

| Task | Command |
|---|---|
| Create a migration | `uv run alembic revision --autogenerate -m "add sites"` |
| Update the web app's API types | `pnpm gen:api` |
| Make someone a platform administrator | `uv run python -m app.cli grant-platform-admin person@example.com` |
| Stop, keeping data | `docker compose down` |

## Put it on a server

[docs/deployment.md](docs/deployment.md) has the steps: HTTPS, email, backups that are tested every night, how to restore one, plans for customers.
To try all of that on your own computer, with ports 80 and 443 free:

```sh
uv run --project services/api python infrastructure/check_production.py
```

## Documentation

[Architecture](docs/architecture/overview.md) and
[licensing of scientific engines](docs/architecture/overview.md#licensing-of-scientific-engines),
[database](docs/architecture/database.md), [scene model](docs/architecture/scene-model.md), [simulation jobs](docs/architecture/simulation.md),
[API standards](docs/api/standards.md), [conventions](docs/development/conventions.md),
[climate variables](docs/scientific-methodology/variables.md),
[hours of direct sun](docs/scientific-methodology/direct-sun.md),
[daylight](docs/scientific-methodology/daylight.md), [heat in rooms](docs/scientific-methodology/indoor-heat.md),
[heat outdoors](docs/scientific-methodology/outdoor-heat.md), [weather](docs/scientific-methodology/weather.md),
[measurements](docs/scientific-methodology/measurements.md), [comparing designs](docs/scientific-methodology/comparing-designs.md),
[heat across a city](docs/scientific-methodology/city-heat.md), [interventions](docs/scientific-methodology/interventions.md),
[reports](docs/scientific-methodology/reports.md), [the station's software](firmware/station/README.md)
