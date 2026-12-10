"""UrbanClime Intelligence — question answering grounded in the app's own outputs.

The API builds a FACTS pack (JSON) from the same functions that serve the maps: provenance, accuracy, hotspots,
HVI, forecast, optimizer plan. Answers may use ONLY those facts and cite the run ID they came from.

Two engines, same contract (`answer()` returns {answer, engine, citations, ...}):
  claude  when the Anthropic SDK finds credentials on the server (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an
          `ant auth login` profile): Claude Opus 5.5 reads the facts pack (cached prompt prefix) and the question.
          URBANCLIME_ASSISTANT=rules forces the rule engine (offline demos, tests).
          The facts leave the machine (Anthropic API): they are aggregate model outputs, no personal data.
          On any API error or refusal the rule-based engine answers and `note` says why.
  rules   keyword intents over the same facts, deterministic templates. Works offline.
Neither engine is a source of data: a question the facts cannot answer gets "not in the current outputs".
"""
from __future__ import annotations

import json
import os
import re

MODEL = "claude-opus-5-5"
SYSTEM = """You are UrbanClime Intelligence, the analyst inside UrbanClime, an urban-heat decision-support tool.
You answer questions from city officials and planners using ONLY the FACTS JSON supplied with each request.

Rules:
- Use only numbers, places and statements present in FACTS. Never estimate, extrapolate or recall outside data.
  If FACTS do not contain the answer, say exactly what is missing and which UrbanClime module would produce it.
- Cite the run each figure comes from as [run:<run_id>] using the run_id values in FACTS.
- Keep surface temperature (Ts, satellite-like skin temperature), air temperature (Ta, 2 m) and thermal comfort
  (UTCI) distinct; never call one the other.
- The Heat Vulnerability Index is a RELATIVE ranking of places within the area. Never describe it, or anything else
  here, as a probability of illness or death.
- Forecast outputs are model output, not official IMD warnings. Say so when discussing them.
- Intervention costs in FACTS are illustrative placeholders unless FACTS say otherwise; say so when quoting them.
- When FACTS state a data_source of "synthetic", say the figures come from a synthetic demo city.
- Quote accuracy figures with the dataset and split they come from (as given in FACTS).
- Be concise: short paragraphs or a short list; plain language for non-specialists."""

INTENTS = [  # (name, keywords) — every matching topic is answered (up to three), in this order
    ("limits", ("not know", "limitation", "limits", "cannot", "can't", "caveat", "weakness", "blind spot")),
    ("data", ("source", "provenance", "data", "satellite", "landsat", "resolution", "where does", "how was")),
    ("accuracy", ("accura", "rmse", "error", "valid", "trust", "reliab", "uncertain", "confiden", "sure", "how good", "how well")),
    ("forecast", ("forecast", "tomorrow", "next", "heatwave", "heat wave", "warning", "outlook", "week")),
    ("plan", ("budget", "optimi", "portfolio", "plan", "invest", "cost", "spend", "rupee", "inr", "money", "fund")),
    ("vulnerab", ("vulnerab", "hvi", "elderly", "children", "sensitiv", "who is", "risk")),
    ("interventions", ("tree", "cool roof", "green roof", "park", "water", "depav", "greening", "intervention", "cool")),
    ("hotspots", ("hot", "hottest", "warmest", "temperature", "where", "ward", "zone", "area")),
]


def _cite(facts: dict) -> str:
    return f"[run:{facts['run']['run_id']}]"


def _synthetic(facts: dict) -> str:
    return " (synthetic demo city — not real Patna data)" if facts["run"].get("synthetic") else ""


def rules(question: str, facts: dict) -> str:
    """Answer each topic the question names (up to three), from the facts only; a help line if it names none."""
    q = question.lower()
    intents = [name for name, kws in INTENTS if any(k in q for k in kws)][:3]
    return "\n\n".join(_topic(i, facts) for i in intents) if intents else _topic(None, facts)


