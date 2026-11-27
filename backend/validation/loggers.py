"""Low-cost logger CSVs: parse with line-level errors, then compare with model 2 m air temperature.

Format (header required): logger_id,lat,lon,timestamp,temp_c
  * optional leading metadata lines "# key=value" (e.g. "# height_m=2.0", "# shield=passive radiation shield")
  * timestamp: ISO 8601; a timestamp without a timezone is taken as IST (UTC+5:30)
  * if logger_id/lat/lon columns are missing, form fields supply them (TRD POST /loggers)
Bad lines are skipped and reported with their 1-based line number. Only temperature, time and location are kept.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from validation.metrics import metrics, rank_correlation

REQUIRED = ["timestamp", "temp_c"]
FULL = ["logger_id", "lat", "lon", "timestamp", "temp_c"]
MAX_BYTES = 5 * 1024 * 1024


class CSVError(ValueError):
    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line, self.message = line, message


@dataclass
class Parsed:
    rows: pd.DataFrame
    rejected: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


def parse(text: str, defaults: dict | None = None, bounds: tuple | None = None) -> Parsed:
    """bounds = (lon_min, lat_min, lon_max, lat_max) to reject points outside the modelled area."""
    defaults = {k: v for k, v in (defaults or {}).items() if v not in (None, "")}
    lines = text.splitlines()
    meta, i = {}, 0
    while i < len(lines) and (lines[i].startswith("#") or not lines[i].strip()):
        if "=" in lines[i]:
            k, v = lines[i].lstrip("#").split("=", 1)
            meta[k.strip()] = v.strip()
        i += 1
    if i >= len(lines):
        raise CSVError(max(i, 1), "no header line found")
    header_line = i + 1
    header = [h.strip().lower() for h in next(csv.reader([lines[i]]))]
    missing = [c for c in REQUIRED if c not in header] + [c for c in ("logger_id", "lat", "lon")
                                                          if c not in header and c not in defaults]
    if missing:
        raise CSVError(header_line, f"header must be {','.join(FULL)} (missing: {', '.join(missing)})")
    good, bad = [], []
    for ln, raw in enumerate(lines[i + 1:], start=header_line + 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        vals = next(csv.reader([raw]))
        if len(vals) != len(header):
            bad.append({"line": ln, "error": f"expected {len(header)} fields, got {len(vals)}"})
            continue
        rec = {**defaults, **dict(zip(header, (v.strip() for v in vals)))}
        try:
            lat, lon, temp = float(rec["lat"]), float(rec["lon"]), float(rec["temp_c"])
        except ValueError:
            bad.append({"line": ln, "error": "lat, lon and temp_c must be numbers"})
            continue
        if not -10 <= temp <= 60:
            bad.append({"line": ln, "error": f"temp_c {temp} outside -10..60 °C"})
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            bad.append({"line": ln, "error": "lat/lon out of range"})
            continue
        if bounds and not (bounds[0] <= lon <= bounds[2] and bounds[1] <= lat <= bounds[3]):
            bad.append({"line": ln, "error": "location is outside the modelled area"})
            continue
        ts = pd.to_datetime(rec["timestamp"], errors="coerce")
        if pd.isna(ts):
            bad.append({"line": ln, "error": f"unreadable timestamp {rec['timestamp']!r} (use ISO 8601)"})
            continue
        ts = ts.tz_localize("Asia/Kolkata") if ts.tzinfo is None else ts
        if not str(rec.get("logger_id", "")).strip():
            bad.append({"line": ln, "error": "logger_id is empty"})
            continue
        good.append({"logger_id": str(rec["logger_id"]), "lat": lat, "lon": lon,
                     "time_utc": ts.tz_convert("UTC"), "temp_c": temp})
    if not good:
        first = bad[0]["line"] if bad else header_line + 1
        raise CSVError(first, bad[0]["error"] if bad else "no data rows")
    return Parsed(pd.DataFrame(good), bad, meta)


def hourly_means(df: pd.DataFrame) -> pd.DataFrame:
    """Average readings by local (IST) hour of day per logger."""
    d = df.copy()
    d["hour"] = d.time_utc.dt.tz_convert("Asia/Kolkata").dt.hour
    d["date"] = d.time_utc.dt.tz_convert("Asia/Kolkata").dt.date.astype(str)
    return d


def compare(parsed: Parsed, grid, ta_by_date: dict, selected_date: str) -> dict:
    """Pair each logger's hour-of-day means with model Ta at the nearest cell.

    ta_by_date: {date: (24, ny, nx) deg C}. Date-matched when a model day exists for the logger's dates,
    otherwise a composite against `selected_date` (noted in the result).
    """
    d = hourly_means(parsed.rows)
    items, all_m, all_o, site_m, site_o = [], [], [], [], []
    for lid, g in d.groupby("logger_id"):
        lat, lon = float(g.lat.median()), float(g.lon.median())
        r, c = (int(v) for v in grid.rowcol_lonlat(lon, lat))
        if not (0 <= r < grid.ny and 0 <= c < grid.nx):
            continue
        matched = sorted(set(g.date) & set(ta_by_date))
        if matched:
            sub = g[g.date.isin(matched)]
            obs = sub.groupby("hour").temp_c.mean()
            mod = pd.Series({h: float(np.mean([ta_by_date[dt_][h, r, c] for dt_ in matched])) for h in obs.index})
            mode = f"date-matched ({len(matched)} day(s))"
        else:
            obs = g.groupby("hour").temp_c.mean()
            mod = pd.Series({h: float(ta_by_date[selected_date][h, r, c]) for h in obs.index})
            mode = f"composite: logger hour-of-day means vs model day {selected_date} (dates differ)"
        by_hour = [{"hour": int(h), "obs": round(float(obs[h]), 2), "model": round(float(mod[h]), 2),
                    "bias": round(float(mod[h] - obs[h]), 2)} for h in obs.index]
        items.append({"logger_id": lid, "lat": lat, "lon": lon, "cell": [r, c], "n": int(len(g)), "mode": mode,
                      "metrics": metrics(mod.values, obs.values), "by_hour": by_hour})
        all_m += list(mod.values)
        all_o += list(obs.values)
        site_m.append(float(mod.mean()))
        site_o.append(float(obs.mean()))
    return {"items": items, "overall": metrics(all_m, all_o), "rank_correlation": rank_correlation(site_m, site_o),
            "night_bias": _night_bias(items)}


def _night_bias(items):
    b = [h["bias"] for it in items for h in it["by_hour"] if h["hour"] >= 20 or h["hour"] < 6]
    return float(np.mean(b)) if b else None


def read_upload(raw: bytes) -> str:
    if len(raw) > MAX_BYTES:
        raise CSVError(0, "file is larger than 5 MB")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise CSVError(1, "file is not UTF-8 text") from e


def to_text(df: pd.DataFrame) -> str:
    buf = io.StringIO()
    out = df.assign(timestamp=df.time_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ"))[FULL]
    out.to_csv(buf, index=False)
    return buf.getvalue()
