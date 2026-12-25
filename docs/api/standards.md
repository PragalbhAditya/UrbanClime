# API standards

- Base path `/api/v1`. JSON, `snake_case`, UUID identifiers, ISO 8601 UTC timestamps.
- The OpenAPI schema is the contract. Frontend types are generated from it with `pnpm gen:api`.
- **Authentication:** `uc_session` cookie: httpOnly, SameSite=Lax, and Secure outside development.
- **Cross-site protection:** requests that change data are refused when their `Origin` is not ours.
- **Stations** use one address, `POST /readings`, with `Authorization: Bearer <key>`. It takes no cookie, needs no `Origin`, and accepts up to 500 readings
  or 256 KB. Readings that can't be used are listed in `refused` with the reason, and the rest are stored.
- **Errors:** `{"detail": "..."}` with text safe to show a user. Validation errors use FastAPI's 422 format.

| Status | Meaning here |
|---|---|
| 401 | Not signed in, or the session ended |
| 403 | You can see this, but your role can't do that |
| 404 | Doesn't exist, or you have no access. The two look the same on purpose |
| 409 | Conflicts with the current state |
| 413 / 415 | File too large / type or content not accepted |
| 429 | Too many attempts. `Retry-After` gives the seconds |

- Lists return `{"items": [...], "total": n}` and accept `limit` (at most 100) and `offset`.
- Actions that aren't plain edits are named: `POST /projects/{id}/archive`.
- Every response carries `X-Request-ID`, which also appears in the logs.