def _topic(intent: str | None, facts: dict) -> str:
    c, run = _cite(facts), facts["run"]
    if intent == "limits":
        return "What the model does not know: " + " ".join(facts.get("limitations", [])[:8]) + f" {c}"
    if intent == "data":
        src = "; ".join(f"{s['name']}" + (f" ({s['acquired']})" if s.get("acquired") else "") for s in run.get("sources", [])[:8])
        return (f"Run {run['run_id']} for {run.get('date')} is a {run['data_mode']} run{_synthetic(facts)} over "
                f"{run['aoi']} on a {run['grid_m']} m grid. {run.get('resolution_note', '')} Inputs: {src or 'see Data Explorer'}. {c}")
    if intent == "accuracy":
        a = facts["accuracy"]
        return (f"Daytime surface temperature: {a['ts_day']}. Night surface temperature: {a['ts_night']}. "
                f"Air temperature: {a['ta']}. These are measured errors on held-out data, not guesses. {c}")
    if intent == "forecast":
        fc = facts.get("forecast") or {}
        if not fc.get("available"):
            return "No heat-risk outlook has been computed yet. Open Heat Forecast and run it (needs internet)."
        days = "; ".join(f"{d['date']}: modelled max air {d['max_ta_c']} °C, max UTCI {d['max_utci_c']} °C ({d['top_category']})"
                         for d in fc["days"])
        return f"{days}. {fc['disclaimer']} [run:{fc.get('run_id', run['run_id'])}]"
    if intent == "plan":
        op = facts.get("optimizer") or {}
        if not op.get("available"):
            top = (facts.get("hvi") or {}).get("top") or []
            lead = ("; ".join(f"{z['name']} (HVI {z['hvi']}, {z['category']}, {z['recommendation']})" for z in top[:3]))
            return ("No budget plan has been optimised yet, so there is no costed answer. Open Budget Optimizer, set a "
                    f"budget and run it. Unit costs are placeholders: {facts['interventions']['cost_note']}."
                    + (f" Until then, the most heat-vulnerable zones are: {lead}. {c}" if lead else ""))
        p = op["plan"]
        return (f"The last '{op['objective']}' plan spends {p['currency']} {p['capital']:,} on {p['zones']} zones and "
                f"cools air by ≥ 0.1 °C for about {p['population_benefited']:,} residents (range "
                f"{p['population_benefited_range'][0]:,}–{p['population_benefited_range'][1]:,}) and cools the surface "
                f"by ≥ 1 °C where {p['population_surface_cooled']:,} residents live (largest air cooling "
                f"{p['max_cooling_c']['ta']} °C, surface {p['max_cooling_c']['ts']} °C). "
                f"Costs: {facts['interventions']['cost_note']}. [run:{op.get('run_id', run['run_id'])}]")
    if intent == "vulnerab":
        h = facts.get("hvi") or {}
        if not h.get("top"):
            return "No Heat Vulnerability Index is available for this run."
        top = "; ".join(f"{z['name']} (HVI {z['hvi']}, {z['category']}, driven by {z['dominant_label'].lower()})"
                        for z in h["top"][:5])
        return (f"Most vulnerable zones (relative ranking within the area, not a health probability): {top}. "
                f"Suggested first action for {h['top'][0]['name']}: {h['top'][0]['recommendation']} {c}")
    if intent == "interventions":
        lit = facts["interventions"].get("literature", {})
        lines = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in list(lit.items())[:7])
        return (f"Modelled interventions: {', '.join(facts['interventions']['types'])}. Evidence ranges: {lines}. "
                "Use Cooling Planner to model one on the map; results depend on the area, its surroundings and the day.")
    if intent == "hotspots":
        hs = facts.get("hotspots") or []
        if not hs:
            return "No hotspot table is available for this run."
        top = "; ".join(f"{z['name']} (Ts {z['mean_ts']} °C, Ta {z['mean_ta']} °C)" for z in hs[:5])
        return (f"Hottest zones at {facts['hour']}:00 on {run.get('date')}{_synthetic(facts)} by mean surface "
                f"temperature: {top}. {c}")
    return ("I can answer from the current outputs about: hotspots, heat vulnerability (HVI), accuracy, data sources, "
            "the heat-risk outlook, interventions, budget plans and the model's limits. Try 'Which wards are hottest?'.")


