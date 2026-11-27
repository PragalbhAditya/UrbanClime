# UrbanClime — 100 m urban heat for Patna

eYIC 2026 · EYICPS#40 (Urban heat island and microclimate modelling) · pilot city: Patna, Bihar.

> ⚠️ **Sample mode is the default and every number it produces is SYNTHETIC.** It runs on a generated,
> Patna-*like* city so the whole app works without Earth Engine credentials. The UI, the API (`data_source`)
> and every export are labelled accordingly. Never quote sample-mode numbers as results for Patna.

UrbanClime models surface temperature (Ts) and 2 m air temperature (Ta) on a 100 m grid, hour by hour. It ranks
hot zones by heat and exposed population, simulates cooling interventions (trees, park, water body, cool roofs),
and validates the model against Landsat, Patna airport and low-cost loggers.

## Quick start (sample mode, no credentials)

macOS:

```bash
brew install uv libomp node        # uv fetches Python 3.11 itself; libomp is for LightGBM
make setup                         # backend deps (uv) + frontend deps (npm)
make data calibrate model          # synthetic city -> calibration -> 24 h model runs
make serve                         # API on http://localhost:8000, app on http://localhost:5173
```

The full run steps for every OS, real mode and Docker are filled in as the phases land (see below).

## Status

Built in phases; see `docs/DECISIONS.md` for every decision taken along the way.
