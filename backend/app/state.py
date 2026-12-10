"""Data access for the API: cached model days, array envelopes, zones, scenarios, uncertainty strings."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import sqlite3
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from core.config import config_for, data_dir, data_source
from core.paths import cache_dir, read_index, runs_dir
from model.params import CLASSES, WATER
from model.service import day_context, static_for
from model.zones import zones_for

NODATA = -32768


class NoData(Exception):
    pass


class NotFound(Exception):
    pass


def envelope(arr, dtype: str = "int16", scale: float = 0.01) -> dict:
    a = np.asarray(arr)
    if dtype == "int16":
        with np.errstate(invalid="ignore"):          # clip values first: clipping after would turn NODATA into -32767
            q = np.where(np.isfinite(a), np.clip(np.round(a / scale), -32767, 32767), NODATA).astype("<i2")
    elif dtype == "uint8":
        q = np.round(np.clip(np.nan_to_num(a), 0, 1) / scale).astype(np.uint8)
    elif dtype == "int32":
        q = a.astype("<i4")
        scale = 1
    else:
        q = np.nan_to_num(a).astype("<f4")
        scale = 1
    return {"shape": list(q.shape), "dtype": dtype, "scale": scale, "nodata": NODATA if dtype == "int16" else None,
            "data": base64.b64encode(q.tobytes()).decode()}


def mode() -> str:
    return config_for(None)["mode"]


def cfg() -> dict:
    return config_for(None)


def latest(c: dict) -> dict:
    p = runs_dir(c) / "latest.json"
    if not p.exists():
        hint = "make data calibrate model" + ("" if c["mode"] == "sample" else " MODE=real")
        raise NoData(f"No model runs for mode '{c['mode']}'. Run `{hint}` first.")
    return json.loads(p.read_text())


def run_id(c: dict, date: str | None = None) -> str:
    lt = latest(c)
    if date:
        return lt["runs"].get(date, "unknown")
    return hashlib.sha256(json.dumps(lt["runs"], sort_keys=True).encode()).hexdigest()[:12]


def check_date(c: dict, date: str) -> None:
    if date not in latest(c)["runs"]:
        raise NotFound(f"no model run for date {date}; available: {', '.join(latest(c)['runs'])}")


def ctx(date: str):
    c = cfg()
    check_date(c, date)
    return day_context(c["mode"], date)


@lru_cache(maxsize=2)
def display(mode_: str) -> dict:
    return static_for(mode_).grid.display_index()


@lru_cache(maxsize=2)
def zones(mode_: str):
    c = config_for(mode_)
    return zones_for(c, static_for(mode_).grid)


def report(c: dict) -> dict | None:
    p = runs_dir(c) / "calibration" / "report.json"
    return json.loads(p.read_text()) if p.exists() else None


def ml_info(c: dict) -> dict | None:
    p = runs_dir(c) / "ml" / "model.json"
    return json.loads(p.read_text()) if p.exists() else None


# ------------------------------------------------------------------------------------------------ scenarios

class ScenarioStore:
    """Saved scenarios in SQLite (stdlib) + an in-memory LRU of recent full results."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.recent: OrderedDict[str, dict] = OrderedDict()
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS scenarios (id TEXT PRIMARY KEY, mode TEXT, name TEXT, request TEXT, "
                       "summary TEXT, created TEXT)")

    def remember(self, res: dict) -> None:
        with self.lock:
            self.recent[res["scenario_id"]] = res
            self.recent.move_to_end(res["scenario_id"])
            while len(self.recent) > 32:
                self.recent.popitem(last=False)

    def get_recent(self, sid: str) -> dict | None:
        return self.recent.get(sid)

    def save(self, mode_: str, res: dict, req: dict, name: str | None) -> None:
        summary = {k: res[k] for k in ("date", "type", "intensity", "area_km2", "mean_delta_c", "peak_delta_c")}
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO scenarios VALUES (?,?,?,?,?,?)",
                       (res["scenario_id"], mode_, name or f"{res['type']} {res['intensity']:.0%}",
                        json.dumps(req), json.dumps(summary), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))

    def list(self, mode_: str) -> list[dict]:
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT id, name, summary, created FROM scenarios WHERE mode=? ORDER BY created DESC",
                              (mode_,)).fetchall()
        return [{"scenario_id": i, "name": n, **json.loads(s), "created": c} for i, n, s, c in rows]

    def rename(self, mode_: str, sid: str, name: str) -> bool:
        with self.lock, sqlite3.connect(self.path) as db:
            return db.execute("UPDATE scenarios SET name=? WHERE id=? AND mode=?", (name, sid, mode_)).rowcount > 0

    def request(self, mode_: str, sid: str) -> dict | None:
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT request FROM scenarios WHERE id=? AND mode=?", (sid, mode_)).fetchone()
        return json.loads(row[0]) if row else None

    def delete(self, mode_: str, sid: str) -> bool:
        with self.lock, sqlite3.connect(self.path) as db:
            n = db.execute("DELETE FROM scenarios WHERE id=? AND mode=?", (sid, mode_)).rowcount
        self.recent.pop(sid, None)
        return n > 0


