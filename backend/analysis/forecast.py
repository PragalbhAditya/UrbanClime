"""Heat-risk outlook (model-generated) and historical heat events (measured).

OUTLOOK — UrbanClime model output, NOT an official IMD warning.
  Weather: Open-Meteo forecast API (no key; its default "best match" NWP blend), hourly, on the same 0.1° lattice
  as the archive forcing, with `past_days` of analysis before today for the 48 h spin-up.
  The forecast API has no downward longwave, so LW↓ = ε σ Ta⁴ with the clear-sky emissivity of Brutsaert (1975),
  ε_clr = 1.24 (e/T)^(1/7) (e in hPa), and the cloud form of Crawford & Duchon (1999): ε = c + (1 − c) ε_clr
  (c = forecast cloud cover). Its error is measured against NASA POWER on the cached real days (`lw_check`).
  Deep soil temperature: forecast soil temperature at 54 cm (ERA5-Land's level 3 spans 28-100 cm).
  Physics: the calibrated model, physics only (the ML layer was trained on Landsat days), for each forecast day.
  Heat risk per cell = the day's maximum UTCI (analysis.comfort) on the Bröde et al. (2012) assessment scale.
  Reference only: IMD considers heat waves in the plains once the maximum temperature reaches 40 °C and declares one
  on actual maximum ≥ 45 °C (severe ≥ 47 °C). We show whether MODELLED air temperature reaches those values; that is
  not an IMD declaration. Official warnings: https://mausam.imd.gov.in (no open API is used).
SKILL — measured: the outlook's weather input scored at the airport. Open-Meteo's Previous Runs API keeps what the same
  best-match blend forecast 0-3 days ahead; its daily maximum 2 m temperature at the airport is compared with the METAR
  daily maximum, March-June. This scores the forecast weather, not the downscaled 100 m maps (no street-level truth).
HISTORY — measured: Patna airport (VEPT) METAR via Iowa Environmental Mesonet, whole °C, every 30 min. Daily maxima
  from METAR can miss the true peak between reports by a fraction of a degree.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from analysis import comfort
from model import forcing as F

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
SKILL_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
LEADS = ["temperature_2m"] + [f"temperature_2m_previous_day{i}" for i in (1, 2, 3)]   # issued 0, 1, 2, 3 days before
SPIKE_C = 5.0          # history: drop isolated METAR reports this far above their ±90 min neighbours
SIGMA = 5.670374419e-8
DISCLAIMER = ("UrbanClime model output — NOT an official warning. Official heat-wave warnings for Bihar are issued by "
              "the India Meteorological Department (mausam.imd.gov.in) and the Bihar State Disaster Management "
              "Authority.")
ADVICE = {
    "Extreme heat stress": "Suspend strenuous outdoor work 11:00–16:00; open cooling centres; door-to-door checks on "
                           "people over 60, infants and the chronically ill; water points at markets and bus stands.",
    "Very strong heat stress": "Shift outdoor work to early morning; shade and water at work sites; alert primary "
                               "health centres; ORS stocks; check on vulnerable residents.",
    "Strong heat stress": "Public advisories on hydration and avoiding midday sun; shade at waiting areas; schools "
                          "avoid outdoor activity at midday.",
    "Moderate heat stress": "Routine precautions: water, light clothing, shade breaks.",
}


def brutsaert_lw(ta_k: np.ndarray, td_k: np.ndarray, cloud: np.ndarray | float = 0.0) -> np.ndarray:
    """Downward longwave (W m-2): Brutsaert (1975) clear sky with the Crawford & Duchon (1999) cloud term."""
    td_c = np.asarray(td_k) - 273.15
    e_hpa = 6.112 * np.exp(17.62 * td_c / (243.12 + td_c))
    eps_clr = 1.24 * (e_hpa / np.asarray(ta_k)) ** (1 / 7)
    c = np.clip(np.asarray(cloud, float), 0, 1)
    return (c + (1 - c) * eps_clr) * SIGMA * np.asarray(ta_k) ** 4


def forecast_table(bbox, days: int, past_days: int, http_json) -> tuple[pd.DataFrame, dict]:
    """Open-Meteo forecast on the AOI lattice, in the model's forcing-table format (+ metadata)."""
    lon0, lat0, lon1, lat1 = bbox
    lats = np.round(np.arange(math.floor(lat0 * 10), math.ceil(lat1 * 10) + 1) / 10, 1)
    lons = np.round(np.arange(math.floor(lon0 * 10), math.ceil(lon1 * 10) + 1) / 10, 1)
    pts = [(la, lo) for la in lats for lo in lons]
    q = {"latitude": ",".join(str(p[0]) for p in pts), "longitude": ",".join(str(p[1]) for p in pts),
         "hourly": "temperature_2m,dew_point_2m,wind_speed_10m,wind_direction_10m,surface_pressure,"
                   "shortwave_radiation,soil_temperature_54cm,cloud_cover",
         "past_days": past_days, "forecast_days": days + 1, "timezone": "GMT", "wind_speed_unit": "ms"}
    r = http_json(f"{FORECAST_URL}?{urllib.parse.urlencode(q)}")
    r = r if isinstance(r, list) else [r]
    frames = []
    for (la, lo), item in zip(pts, r):
        h = item["hourly"]
        t2 = np.array(h["temperature_2m"], float) + 273.15
        td = np.array(h["dew_point_2m"], float) + 273.15
        ws, wd = np.array(h["wind_speed_10m"], float), np.radians(np.array(h["wind_direction_10m"], float))
        cc = np.array(h["cloud_cover"], float) / 100
        frames.append(pd.DataFrame({
            "time": pd.to_datetime(h["time"]).strftime("%Y-%m-%dT%H:%M:%SZ"), "lon": lo, "lat": la,
            "t2m_k": t2, "d2m_k": td, "u10": -ws * np.sin(wd), "v10": -ws * np.cos(wd),
            "sp_pa": np.array(h["surface_pressure"], float) * 100, "sw_wm2": np.array(h["shortwave_radiation"], float),
            "lw_wm2": brutsaert_lw(t2, td, cc), "tsoil3_k": np.array(h["soil_temperature_54cm"], float) + 273.15,
            "cloud": cc}))
    df = pd.concat(frames).sort_values(["time", "lat", "lon"])
    num = df.columns.drop(["time", "lon", "lat"])
    df[num] = df.groupby(["lon", "lat"])[list(num)].transform(lambda s: s.interpolate(limit_direction="both"))
    meta = {"source": "Open-Meteo forecast API (best-match NWP blend)", "issued_utc":
            dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "lattice_points": len(pts),
            "elevation_m": r[0].get("elevation"), "generationtime_ms": r[0].get("generationtime_ms")}
    return df, meta


