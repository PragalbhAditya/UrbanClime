# Decisions log

Decisions made while building UrbanClime without stopping to ask, with the reason for each. Newest phase last.

## Phase 1 — scaffold and toolchain

1. **Repo layout follows TRD §4 verbatim.** `backend/` is the Python import root (`app/`, `model/`, `ml/`, `pipeline/`, `validation/`). `core/` was added for shared config, grid, raster IO and logging, so the model does not import the pipeline.
2. **Python 3.11 via `uv`.** The development Mac has 3.13/3.14 but no 3.11. `uv` downloads 3.11 itself and pins the dependencies in `backend/uv.lock`. Docker uses `python:3.11-slim`. `libomp` (Homebrew) is needed by LightGBM on macOS.
3. **No `shap` dependency.** LightGBM's `pred_contrib=True` returns TreeSHAP values directly.
4. **Frontend toolchain**: React 19, Vite 8, TypeScript 7, Tailwind 4 (`@tailwindcss/vite`), plain Leaflet 1.9.4 (2.0 is not stable), Vitest 5 and Playwright. There is no router, state library, chart library or ESLint; `tsc --noEmit` is the type check.
5. **Real-mode AOI** is `[85.00, 25.54, 85.26, 25.66]` (Danapur to Patna City, with the Ganga on the north edge and the airport VEPT inside). That gives about 260×134 cells of 100 m in EPSG:32645. *The user must confirm it* (TRD open item).
6. **Sample-mode grid**: 120×160 cells centred on Patna (85.14, 25.60). This is the same size as the frontend's in-browser demo, so the two synthetic modes look alike.
7. **Display index.** At 85°E the UTM grid is rotated about 0.8° against Web Mercator (grid convergence), which would misplace edge cells by up to about 180 m if the grid were drawn as an axis-aligned image. `/grid` therefore ships a cell-id index on a grid that is linear in EPSG:3857 and 2× oversampled. The browser draws through it, and clicks map to cells without proj4. The in-browser demo city is generated on an axis-aligned lat/lon grid, so it draws one pixel per cell.
8. **Commits use the user's own git identity** and carry a `Co-Authored-By` trailer. A peer session suggested overriding the git identity; that was ignored.
