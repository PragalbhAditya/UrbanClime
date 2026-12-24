# Simulation jobs

Design only. Nothing here is built until Phase 5.

**Flow:** the API validates the request, freezes the inputs, writes a `simulation_jobs` row and queues its
ID. A worker with that engine installed claims it, runs it, checks the output, uploads files and records
the result. The API only reads job rows.

**States:** `queued → validating → running → completed | failed | cancelled`. A retry is a new job that
points at the original, so history is never rewritten.

**Every job records:** project, design revision, engine and exact version, input file references with
SHA-256, weather dataset, assumptions, requested metrics, spatial and temporal resolution, start and end
time, error details, output references and validation status. Together these must be enough to rerun it.

**Workers:** one container image per engine, with CPU, memory and time limits. They receive an input folder
and produce an output folder. The adapter contract is:

```text
validate(input_dir) -> list of problems
run(input_dir, output_dir) -> engine version, warnings
```

**Validation status:** `unvalidated`, `benchmarked` (engine setup reproduces a reference case) or
`field_validated` (compared with calibrated measurements). The interface shows this beside every result.

**Missing engine:** the job fails with the name of the missing dependency. It never falls back to an
approximation.
