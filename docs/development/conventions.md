# Conventions

- **Branches:** work on a branch, and commit each tested step.
- **Tests first** for rules: permissions, tokens, validation, geometry and scientific calculations.
- **Real services in tests.** Backend tests use PostgreSQL, Redis, storage and Mailpit, not mocks.
- **Units:** SI in code and storage, with the unit in the name when it isn't obvious (`height_m`,
  `size_bytes`). Convert only for display.
- **Migrations:** never edit one that has been merged. Every migration must also downgrade.
- **Dependencies:** added in the phase that uses them.
- **Simplifications** with a known limit are marked `ponytail:` in a comment that names the limit.
- **Frontend state:** server data lives in TanStack Query, and the current organization lives in the URL.
  A client store arrives with the 3D editor.
- **Secrets** come from the environment. `.env` is never committed.
