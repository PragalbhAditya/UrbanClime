"""Patna airport (VEPT) hourly air temperature: a REAL ground-truth source. Never generated or fabricated.

Two ways in:
  1. `python -m pipeline.airport --start 2025-05-01 --end 2025-06-10` downloads METAR temperatures for VEPT from the
     Iowa Environmental Mesonet (IEM) archive into data/ground/airport.csv. Check IEM's usage notes before
     publishing. METAR temperatures are whole degrees C (+-0.5 C).
  2. `python -m pipeline.airport --source ghcnh --start ... --end ...` downloads NOAA GHCNh (the successor of NOAA
     ISD) pipe-separated yearly files for station INI0000VEPT. SYNOP reports there carry 0.1 C precision.
  3. Put any CSV with a UTC timestamp column (timestamp|valid|time) and temp_c (or tmpf in F) at
     data/ground/airport.csv, e.g. IMD records or NOAA GHCNh (successor of NOAA ISD).
"""
from __future__ import annotations

import argparse
import io
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import config_for
from core.paths import ground_dir

IEM_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
GHCNH_URL = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/{year}/psv/GHCNh_{station}_{year}.psv"


def iem_url(station: str, start: str, end: str) -> str:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    q = {"station": station, "data": "tmpc", "year1": s.year, "month1": s.month, "day1": s.day,
         "year2": e.year, "month2": e.month, "day2": e.day, "tz": "Etc/UTC", "format": "onlycomma",
         "latlon": "no", "missing": "M", "trace": "T", "direct": "no", "report_type": [3, 4]}
    return IEM_URL + "?" + urllib.parse.urlencode(q, doseq=True)


def parse(text: str) -> pd.DataFrame:
    """Normalise a CSV to columns time_utc (tz-aware UTC) and temp_c; drop missing / implausible values."""
    sep = "|" if text.split("\n", 1)[0].count("|") >= 2 else ","
    df = pd.read_csv(io.StringIO(text), comment="#", sep=sep, low_memory=False)
    cols = {c.lower(): c for c in df.columns}
    tcol = next((cols[c] for c in ("timestamp", "valid", "time", "time_utc", "date") if c in cols), None)
    if tcol is None:
        raise ValueError("airport CSV needs a timestamp column (timestamp, valid or time)")
    if "temperature" in cols and "temp_c" not in cols:      # GHCNh: DATE + temperature (deg C)
        cols["temp_c"] = cols["temperature"]
    if "temp_c" in cols:
        temp = pd.to_numeric(df[cols["temp_c"]], errors="coerce")
    elif "tmpc" in cols:
        temp = pd.to_numeric(df[cols["tmpc"]], errors="coerce")
    elif "tmpf" in cols:
        temp = (pd.to_numeric(df[cols["tmpf"]], errors="coerce") - 32) * 5 / 9
    else:
        raise ValueError("airport CSV needs temp_c, tmpc or tmpf")
    t = pd.to_datetime(df[tcol], utc=True, errors="coerce")
    out = pd.DataFrame({"time_utc": t, "temp_c": temp}).dropna()
    out = out[(out.temp_c > -10) & (out.temp_c < 55)]
    return out.sort_values("time_utc").reset_index(drop=True)


def load(cfg: dict) -> pd.DataFrame | None:
    p = ground_dir(cfg) / "airport.csv"
    return parse(p.read_text()) if p.exists() else None


def at_times(df: pd.DataFrame, times, tolerance_min: int = 20) -> np.ndarray:
    """Observed temperature at each requested UTC time: mean of reports within +-tolerance (NaN if none).
    METARs come at :00 and :30 UTC; local IST whole hours fall at :30 UTC."""
    t = pd.to_datetime(pd.Series(times), utc=True)
    obs = df.set_index("time_utc").temp_c.sort_index()
    tol = pd.Timedelta(minutes=tolerance_min)
    return np.array([obs[(obs.index >= x - tol) & (obs.index <= x + tol)].mean() if len(obs) else np.nan for x in t])


def hourly(df: pd.DataFrame) -> pd.DataFrame:
    """Average reports to the nearest UTC hour (METARs come every 30 min)."""
    d = df.copy()
    d["hour_utc"] = d.time_utc.dt.round("h")
    return d.groupby("hour_utc", as_index=False).temp_c.mean()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["iem", "ghcnh"], default="iem")
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    a = ap.parse_args(argv)
    cfg = config_for("real")
    if a.source == "iem":
        urls = [iem_url(cfg["airport"]["station"], a.start, a.end)]
    else:
        years = range(pd.Timestamp(a.start).year, pd.Timestamp(a.end).year + 1)
        urls = [GHCNH_URL.format(year=y, station="INI0000VEPT") for y in years]
    frames = []
    for url in urls:
        with urllib.request.urlopen(url, timeout=180) as r:      # noqa: S310 (fixed https hosts)
            frames.append(parse(r.read().decode()))
    df = pd.concat(frames)
    df = df[(df.time_utc >= pd.Timestamp(a.start, tz="UTC")) & (df.time_utc < pd.Timestamp(a.end, tz="UTC") + pd.Timedelta(days=1))]
    out = ground_dir(cfg) / "airport.csv"
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    df.assign(timestamp=df.time_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ"))[["timestamp", "temp_c"]].to_csv(out, index=False)
    print(f"wrote {len(df)} rows -> {out} (mean {np.mean(df.temp_c):.1f} C)")


if __name__ == "__main__":
    main()
