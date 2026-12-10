"""Ocean Intelligence Score — a measured, AgentProof-signed intelligence rating for the brain Ocean Code is running on.

Owner's vision (2026-12-09): a SERIES of coding agents — Ocean Code, then Dessert Code, Forest Code, Ice Code — each a
different measured level of intelligence, scored at scale, every score signed with AgentProof, and collected into our own
intelligence database (exposed over MCP). This module is the measurement + signing core of that database.

Score (0-100): correctness on the real fix-the-code bench (runs the code to grade), with small bonuses for efficiency
(fewer steps) and speed, and a penalty for unverified/looping. Each run is signed and appended to the ledger."""
import json
import os
import time


def _tier(score):
    # forward hook for the series: each named "Code" is an intelligence band
    for lo, name in ((90, "ICE"), (80, "FOREST"), (70, "DESSERT"), (55, "OCEAN"), (0, "TIDE")):
        if score >= lo:
            return name
    return "TIDE"


def _submit_to_db(oc, cfg, entry):
    """POST the signed score to the shared intelligence database (needs a license key in brains.cloud). Best effort."""
    import urllib.request
    cloud = (cfg.get("brains", {}).get("cloud") or {})
    key = cloud.get("api_key")
    base = (cloud.get("base_url") or "https://aioceanblue.com/api/oc/v1").rstrip("/")
    if not key:
        return False
    try:
        req = urllib.request.Request(base + "/iq/submit", data=json.dumps(entry).encode(),
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception:  # noqa: BLE001
        return False


def score(oc, cfg, tasks=None, out=print):
    """Run the bench on the current brain, compute a signed intelligence score, append it to the ledger. Returns the record."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rec = oc.bench(dict(cfg, proof=True), tasks=tasks, max_steps=12, out=lambda *a: None)
    passed, of = rec.get("passed", 0), rec.get("of", 0) or 1
    rows = (rec.get("tasks") or {}).values()
    steps = [r.get("steps") or 0 for r in rows if r.get("steps")]
    avg_steps = (sum(steps) / len(steps)) if steps else 0
    secs = rec.get("secs", 0)
    correctness = 100.0 * passed / of                      # the backbone: did the code actually work
    eff_bonus = max(0.0, 6 - max(0, avg_steps - 4)) if avg_steps else 0   # tight solutions score a little higher
    no_answer = rec.get("no_answer", 0)
    iq = round(max(0.0, min(100.0, correctness * 0.9 + eff_bonus - no_answer * 5)), 1)
    brain = rec.get("label") or rec.get("brain") or cfg.get("brain")
    model = (cfg.get("brains", {}).get(cfg.get("brain"), {}) or {}).get("model") or brain
    entry = {"t": int(time.time()), "when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
             "product": cfg.get("product", "Ocean Code"), "version": oc.VERSION, "brain": brain, "model": model,
             "score": iq, "tier": _tier(iq), "passed": passed, "of": of, "avg_steps": round(avg_steps, 1),
             "secs": secs, "no_answer": no_answer}
    try:
        pf = oc.Proof(oc._BenchId(), on=bool(cfg.get("proof", True)))
        entry["receipt"] = pf.sign("intelligence", {"score": iq, "tier": entry["tier"], "model": str(model),
                                                     "passed": passed, "of": of, "version": oc.VERSION})
    except Exception:  # noqa: BLE001
        entry["receipt"] = None
    led = os.path.join(oc.HOME, "intelligence_ledger.jsonl")
    oc._jl_add(led, entry)
    submitted = _submit_to_db(oc, cfg, entry)        # share it to the signed intelligence database (best effort)
    out("\n  " + oc.BOLD("◈ OCEAN INTELLIGENCE SCORE"))
    out("  " + oc.BOLD(f"  {iq}") + oc.GRAY(" / 100   ") + oc.FOAM("tier " + entry["tier"])
        + oc.GRAY(f"   ·  {passed}/{of} real tasks solved · {entry['avg_steps']} avg steps · {secs}s"))
    out(oc.GRAY(f"  model: {model}"))
    out(oc.GRAY("  signed with AgentProof · " if entry["receipt"] else "  (proof off) · ") + oc.GRAY("ledger: " + led))
    if submitted:
        out(oc.GRAY("  shared to the intelligence database · board: aioceanblue.com/api/oc/v1/iq/board"))
    prev = [r for r in oc._jl_read(led)[:-1] if r.get("model") == model]
    if prev:
        out(oc.GRAY(f"  last score for this model: {prev[-1].get('score')} ({prev[-1].get('when')})"))
    out(oc.GRAY("  series: TIDE < OCEAN < DESSERT < FOREST < ICE  — each a measured, signed level of coding intelligence"))
    return entry


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ocean_code as oc
    score(oc, oc.load_cfg())