def run_outlook(cfg: dict, st, prm, surf, zones, path: Path, meta: dict, days: list[str], tz: str) -> dict:
    """Physics + UTCI for each forecast day from a saved forcing table. Returns per-day summaries and maps."""
    from model.run import physics_day
    out = []
    for d in days:
        f = F.load(path, d, st.lon, st.lat, st.dem, cfg["model"]["spinup_hours"], cfg["model"]["substep_minutes"], tz)
        phys = physics_day(cfg, d, st, prm, surf, f=f)
        ts_c, ta_c = phys["ts"] - 273.15, phys["ta"] - 273.15
        ctx = SimpleNamespace(forcing=f, st=st, prm=prm, surface=surf, ts_c=ts_c, ta_c=ta_c)
        cm = comfort.day_comfort(ctx)
        umax = np.nanmax(np.where(np.isfinite(cm["utci"]), cm["utci"], -np.inf), axis=0)
        umax = np.where(np.isfinite(umax), umax, np.nan)
        hour_max = np.nanargmax(np.nan_to_num(cm["utci"], nan=-99).mean(axis=1))
        ta_max = ta_c.max(axis=0)
        cats = {}
        for lo, name in comfort.UTCI_CLASSES[:4]:
            hi = min((h for h, _ in comfort.UTCI_CLASSES if h > lo), default=np.inf)    # the NEXT class up
            m = (umax >= lo) & (umax < hi)
            cats[name] = {"cells": int(m.sum()), "population": int(round(float(st.pop[m].sum()))),
                          "vulnerable": int(round(float(st.vuln[m].sum())))}
        top_cat = next((n for _, n in comfort.UTCI_CLASSES[:4] if cats[n]["population"] > 0), "No heat stress")
        lab = zones.labels
        zp = np.bincount(lab[lab >= 0], weights=(st.pop * (umax >= 38))[lab >= 0], minlength=zones.n)
        zu = np.bincount(lab[lab >= 0], weights=np.nan_to_num(umax)[lab >= 0], minlength=zones.n) / np.maximum(
            np.bincount(lab[lab >= 0], minlength=zones.n), 1)
        prio = [{"zone_id": zones.ids[i], "name": zones.names[i], "population_very_strong": int(round(zp[i])),
                 "mean_max_utci": round(float(zu[i]), 1), "center": zones.centers[i], "polygon": zones.polygons[i]}
                for i in np.argsort(-zp)[:10] if zp[i] > 0]
        out.append({
            "date": d, "max_ta_c": round(float(np.nanmax(ta_max)), 1), "mean_max_ta_c": round(float(np.nanmean(ta_max)), 1),
            "max_utci_c": round(float(np.nanmax(umax)), 1), "peak_hour": int(hour_max), "categories": cats,
            "top_category": top_cat, "advice": ADVICE.get(top_cat, "No heat-specific action indicated by the model."),
            "imd_reference": {"modelled_max_ta_c": round(float(np.nanmax(ta_max)), 1),
                              "reaches_40c_plains_threshold": bool(np.nanmax(ta_max) >= 40),
                              "reaches_45c_actual_max_criterion": bool(np.nanmax(ta_max) >= 45),
                              "note": "Comparison with IMD's absolute thresholds using MODELLED air temperature; "
                                      "IMD also uses departures from normal, which are not computed here."},
            "priority_zones": prio, "utci_max": umax, "ta_max": ta_max,
        })
    return {"days": out, "weather": meta}


