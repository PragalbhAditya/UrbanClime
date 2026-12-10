"""`python -m validation.report --mode real` — write docs/RESULTS.md from the calibration report and run manifests.

Every number in that file is copied from data/runs/<mode>/ by this script, never typed by hand, and carries the
run IDs it came from (TRD §12: every number quoted in the pitch traces to a run ID).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os

from core.config import ROOT, config_for, data_source
from core.paths import read_index, runs_dir


def _f(v, d=2):
    return "–" if v is None else f"{v:.{d}f}"


def render(cfg: dict) -> str:
    rd = runs_dir(cfg)
    rep = json.loads((rd / "calibration" / "report.json").read_text())
    latest = json.loads((rd / "latest.json").read_text())
    idx = read_index(cfg)
    src = data_source(cfg)
    m, ml, air = rep["metrics"], rep.get("ml", {}), rep.get("air", {})
    hold, prior = m["calibrated"]["holdout"]["all"], m["prior"]["holdout"]
    pat = (ml.get("holdout_pattern") or {}).get("physics_ml" if ml.get("shipped") else "physics") or {}
    am = pat.get("anomaly_metrics") or {}
    rob = rep.get("robustness") or {}
    lines = [
        f"# UrbanClime — measured accuracy ({src} data)",
        "",
        f"Generated {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC by `python -m validation.report --mode {cfg['mode']}` "
        f"from `data/runs/{cfg['mode']}/`. **Do not edit by hand**; re-run the script after `make calibrate model`.",
        "",
    ]
    if src == "synthetic":
        lines += ["> ⚠️ SYNTHETIC: these numbers test the pipeline on a generated city. They are not Patna results.", ""]
    lines += [
        "## Data used",
        "",
        f"- {len(idx['scenes'])} clear-sky Landsat 8/9 scenes "
        f"({', '.join(s['date'] for s in idx['scenes'])}); source: {idx.get('source', 'see index.json')}.",
        f"- Calibration scenes: {', '.join(rep['split']['train'])}.",
        f"- **Held-out scenes (never used for fitting):** {', '.join(rep['split']['holdout'])}.",
        "",
        "## Surface temperature vs held-out Landsat scenes (~10:20 IST)",
        "",
        "| Model | RMSE °C | MAE °C | R² | Bias °C | Cells |",
        "|---|---|---|---|---|---|",
        f"| Literature priors (no calibration) | {_f(prior['rmse'])} | {_f(prior['mae'])} | {_f(prior['r2'])} | {_f(prior['bias'])} | {prior['n']} |",
        f"| Calibrated physics | {_f(hold['rmse'])} | {_f(hold['mae'])} | {_f(hold['r2'])} | {_f(hold['bias'])} | {hold['n']} |",
    ]
    if ml.get("holdout"):
        h = ml["holdout"]["physics_ml"]
        lines.append(f"| Physics + ML correction ({'in use' if ml.get('shipped') else 'not in use'}) | {_f(h['rmse'])} | "
                     f"{_f(h['mae'])} | {_f(h['r2'])} | {_f(h['bias'])} | {h['n']} |")
    lines += ["", "TRD target NFR-04: RMSE ≤ 2.5 °C."]
    if am:
        lines += [
            "",
            "### Spatial pattern on the held-out days",
            "",
            f"After removing each day's overall offset, the model reproduces the pattern of heat across the city with "
            f"RMSE **{_f(am['rmse'])} °C**, R² **{_f(am['r2'])}**, mean spatial correlation **{_f(pat.get('mean_spatial_r'))}**. "
            "The daily offsets come mostly from the weather inputs (ERA5 air temperature, radiation, haze):",
            "",
            "| Held-out day | Offset °C | RMSE °C | RMSE after removing the offset °C | Spatial r |",
            "|---|---|---|---|---|",
        ] + [f"| {p['date']} | {p['offset']:+.2f} | {p['rmse']:.2f} | {p['rmse_offset_removed']:.2f} | {p['spatial_r']:.2f} |"
             for p in pat.get("per_scene", [])]
    pp = rep.get("pattern_holdout") or {}
    if pp.get("prior", {}).get("anomaly_metrics") and pp.get("calibrated", {}).get("anomaly_metrics"):
        a0, a1 = pp["prior"]["anomaly_metrics"], pp["calibrated"]["anomaly_metrics"]
        lines += ["", f"Effect of calibration on the held-out spatial pattern: RMSE {_f(a0['rmse'])} → {_f(a1['rmse'])} °C, "
                  f"R² {_f(a0['r2'])} → {_f(a1['r2'])} (literature priors → calibrated physics)."]
    if ml.get("cv"):
        cv = ml["cv"]["physics_ml"]
        lines += ["", f"ML spatial cross-validation (2 km blocks, calibration scenes): RMSE {_f(cv['rmse'])} °C, R² {_f(cv['r2'])}. "
                  f"Ship decision: {ml.get('reason')}."]
    if air.get("available"):
        lines += [
            "",
            "## 2 m air temperature vs Patna airport (VEPT METAR)",
            "",
            f"Fitted on the calibration days ({air['train_hours']} hours): coupling γ = {_f(air['gamma'])}, urban night term "
            f"β = {_f(air['urban_beta_k'])} K (fading out by {air.get('night_sw_wm2', 300):.0f} W m⁻² of sunlight), "
            f"mixing width σ₀ = {air['sigma0_m']:.0f} m.",
            "",
            "| Held-out days | RMSE °C |",
            "|---|---|",
            f"| ERA5-Land alone | {_f(air['rmse_era5_only']['holdout'])} |",
            f"| Model, default air parameters | {_f(air['rmse_default']['holdout'])} |",
            f"| Model, fitted air parameters | **{_f(air['rmse_fitted']['holdout'])}** |",
            "",
            f"{air['holdout_hours']} airport hours on {len(air['holdout_dates'])} held-out days. TRD target NFR-05: RMSE ≤ 1.5 °C. "
            "METAR temperatures are whole degrees (±0.5 °C).",
            "",
            "Bias by local hour on held-out days (model − airport, °C): " +
            ", ".join(f"{b['hour']:02d}h {b['bias']:+.1f}" for b in air.get("bias_by_hour_holdout", [])),
        ]
    lines += _served(cfg)
    if rob:
        lines += ["", "## Hotspot ranking robustness (NFR-06)", "",
                  f"Top-20 zone overlap at 14:00 on {rob['date']} when every calibrated parameter moves ±1 standard error: "
                  f"**{rob['top20_overlap']:.0%}** (target ≥ 80 %)."]
    lines += ["", "## Not yet validated", "",
              "- Street-level air temperature and night cooling across land-cover types: needs the 6–10 shielded loggers.",
              "- What-if cooling magnitudes: compared with published ranges only (see METHOD.md §7).", "",
              "## Run IDs", "", "| Day | run_id |", "|---|---|"] + [f"| {d} | `{r}` |" for d, r in latest["runs"].items()]
    return "\n".join(lines) + "\n"


def _served(cfg: dict) -> list[str]:
    """The maps the app actually serves, scored against the held-out scenes, plus simple baselines and HVI stability.
    Uses the API's own code path, so the numbers are what the Validation Lab shows."""
    import app.main  # noqa: F401  (mounts routes_v2; importing routes_v2 first is circular)
    from app import routes_v2 as R
    c = R.S.cfg()
    em = R.errormap_summary(c)
    if not em.get("available"):
        return []
    b, pl = em["baselines"], em["pooled"]
    out = ["", "## The served maps (what the app shows) vs held-out scenes", "",
           f"Every held-out pixel, scored on the exact maps the API serves (physics + ML as applied over the day): RMSE "
           f"**{_f(pl['rmse'])} °C**, bias {_f(pl['bias'])} °C, R² {_f(pl['r2'])}, pattern RMSE (each day's offset removed) "
           f"**{_f(em['pooled_pattern_rmse'])} °C**, {pl['n']} pixels.", "",
           "| Pattern RMSE °C on held-out days | |", "|---|---|",
           f"| UrbanClime served maps | **{_f(b['model'])}** |",
           f"| Land-cover regression fitted on the {b['train_days']} calibration scenes | {_f(b['landcover_regression'])} |",
           f"| Uniform (same temperature everywhere) | {_f(b['uniform'])} |", "",
           "| Land cover (dominant in cell) | RMSE °C | Bias °C | Pixels |", "|---|---|---|---|"]
    out += [f"| {k} | {_f(v['rmse'])} | {_f(v['bias'])} | {v['n']} |" for k, v in em["by_class"].items()]
    day = next(iter(R.S.latest(c)["runs"]))
    res, _ = R.hvi_for(c, day)
    sens = res["sensitivity"]
    out += ["", "## Heat Vulnerability Index stability", "",
            f"{sens['draws']} draws of random component weights plus hazard noise equal to the measured error: Spearman rank "
            f"correlation with the equal-weight ranking, median **{_f(sens['spearman_median'])}**, 5th percentile "
            f"{_f(sens['spearman_p05'])} (day {day}, 14:00). HVI is a relative ranking, not a "
            "probability of harm."]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["sample", "real"], default="real")
    a = ap.parse_args(argv)
    os.environ["URBANCLIME_MODE"] = a.mode        # before the first (cached) config load: the API code reads it
    cfg = config_for(a.mode)
    out = ROOT / "docs" / ("RESULTS.md" if a.mode == "real" else "RESULTS_SAMPLE.md")
    out.write_text(render(cfg))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
