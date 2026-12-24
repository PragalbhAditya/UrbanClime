# Simulation jobs

**Flow:** the API checks permission, freezes everything the engine may use into one `input.json` in storage, writes a
`simulation_jobs` row, and puts its ID in that engine's queue (RQ on Redis). A worker takes it, checks the file's SHA-256,
starts the engine as a separate program, passes on its progress, checks what it wrote, stores it and records the result.
The API never runs or imports an engine.

**States:** `queued → validating → running → completed | failed | cancelled`. A retry is a new job with the same
input that points at the original, so history is never rewritten.

**Every job records:** project, design version, engine and exact version, settings, input SHA-256, assumptions,
warnings, start and end time, error, output files with SHA-256, and validation status. A design or material changed later
can't change an old result.

**One image per engine:** `infrastructure/docker/worker.Dockerfile` with `ENGINE=solar`, and a service such as
`worker-solar` in `docker-compose.yml` with its own memory and processor limits, a read-only disk and no extra rights.
Run more with `docker compose up -d --scale worker-solar=3`. Radiance has no build for Linux on Arm, so `worker-daylight` is an
Intel image. On an Apple computer Docker translates it, which took 1.6 times as long in one test.

**Adding an engine:** a module in `services/api/worker/engines` with

```text
validate(input folder) -> problems, in words a designer understands
run(input folder, output folder, progress) -> engine, engine_version, validation, assumptions, warnings, summary, outputs
```

plus a value in `Engine` (`app/models.py`, with a migration), its settings in `app/schemas.py`, a time limit in
`app/jobs.py` and a dependency group in `pyproject.toml`.

**Weather:** jobs that need a year of weather name a `weather_datasets` row. Its file and SHA-256 go into `input.json`, and the
worker checks the file before the engine sees it as `weather.epw`.

**Surface results** share one file format, `surfaces.json` and others listed in the summary's `maps`: the variable, its unit, the dates, and for each flat surface
its corner, two directions, cell sizes and one value per cell and date. A cell that isn't on the surface is `null`, never zero.
With `"period": "hour"` each frame is one hour of a day, named by when it begins on the clock on the wall.

**Room results** have one file for each variable: its unit, when the first hour begins, the outdoor air, and 8,760 values for each
room. They are one number for a room and an hour, so the interface never draws a gradient inside a room.

**EnergyPlus** is downloaded into its own image by `infrastructure/energyplus.sh`, which checks its SHA-256. Its licence stays with it.

**SOLWEIG** is GPL-3.0, so it is a separate program in `services/solweig` with its own dependencies. The worker starts it with a folder of
files and reads the files it leaves. `ENGINE_SOLWEIG` says where it is.

## When things go wrong

| What | Then |
|---|---|
| The engine isn't installed | The job fails and names what is missing. It never falls back to an estimate |
| The input can't be run | The job fails with the engine's own reason |
| It takes too long, or is cancelled | The engine and everything it started is stopped |
| Results are incomplete or contain NaN | Nothing is kept |
| The worker's process is killed, for example by running out of memory | The job fails at once and its engine is stopped |
| The queue or the worker is lost | Every 10 minutes, and at each start, workers queue lost jobs again and end stuck ones |
| Two workers take the same job | Only one can mark it as started |

**Limits:** 10 waiting or running jobs per organization, 60 starts per person per hour, and a cap on grid cells that is
checked before any memory is used.

**The engine's program** gets two folders and no passwords in its environment. It runs as the same user as the worker,
so this guards against accidents, not against a hostile engine.

**Validation status:** `unvalidated`, `benchmarked` (the method reproduces reference cases) or `field_validated` (compared
with calibrated measurements). The interface shows it with every result.
