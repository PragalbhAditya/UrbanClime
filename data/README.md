# data/

Everything here is generated and git-ignored, except this file.

| Folder | Contents |
|---|---|
| `cache/sample/` | Synthetic Patna-like city (`make data`). **Synthetic, never real results.** |
| `cache/real/<key>/` | Earth Engine exports (`make data MODE=real`), as COG GeoTIFF + sidecar JSON. |
| `runs/<mode>/` | Calibration (`calibration/`), ML model (`ml/`) and per-date model outputs (`<date>/ts.tif`, `ta.tif`, `manifest.json`). |
| `ground/` | Real ground truth you add: `airport.csv` (Patna airport, VEPT). Never fabricated. |
| `uploads/loggers/` | Logger CSVs uploaded through the app (a copy goes to `backups/loggers/`). |
| `scenarios.sqlite` | Saved what-if scenarios (API). |

Rebuild anything with `make data calibrate model` (logger uploads are the only thing you cannot rebuild).
