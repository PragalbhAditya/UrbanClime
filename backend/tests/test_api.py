"""API tests (TRD §10): every endpoint, error codes, data_source + run_id on every response."""
import base64
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from core.config import config_for
from core.paths import runs_dir

API = "/api/v1"


@pytest.fixture(scope="module")
def client():
    cfg = config_for("sample")
    if not (runs_dir(cfg) / "latest.json").exists():          # build a quick sample run (no calibration)
        from model.run import main as run_main
        from pipeline.data import build_sample
        build_sample(cfg)
        run_main(["--mode", "sample"])
    from app.main import app
    return TestClient(app)


def decode(env):
    dt = {"int16": "<i2", "uint8": "u1", "int32": "<i4", "float32": "<f4"}[env["dtype"]]
    a = np.frombuffer(base64.b64decode(env["data"]), dtype=dt).reshape(env["shape"]).astype(float)
    if env["dtype"] == "int16":
        a = np.where(a == env["nodata"], np.nan, a)
    return a * env["scale"]


def tagged(r):
    body = r.json()
    assert body["data_source"] == "synthetic" and body["run_id"], body.keys()
    return body


@pytest.fixture(scope="module")
def grid(client):
    return tagged(client.get(f"{API}/grid"))


@pytest.fixture(scope="module")
def date(grid):
    return grid["dates"][0]["date"]


def _poly(grid, frac=0.008):
    (s, w), (n, e) = grid["display"]["bounds"]
    lat, lon = (s + n) / 2, (w + e) / 2
    return {"type": "Polygon", "coordinates": [[[lon, lat], [lon + frac, lat], [lon + frac, lat - frac],
                                                [lon, lat - frac], [lon, lat]]]}


def test_health(client):
    h = client.get(f"{API}/health").json()
    assert h["status"] == "ok" and h["mode"] == "sample" and h["data_source"] == "synthetic"


def test_grid_contract(grid):
    ny, nx = grid["shape"]
    fr = decode(grid["fractions"])
    assert fr.shape == (6, ny, nx) and np.allclose(fr.sum(0), 1, atol=0.03)
    idx = decode(grid["display"]["index"])
    assert idx.shape == (grid["display"]["height"], grid["display"]["width"]) and idx.max() == ny * nx - 1
    assert decode(grid["population"]).sum() > 1e6
    assert set(grid["uncertainty"]) == {"ts_day", "ts_night", "ta"}
    assert grid["classes"] == ["roof", "paved", "tree", "lowveg", "bare", "water"]


def test_temperature_all_hours_and_one_hour(client, grid, date):
    r = tagged(client.get(f"{API}/temperature", params={"date": date, "variable": "ts"}))
    a = decode(r["array"])
    assert a.shape == (24, *grid["shape"]) and r["range"][0] < r["range"][1]
    ta = decode(tagged(client.get(f"{API}/temperature", params={"date": date, "variable": "ta", "hour": 14}))["array"])
    assert ta.shape == tuple(grid["shape"])
    assert np.nanmax(ta) - np.nanmin(ta) < np.nanmax(a[14]) - np.nanmin(a[14])     # Ta range narrower than Ts


def test_hotspots_and_risk(client, date):
    h = tagged(client.get(f"{API}/hotspots", params={"date": date, "hour": 14}))
    assert len(h["items"]) == 20 and h["items"][0]["rank"] == 1
    assert all(a["mean_ts"] >= b["mean_ts"] for a, b in zip(h["items"], h["items"][1:]))
    r = tagged(client.get(f"{API}/risk", params={"date": date, "hour": 14}))
    assert all(0 <= z["risk"] <= 100 for z in r["items"]) and "√p" in r["formula"]
    byr = tagged(client.get(f"{API}/hotspots", params={"date": date, "hour": 14, "by": "risk"}))
    assert all(a["risk"] >= b["risk"] for a, b in zip(byr["items"], byr["items"][1:]))


def test_whatif_roundtrip_scenarios_and_temperature(client, grid, date):
    body = {"date": date, "type": "trees", "intensity": 0.4, "polygon": _poly(grid), "save": True, "name": "test"}
    r = client.post(f"{API}/whatif", json=body)
    w = tagged(r)
    assert w["mean_delta_c"]["ts"] < 0 and w["runtime_ms"] < 10_000 and w["assumptions"]
    d = decode(w["delta_ts"])
    assert d.shape == (24, w["window"]["nrows"], w["window"]["ncols"])
    sid = w["scenario_id"]
    assert any(s["scenario_id"] == sid for s in tagged(client.get(f"{API}/scenarios"))["items"])
    assert tagged(client.get(f"{API}/scenarios/{sid}"))["scenario_id"] == sid
    scen = decode(tagged(client.get(f"{API}/temperature", params={"date": date, "variable": "ts", "hour": 14,
                                                                  "scenario_id": sid}))["array"])
    base = decode(tagged(client.get(f"{API}/temperature", params={"date": date, "variable": "ts", "hour": 14}))["array"])
    assert np.nanmin(scen - base) < -0.5
    assert tagged(client.delete(f"{API}/scenarios/{sid}"))["deleted"] == sid
    assert client.delete(f"{API}/scenarios/{sid}").status_code == 404