@lru_cache(maxsize=1)
def store() -> ScenarioStore:
    return ScenarioStore(data_dir(cfg()) / "scenarios.sqlite")


def scenario_arrays(res: dict, base_ts: np.ndarray, base_ta: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Full-grid scenario Ts/Ta (24, ny, nx) = baseline + window deltas."""
    w = res["window"]
    sl = (slice(None), slice(w["row0"], w["row0"] + w["nrows"]), slice(w["col0"], w["col0"] + w["ncols"]))
    ts, ta = base_ts.copy(), base_ta.copy()
    ts[sl] += res["delta_ts"]
    ta[sl] += res["delta_ta"]
    return ts, ta


# ------------------------------------------------------------------------------------------------ honesty

def uncertainty(c: dict) -> dict:
    """Legend error strings, built only from measured metrics."""
    rep, src = report(c), data_source(c)
    if c.get("place"):
        chk = json.loads((runs_dir(c) / "place.json").read_text()).get("check")
        day = (f"±{chk['rmse']:.1f} °C absolute (bias {chk['bias']:+.1f} °C), spatial pattern ±{chk['pattern_rmse']:.1f} °C "
               f"vs this area's {chk['days']} Landsat days; Patna parameters, not fitted here, physics only"
               if chk else "Not validated here: Patna parameters transferred, physics only")
        return {"ts_day": day,
                "ts_night": "Modelled, not satellite-observed; not validated here",
                "ta": "Not validated here (no airport or logger records for this area)"}
    if rep is None:
        day = "not yet validated (no calibration run)"
    else:
        ml = rep.get("ml", {})
        hold = ml.get("holdout", {}).get("physics_ml" if ml.get("shipped") else "physics") if ml else None
        hold = hold or rep["metrics"]["calibrated"]["holdout"]["all"]
        n = len(rep["split"]["holdout"])
        if src == "synthetic":
            day = (f"pipeline test only: RMSE {hold['rmse']:.1f} °C vs {n} synthetic held-out scenes — "
                   "not a real accuracy")
        else:
            pat = ((ml or {}).get("holdout_pattern") or {}).get("physics_ml" if (ml or {}).get("shipped") else "physics")
            day = f"±{hold['rmse']:.1f} °C absolute (RMSE vs {n} held-out Landsat days, ~10:20 IST)"
            if pat and pat.get("anomaly_metrics"):
                day += (f"; spatial pattern ±{pat['anomaly_metrics']['rmse']:.1f} °C "
                        f"(R² {pat['anomaly_metrics']['r2']:.2f}, after removing each day's offset)")
    night = "Modelled, not satellite-observed; not yet validated against ground data"
    ta = "Not yet validated against ground data (no airport or logger records)"
    if src == "real":
        air = (rep or {}).get("air") or {}
        if air.get("available") and air["rmse_fitted"]["holdout"] is not None:
            n_days = len(air.get("holdout_dates", []))
            ta = (f"±{air['rmse_fitted']['holdout']:.1f} °C (RMSE vs Patna airport on {n_days} held-out days, "
                  f"{air['holdout_hours']} hours)")
            nb = [b["bias"] for b in air.get("bias_by_hour_holdout", []) if b["hour"] >= 20 or b["hour"] < 6]
            if nb:
                night = (f"Modelled, not satellite-observed; night air-temperature bias vs airport "
                         f"{sum(nb) / len(nb):+.1f} °C on held-out days")
    elif src == "synthetic":
        ta = "Synthetic demo — not validated (real ground data cannot validate a synthetic city)"
        night = "Modelled, not satellite-observed (synthetic demo)"
    return {"ts_day": day, "ts_night": night, "ta": ta}


def ta_by_date(c: dict) -> dict:
    out = {}
    for d in latest(c)["runs"]:
        out[d] = day_context(c["mode"], d).ta_c
    return out


def tz_label(c: dict) -> str:
    """Short local-time label for the UI, e.g. IST, CEST, UTC+08."""
    day = (latest(c)["days"] or [{"date": "2024-06-01"}])[0]["date"]
    z = dt.datetime.fromisoformat(f"{day}T12:00").replace(tzinfo=ZoneInfo(c["aoi"].get("tz", "Asia/Kolkata"))).strftime("%Z")
    return f"UTC{z}" if z[:1] in "+-" else z


def dates(c: dict) -> list[dict]:
    return latest(c)["days"]


def has_inputs(c: dict) -> bool:
    try:
        read_index(c)
        return (cache_dir(c) / "static").exists()
    except FileNotFoundError:
        return False


def land_fraction(mode_: str) -> np.ndarray:
    return 1 - static_for(mode_).fr[WATER]


CLASS_NAMES = list(CLASSES)