WARMER_ASSUMPTIONS = [
    "Air and dew-point temperature are both raised by the chosen amount at every hour of the day and the 48 h "
    "spin-up, so the dew-point depression (and roughly the relative humidity) is unchanged.",
    "Downward longwave is scaled with air temperature to the fourth power at fixed emissivity.",
    "Deep soil temperature is raised by the same amount, as after a warmer preceding period.",
    "Sunshine, wind, pressure, land cover and buildings are unchanged. Both runs are physics only (no ML layer), so "
    "the difference isolates the weather change. A modelled what-if, not a climate projection.",
]


def warmer_forcing(src: Path, dst: Path, dta: float) -> None:
    """The cached hourly forcing with the day `dta` °C warmer (see WARMER_ASSUMPTIONS)."""
    df = pd.read_csv(src)
    df["lw_wm2"] *= ((df["t2m_k"] + dta) / df["t2m_k"]) ** 4
    for c in ("t2m_k", "d2m_k", "tsoil3_k"):
        df[c] += dta
    df.to_csv(dst, index=False)


def lw_check(forcing_csvs: list[Path]) -> dict | None:
    """Error of the clear-sky Brutsaert LW against NASA POWER LW on cached real (clear-sky Landsat) days."""
    diffs = []
    for p in forcing_csvs:
        df = pd.read_csv(p)
        if "lw_wm2" not in df:
            continue
        est = brutsaert_lw(df["t2m_k"].to_numpy(), df["d2m_k"].to_numpy(), 0.0)
        diffs.append(est - df["lw_wm2"].to_numpy())
    if not diffs:
        return None
    d = np.concatenate(diffs)
    return {"bias_wm2": round(float(d.mean()), 1), "rmse_wm2": round(float(np.sqrt((d ** 2).mean())), 1),
            "n": int(d.size), "days": len(diffs),
            "note": "Brutsaert clear-sky LW (cloud = 0) minus NASA POWER all-sky LW on the cached real days."}