def test_whatif_errors(client, grid, date):
    bad_type = client.post(f"{API}/whatif", json={"date": date, "type": "lava", "intensity": 0.5, "polygon": _poly(grid)})
    assert bad_type.status_code == 400 and bad_type.json()["code"] == "bad_request"
    malformed = client.post(f"{API}/whatif", json={"date": date, "type": "trees", "intensity": 0.5,
                                                   "polygon": {"type": "Polygon", "coordinates": [[[85, 25], [85.1, 25]]]}})
    assert malformed.status_code == 400
    big = client.post(f"{API}/whatif", json={"date": date, "type": "trees", "intensity": 0.5, "polygon": _poly(grid, 0.1)})
    assert big.status_code == 413 and big.json()["code"] == "too_large"
    nodate = client.post(f"{API}/whatif", json={"date": "1999-01-01", "type": "trees", "intensity": 0.5,
                                                "polygon": _poly(grid)})
    assert nodate.status_code == 404
    assert client.get(f"{API}/scenarios/nope").status_code == 404
    assert client.get(f"{API}/temperature", params={"date": date, "hour": 30}).status_code == 400


def test_validation_is_honest_in_sample_mode(client, date):
    v = tagged(client.get(f"{API}/validation", params={"date": date}))
    assert "SYNTHETIC" in v["notice"]
    assert v["airport"]["available"] is False
    assert "landsat" in v and "loggers" in v


def test_logger_upload_line_errors(client, date):
    csv_text = ("# height_m=2\nlogger_id,lat,lon,timestamp,temp_c\n"
                f"L1,25.60,85.14,{date}T14:00:00,41.0\nL1,25.60,85.14,{date}T15:00:00,abc\n"
                f"L1,25.60,85.14,{date}T16:00:00,40.0\n")
    r = client.post(f"{API}/loggers", files={"file": ("l.csv", csv_text, "text/csv")}, data={"date": date})
    body = tagged(r)
    assert body["accepted"] == 2 and body["rejected"] == [{"line": 4, "error": "lat, lon and temp_c must be numbers"}]
    assert body["items"][0]["mode"].startswith("date-matched")
    from core.config import data_dir
    for sub in ("uploads", "backups"):                      # don't leave test uploads in the sample data
        (data_dir(config_for("sample")) / sub / "loggers" / "sample" / body["stored_as"]).unlink()
    bad = client.post(f"{API}/loggers", files={"file": ("b.csv", "a,b\n1,2\n", "text/csv")})
    assert bad.status_code == 422 and bad.json()["detail"]["line"] == 1
    huge = client.post(f"{API}/loggers", files={"file": ("h.csv", "x" * (5 * 1024 * 1024 + 10), "text/csv")})
    assert huge.status_code == 413


def test_export_csv_names_and_columns(client, date):
    r = client.get(f"{API}/export/zones.csv", params={"date": date, "hour": 14})
    assert r.status_code == 200
    assert f"urbanclime_zones_{date}_1400_baseline_synthetic.csv" in r.headers["content-disposition"]
    header = r.text.splitlines()[0].split(",")
    assert header[-4:] == ["date", "hour", "scenario", "data_source"]
    assert r.text.splitlines()[1].endswith(",synthetic")


def test_about_lists_datasets_and_limits(client):
    a = tagged(client.get(f"{API}/about"))
    assert a["datasets"] and a["limits"] and "risk" in a["risk_formula"]
    assert any("Landsat" in d["name"] for d in a["reference_datasets"])


def test_read_only_mode_blocks_writes(client, grid, date, monkeypatch):
    from app import state
    cfg = json.loads(json.dumps(state.cfg()))
    cfg["api"]["read_only"] = True
    monkeypatch.setattr(state, "cfg", lambda: cfg)
    r = client.post(f"{API}/loggers", files={"file": ("l.csv", "timestamp,temp_c\n", "text/csv")})
    assert r.status_code == 403 and r.json()["code"] == "read_only"
    r = client.post(f"{API}/whatif", json={"date": date, "type": "trees", "intensity": 0.4, "polygon": _poly(grid),
                                           "save": True})
    assert r.status_code == 403


def test_unknown_api_route_is_json_404(client):
    r = client.get(f"{API}/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_body_limit_counts_real_bytes_without_content_length(client):
    def gen():
        for _ in range(8):
            yield b"x" * (1024 * 1024)
    r = client.post(f"{API}/whatif", content=gen(), headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_whatif_deadline_stops_the_solver(client, grid, date):
    import time

    from app import state
    from model import whatif
    with pytest.raises(TimeoutError):
        whatif.run(state.ctx(date), {"date": date, "type": "trees", "intensity": 0.5, "polygon": _poly(grid)},
                   25, deadline=time.monotonic() - 1)


def test_place_endpoint_validates_view_and_reports_status(client):
    r = client.get(f"{API}/place")
    assert r.status_code == 200 and r.json()["status"] in ("idle", "done", "error") and r.json()["active"] is None
    r = client.post(f"{API}/place", json={"bbox": [0, 80, 1, 81]})          # polar: no Landsat/population coverage
    assert r.status_code == 400 and r.json()["code"] == "bad_request"
    r = client.post(f"{API}/place", json={"bbox": [1, 2, 3]})
    assert r.status_code == 400
    g = client.get(f"{API}/grid").json()
    assert g["place"] is None and g["tz"] == "IST" and g["place_name"]


def test_make_place_snaps_views():
    from pipeline.place import MAX_KM2, make_place
    a = make_place([85.0, 25.5, 85.3, 25.7])
    assert a["crs"] == "EPSG:32645" and a == make_place([85.0, 25.5, 85.3, 25.7])
    w, s, e, n = a["bbox"]
    assert abs((e - w) * 111.32 * np.cos(np.radians(25.6)) * (n - s) * 110.57 - MAX_KM2) < 5
    assert make_place([-46.64, -23.56, -46.63, -23.55])["crs"] == "EPSG:32723"     # São Paulo, UTM 23S
