"""Heat Action Intelligence report: 14 sections assembled from the facts the API already serves (no new numbers).

For the whole area or one zone (`area`, built by the route): the summary, population and land-cover sections then
describe that zone; the city-wide tables stay as context.

Each section: {id, title, text, table?: {columns, rows}}. The frontend prints it (browser print-to-PDF).
Missing inputs (no forecast run, no optimised plan, no airport history) give a section that says so and how to
produce it — never a placeholder figure.
"""
from __future__ import annotations


def _t(columns, rows):
    return {"columns": columns, "rows": rows}


def build(f: dict, hvi_rows: list[dict], em: dict, hist: dict | None, area: dict) -> list[dict]:
    run, acc = f["run"], f["accuracy"]
    cite = f"[run:{run['run_id']}]"
    synth = " SYNTHETIC DEMO CITY — figures test the software only." if run.get("synthetic") else ""
    hs, top = f.get("hotspots") or [], hvi_rows[:10]
    fc, op = f.get("forecast") or {}, f.get("optimizer") or {}
    out = []

    def sec(id_, title, text, table=None):
        out.append({"id": id_, "title": f"{len(out) + 1}. {title}", "text": text, **({"table": table} if table else {})})

    hot_names = {z["zone_id"] for z in hs}
    priority = [z for z in hvi_rows if z["zone_id"] in hot_names and z["category"] in ("High", "Very high")]
    lines = [f"Modelled day {run['date']} over {run['aoi']} ({run['grid_m']} m grid).{synth}"]
    if z := area.get("zone"):
        lines.append(f"This report focuses on {z['name']} ({area['km2']} km²): HVI {z['hvi']}, {z['category']} (rank "
                     f"{z['rank']} of {len(hvi_rows)} zones), mainly {z['dominant_label'].lower()}; {z['population']:,} "
                     f"residents; population-weighted surface temperature {z['mean_ts']} °C at the HVI hour.")
    if hs:
        lines.append(f"Hottest zone by mean surface temperature at {f['hour']}:00: {hs[0]['name']} ({hs[0]['mean_ts']} °C).")
    if top:
        lines.append(f"Highest relative heat vulnerability: {top[0]['name']} (HVI {top[0]['hvi']}, driven by "
                     f"{top[0]['dominant_label'].lower()}).")
    lines.append(f"{len(priority)} zone(s) are both among the 10 hottest and in the High / Very high HVI classes.")
    if fc.get("available"):
        worst = max(fc["days"], key=lambda d: d["max_utci_c"])
        lines.append(f"Outlook (model, not an IMD warning): peak UTCI {worst['max_utci_c']} °C on {worst['date']} "
                     f"({worst['top_category']}).")
    lines.append(f"Daytime surface-temperature accuracy: {acc['ts_day']}. {cite}")
    sec("summary", "Executive summary", " ".join(lines))

    sec("data", "Area, data and provenance",
        f"Run {run['run_id']} ({run['data_mode']} mode, model {run['model_version']}). {run['resolution_note']}",
        _t(["Source", "Acquired / period"], [[s["name"], s.get("acquired") or ""] for s in run.get("sources", [])]))

    sec("hazard", "Heat hazard — hottest zones",
        "Surface temperature (Ts) is the skin temperature a thermal satellite sees; air temperature (Ta) is at 2 m. "
        f"Both are model output for {run['date']} at {f['hour']}:00. {cite}",
        _t(["Rank", "Zone", "Mean Ts °C", "Mean Ta °C", "Residents"],
           [[z["rank"], z["name"], z["mean_ts"], z["mean_ta"], z["population"]] for z in hs]))

    sec("vulnerability", "Heat vulnerability (HVI)",
        "HVI ranks zones RELATIVE to each other from hazard, exposure, sensitivity (under-5 and 60+ share) and adaptive "
        "capacity (vegetation, imperviousness). It is not a probability of illness or death. Confidence = share of "
        f"Monte Carlo draws (weights and measured input error) in which the zone stays in the top 20 %. {cite}",
        _t(["Zone", "HVI", "Class", "Main driver", "Confidence top-20 %", "Residents", "Under-5 + 60+"],
           [[z["name"], z["hvi"], z["category"], z["dominant_label"], z["confidence_top20"], z["population"],
             z["vulnerable"]] for z in top]))

    who = area["name"]
    sec("exposure", "Population exposure",
        f"{who}: {area['population']:,} residents (modelled from gridded population data, not a census), of whom "
        f"{area['vulnerable']:,} are under 5 or older. {area['exposed_high']:,} live in High or Very high HVI cells, "
        f"{area['vulnerable_high']:,} of them under 5 or older. {cite}")

    names = {"roof": "Roofs", "paved": "Paving", "tree": "Trees", "lowveg": "Grass and crops", "bare": "Bare ground",
             "water": "Water"}
    height = (f" Median building height where there are buildings: {area['building_height_m']} m."
              if area.get("building_height_m") is not None else "")
    sec("landcover", "Vegetation and buildings",
        f"Share of {who}'s {area['km2']} km² by surface type, from the land-cover and building-footprint inputs "
        f"averaged to {run['grid_m']} m cells.{height} Mean NDVI on the scene day: {area['ndvi']}. {cite}",
        _t(["Surface", "Share of area"], [[names[k], f"{round(v * 100)} %"] for k, v in area["fractions"].items()]))

    sec("priority", "Priority zones (hot AND vulnerable)",
        "Zones among the 10 hottest that are also in the High or Very high HVI classes." if priority else
        "No zone is both among the 10 hottest and in the High / Very high HVI classes on this day.",
        _t(["Zone", "HVI class", "Mean Ts °C", "Residents"], [[z["name"], z["category"], z["mean_ts"], z["population"]]
                                                             for z in priority]) if priority else None)

    sec("actions", "Recommended first actions by zone",
        "Rule-based suggestions from each zone's land cover and main HVI driver; test them in Cooling Planner before "
        "committing (effects depend on the site and the day).",
        _t(["Zone", "Suggested action"], [[z["name"], z["recommendation"]] for z in
                                         ([area["zone"]] if area.get("zone") else [])
                                         + [z for z in (priority or top) if z is not area.get("zone")]][:10]))

    if fc.get("available"):
        sec("outlook", "Heat-risk outlook (model output)", fc["disclaimer"],
            _t(["Date", "Max Ta °C (model)", "Max UTCI °C", "Highest stress class", "Advice"],
               [[d["date"], d["max_ta_c"], d["max_utci_c"], d["top_category"], d["advice"]] for d in fc["days"]]))
    else:
        sec("outlook", "Heat-risk outlook", "Not computed for this report. Run Heat Forecast (needs internet) and "
                                              "regenerate. Official warnings: India Meteorological Department.")

    if hist and hist.get("available"):
        yrs = sorted(hist["by_year"].items())[-10:]
        sec("history", "Measured heat history (Patna airport)", hist["note"],
            _t(["Year", "Days with data", "Days ≥ 40 °C", "Days ≥ 45 °C", "Max °C"],
               [[y, v["days_with_data"], v["ge40"], v["ge45"], v["max"]] for y, v in yrs]))
    else:
        sec("history", "Measured heat history", "No station history loaded (Heat Forecast › History downloads the "
                                                   "Patna airport METAR record).")

    if op.get("available"):
        p = op["plan"]
        sec("investment", "Cooling investment plan",
            f"Objective: {op['objective']}. Budget {p['currency']} {op['budget']:,.0f}; capital {p['capital']:,}, "
            f"maintenance {p['maintenance_per_year']:,}/year, added water use {p['water_lpd']:,} L/day. "
            f"About {p['population_benefited']:,} residents get ≥ 0.1 °C air cooling at the scoring hour "
            f"(range {p['population_benefited_range'][0]:,}–{p['population_benefited_range'][1]:,}), and "
            f"{p['population_surface_cooled']:,} live in cells whose surface cools by ≥ 1 °C; the largest air cooling "
            f"is {p['max_cooling_c']['ta']} °C and the largest surface cooling {p['max_cooling_c']['ts']} °C. "
            f"Costs: {f['interventions']['cost_note']}. [run:{op['run_id']}]",
            _t(["Zone", "Intervention", "Area m²", "Capital", "Person-°C"],
               [[a["name"], a["type"], a["treated_m2"], a["capital"], a["person_degc"]] for a in p["allocation"][:15]]))
    else:
        sec("investment", "Cooling investment plan", "No plan optimised yet. Use Budget Optimizer, then regenerate.")

    sec("accuracy", "Model accuracy (measured)",
        f"Daytime surface temperature: {acc['ts_day']}. Night surface temperature: {acc['ts_night']}. "
        f"Air temperature: {acc['ta']}.")

    if em.get("available"):
        b = em["baselines"]
        sec("errors", "Where the model is less reliable",
            f"On {len(em['days'])} held-out Landsat days the spatial-pattern error is {b['model']} °C, against "
            f"{b['landcover_regression']} °C for a land-cover regression and {b['uniform']} °C for a uniform map. "
            "Errors by dominant land cover:",
            _t(["Land cover", "RMSE °C", "Pattern RMSE °C", "Bias °C", "Pixels"],
               [[k, round(v["rmse"], 2), round(v["pattern_rmse"], 2), round(v["bias"], 2), v["n"]]
                for k, v in em["by_class"].items()]))
    else:
        sec("errors", "Where the model is less reliable", em.get("note", "No held-out error map available."))

    sec("limits", "Limitations and disclaimers", " ".join(f.get("limitations", [])) +
        " HVI is relative and not a health-outcome probability. Forecasts are model output, not official warnings. "
        "Recommendations are analytical decision support from model output, not official government orders. "
        "Costs are illustrative unless replaced with local rates.")
    return out