# ------------------------------------------------------------------------------------------------ history (measured)

def daily_max(csv_text: str, tz: str = "Asia/Kolkata") -> pd.DataFrame:
    """METAR daily maximum (local day) and report count; days with < 24 reports dropped, corrupt spikes removed."""
    from pipeline.airport import parse
    df = parse(csv_text)
    if df.empty:
        return pd.DataFrame(columns=["max", "count"])
    # A report more than 5 °C ABOVE the median of reports within ±90 min is a corrupt value, not a peak (e.g. 49 °C
    # at 17:30 IST on 2018-06-16 between 42 °C reports). Sudden DROPS are kept: pre-monsoon squalls are real.
    s = df.sort_values("time_utc").set_index("time_utc")["temp_c"]
    spike = (s - s.rolling("181min", center=True).median()) > SPIKE_C
    df = s[~spike.to_numpy()].reset_index()
    local = df["time_utc"].dt.tz_convert(tz)
    daily = df.assign(day=local.dt.date).groupby("day")["temp_c"].agg(["max", "count"])
    return daily[daily["count"] >= 24]             # at least half the half-hourly reports


def history(csv_text: str, tz: str = "Asia/Kolkata") -> dict:
    """Daily maxima from METAR and the days reaching 40 / 45 / 47 °C, by year."""
    daily = daily_max(csv_text, tz)
    if daily.empty:
        return {"available": False, "note": "no METAR rows"}
    years = {}
    for y, g in daily.groupby(pd.to_datetime(pd.Series(daily.index, index=daily.index)).dt.year):
        years[int(y)] = {"days_with_data": int(len(g)), "ge40": int((g["max"] >= 40).sum()),
                         "ge45": int((g["max"] >= 45).sum()), "ge47": int((g["max"] >= 47).sum()),
                         "max": float(g["max"].max())}
    hottest = daily.sort_values("max", ascending=False).head(15)
    # runs of >= 3 consecutive days with max >= 40 °C ("hot spells", descriptive only)
    hot = daily[daily["max"] >= 40].index
    spells, run = [], []
    for d in sorted(hot):
        if run and (d - run[-1]).days == 1:
            run.append(d)
        else:
            if len(run) >= 3:
                spells.append(run)
            run = [d]
    if len(run) >= 3:
        spells.append(run)
    return {"available": True, "station": "VEPT (Patna airport)",
            "source": "METAR via Iowa Environmental Mesonet (whole °C, ~30 min)",
            "period": [str(daily.index.min()), str(daily.index.max())], "days": int(len(daily)), "by_year": years,
            "hottest": [{"date": str(d), "max_c": float(r["max"])} for d, r in hottest.iterrows()],
            "spells": [{"start": str(s[0]), "end": str(s[-1]), "days": len(s),
                        "max_c": float(daily.loc[s, "max"].max())} for s in spells][-20:],
            "note": "Measured at one airport station. Daily maximum from METAR reports; days with fewer than 24 reports "
                    f"are skipped, and isolated reports more than {SPIKE_C:.0f} °C above their ±90 min neighbours are "
                    "dropped as corrupt. A 'hot spell' here is ≥ 3 consecutive days ≥ 40 °C (descriptive, not IMD's definition)."}


def skill_url(lat: float, lon: float, start: str, end: str, tz: str) -> str:
    q = {"latitude": lat, "longitude": lon, "hourly": ",".join(LEADS), "start_date": start, "end_date": end, "timezone": tz}
    return f"{SKILL_URL}?{urllib.parse.urlencode(q)}"


