"""`make fixtures`: write real API responses (sample mode) for the frontend ApiBackend contract tests."""
from __future__ import annotations

import gzip
import json

from fastapi.testclient import TestClient

from app.main import app
from core.config import ROOT

OUT = ROOT / "frontend" / "src" / "backend" / "fixtures"


def main():
    c = TestClient(app)
    api = "/api/v1"
    grid = c.get(f"{api}/grid").json()
    date = grid["dates"][0]["date"]
    (s, w), (n, e) = grid["display"]["bounds"]
    lat, lon = (s + n) / 2, (w + e) / 2
    poly = {"type": "Polygon", "coordinates": [[[lon, lat], [lon + 0.006, lat], [lon + 0.006, lat - 0.006],
                                                [lon, lat - 0.006], [lon, lat]]]}
    out = {
        "health": c.get(f"{api}/health").json(),
        "grid": grid,
        "temperature_ts": c.get(f"{api}/temperature", params={"date": date, "variable": "ts", "hour": 14}).json(),
        "temperature_ta": c.get(f"{api}/temperature", params={"date": date, "variable": "ta", "hour": 14}).json(),
        "hotspots": c.get(f"{api}/hotspots", params={"date": date, "hour": 14}).json(),
        "whatif": c.post(f"{api}/whatif", json={"date": date, "type": "trees", "intensity": 0.4, "polygon": poly}).json(),
        "validation": c.get(f"{api}/validation", params={"date": date}).json(),
        "about": c.get(f"{api}/about").json(),
        "error_413": c.post(f"{api}/whatif", json={"date": date, "type": "trees", "intensity": 0.4, "polygon": {
            "type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}}).json(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / "api.json.gz", "wt") as f:
        json.dump(out, f)
    print(f"wrote {OUT / 'api.json.gz'} ({(OUT / 'api.json.gz').stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