def _client():
    """An Anthropic client if the SDK's credential chain finds any credential (API key, auth token, `ant auth login`
    profile, workload identity), else None. Credentials stay inside the SDK: never logged or returned."""
    if os.environ.get("URBANCLIME_ASSISTANT") == "rules":
        return None
    import anthropic
    try:
        c = anthropic.Anthropic()
    except anthropic.CredentialsError:      # e.g. ANTHROPIC_PROFILE names a profile that does not exist
        return None
    return c if (c.api_key or c.auth_token or c.credentials) else None


def _claude(client, question: str, facts: dict, history: list[dict]) -> str:
    resp = client.beta.messages.create(
        model=MODEL, max_tokens=4000, output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        system=[{"type": "text", "text": SYSTEM},
                {"type": "text", "text": "FACTS:\n" + json.dumps(facts, sort_keys=True, default=str),
                 "cache_control": {"type": "ephemeral"}}],          # stable per run: later questions read the cache
        messages=[*history, {"role": "user", "content": question}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined this question")
    return "".join(b.text for b in resp.content if b.type == "text").strip()


def answer(question: str, facts: dict, history: list[dict] | None = None) -> dict:
    history = [{"role": h["role"], "content": str(h["content"])[:4000]} for h in (history or [])[-6:]
               if h.get("role") in ("user", "assistant")]
    engine, note = "rules", None
    if client := _client():
        try:
            text, engine = _claude(client, question, facts, history), "claude"
        except Exception as e:  # noqa: BLE001 — any API failure falls back; only the error class is reported
            text, note = rules(question, facts), f"Claude unavailable ({type(e).__name__}); rule-based answer shown."
    else:
        text = rules(question, facts)
        note = ("Rule-based mode (no Anthropic credentials on the server: run `ant auth login` there, or set "
                "ANTHROPIC_API_KEY).")
    known = {facts["run"]["run_id"]} | {str(v) for v in _run_ids(facts)}
    cited = sorted(set(re.findall(r"\[run:([^\]\s]+)\]", text)))
    return {"answer": text, "engine": engine, "model": MODEL if engine == "claude" else None, "note": note,
            "citations": [c for c in cited if c in known], "unverified_citations": [c for c in cited if c not in known]}


def _run_ids(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "run_id" and v:
                yield v
            else:
                yield from _run_ids(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _run_ids(v)


if __name__ == "__main__":
    os.environ["URBANCLIME_ASSISTANT"] = "rules"
    f = {"run": {"run_id": "abc123", "date": "2024-05-01", "data_mode": "real", "data_source": "real", "aoi": "Patna",
                 "grid_m": 100, "sources": []}, "hour": 14,
         "accuracy": {"ts_day": "±3.5 °C", "ts_night": "not validated", "ta": "±1.7 °C"},
         "hotspots": [{"name": "Z1", "mean_ts": 45.1, "mean_ta": 39.0}], "hvi": {"top": []},
         "interventions": {"types": ["trees"], "cost_note": "placeholder", "literature": {}}}
    r = answer("Which zones are hottest?", f)
    assert r["engine"] == "rules" and "Z1" in r["answer"] and r["citations"] == ["abc123"], r
    assert "±3.5" in answer("How accurate is this?", f)["answer"]
    assert "not computed" in answer("forecast for tomorrow?", f)["answer"] or "No heat-risk" in answer("forecast?", f)["answer"]
    print("assistant ok:", r["answer"])