def skill(archive: dict, daily: pd.DataFrame, months=(3, 4, 5, 6)) -> dict:
    """Forecast daily max 2 m temperature vs the METAR daily max, by lead time. `archive` = Previous Runs API reply."""
    h = pd.DataFrame(archive["hourly"])
    h["day"] = pd.to_datetime(h["time"]).dt.date
    fmax = h.groupby("day")[LEADS].max(min_count=24)          # a full local day of forecast hours, or nothing
    j = fmax.join(daily["max"].rename("obs"), how="inner")
    j = j[pd.to_datetime(pd.Series(j.index, index=j.index)).dt.month.isin(months)]
    rows = []
    for lead, col in enumerate(LEADS):
        k = j[[col, "obs"]].dropna()
        if k.empty:
            continue
        e, hot, warn = k[col] - k["obs"], k["obs"] >= 40, k[col] >= 40
        rows.append({"lead_days": lead, "n": int(len(k)), "bias": round(float(e.mean()), 2),
                     "rmse": round(float(np.sqrt((e ** 2).mean())), 2), "mae": round(float(e.abs().mean()), 2),
                     "hot_days_observed": int(hot.sum()), "hits_40": int((hot & warn).sum()),
                     "misses_40": int((hot & ~warn).sum()), "false_alarms_40": int((~hot & warn).sum())})
    if not rows:
        return {"available": False, "note": "no overlapping forecast and METAR days"}
    days = sorted(j.dropna(how="all").index)
    return {"available": True, "by_lead": rows, "period": [str(days[0]), str(days[-1])], "months": "March to June",
            "source": "Open-Meteo Previous Runs API (best-match blend, as used by the outlook) vs Patna airport METAR",
            "note": "Measured error of the forecast WEATHER at the airport (daily maximum 2 m air temperature). It is the "
                    "main input to the outlook; the 100 m downscaling adds its own error (Validation Lab), not included "
                    "here. Lead 0 is the same day from the latest runs, close to an analysis, so it flatters the "
                    "forecast. METAR reports whole °C."}


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, default=str))


if __name__ == "__main__":
    # Brutsaert: humid hot air emits more than dry; full cloud -> blackbody at air temperature
    dry, humid = brutsaert_lw(np.array(308.0), np.array(275.0)), brutsaert_lw(np.array(308.0), np.array(298.0))
    assert 330 < dry < humid < 480, (dry, humid)
    assert abs(brutsaert_lw(np.array(300.0), np.array(290.0), 1.0) - SIGMA * 300 ** 4) < 1e-9
    csv = "timestamp,temp_c\n" + "\n".join(
        f"2024-05-{d:02d}T{h:02d}:{m:02d}:00Z,{(41 if d in (10, 11, 12) else 37) - abs(h - 9) * 0.5:.0f}"
        for d in range(8, 15) for h in range(24) for m in (0, 30))
    hst = history(csv)
    assert hst["by_year"][2024]["ge40"] == 3 and hst["spells"][0]["days"] == 3, hst
    spiked = csv.replace("2024-05-08T09:30:00Z,37", "2024-05-08T09:30:00Z,49")      # one corrupt report
    assert spiked != csv and history(spiked)["hottest"][0]["max_c"] == 41, history(spiked)["hottest"][:2]
    arch = {"hourly": {"time": [f"2024-05-{d:02d}T{h:02d}:00" for d in (8, 9) for h in range(24)],
                       **{c: [40.0 + i % 2 + (h % 24 == 14) for h in range(48)] for i, c in enumerate(LEADS)}}}
    sk = skill(arch, daily_max(csv))
    assert [r["n"] for r in sk["by_lead"]] == [2, 2, 2, 2] and sk["by_lead"][0]["hits_40"] == 0, sk   # obs 37 °C both days
    assert sk["by_lead"][1]["bias"] == 5.0 and sk["by_lead"][0]["false_alarms_40"] == 2, sk["by_lead"]
    print("forecast ok: LW dry %.0f humid %.0f W/m2; spells %s" % (dry, humid, hst["spells"]))
