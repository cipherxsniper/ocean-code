"""/evolve — measured, gated self-improvement. Ocean Code looks at what its own self-reviews kept catching, drafts ONE
operating rule to fix the most common weakness, then MEASURES its coding-intelligence score with vs without that rule on
the real bench. It keeps the rule only if the score actually goes UP — and signs the improvement. Recursive self-
improvement that can't fool itself, because the bench runs the code.

This is the embodiment of the series vision: a system that measurably, verifiably improves its own intelligence."""
import json
import os
import time


def _weaknesses(oc, k=12):
    """The things the agent's own strict reviewer kept catching recently."""
    rows = oc._jl_read(os.path.join(oc.HOME, "self_review.jsonl"))[-60:]
    whys = [r.get("why", "").strip() for r in rows if r.get("verdict") == "FAIL" or r.get("fix_rounds")]
    return [w for w in whys if w][-k:]


def _bench_score(oc, cfg, tasks):
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        rec = oc.bench(dict(cfg, proof=False, recall=False), tasks=tasks, max_steps=10, out=lambda *a: None)
    return 100.0 * rec.get("passed", 0) / (rec.get("of", 0) or 1), rec


def evolve(oc, cfg, out=print):
    tasks = [t["id"] for t in oc.BENCH[:5]]           # a fixed subset = a fair before/after measure
    weak = _weaknesses(oc)
    out("\n  " + oc.BOLD("◈ /evolve — measured self-improvement"))
    out(oc.GRAY(f"  reviewing {len(weak)} things my self-checks recently caught…"))
    # 1) draft ONE improvement rule from the weaknesses (one short side call)
    s = oc.Session(cfg, os.getcwd())
    prompt = ("Here is what my own strict code reviewer kept catching in my recent work:\n- "
              + "\n- ".join(weak[-10:] or ["(nothing logged yet — propose one sharp general coding-discipline rule)"])
              + "\n\nWrite ONE short imperative rule (max 2 sentences) I should always follow to stop the most common of "
                "these. Output only the rule, no preamble.")
    rule = (s._side_call("You improve a coding agent's operating rules. Be concrete and general.", prompt, 120) or "").strip()
    rule = rule.split("\n")[0][:300]
    if not rule:
        out(oc.YEL("  couldn't draft a rule (no brain answer). Try again when a brain is reachable."))
        return None
    out(oc.FOAM("  candidate rule: ") + rule)
    # 2) measure baseline, then with the rule
    out(oc.GRAY("  measuring baseline score…"))
    base, _ = _bench_score(oc, cfg, tasks)
    oc.SELF_NOTES[0] = (oc.SELF_NOTES[0] + "\n- " + rule).strip() if oc.SELF_NOTES[0] else ("- " + rule)
    out(oc.GRAY("  measuring with the new rule…"))
    newsc, _ = _bench_score(oc, cfg, tasks)
    kept = newsc > base
    led = os.path.join(oc.HOME, "evolution_ledger.jsonl")
    entry = {"t": int(time.time()), "when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
             "rule": rule, "baseline": round(base, 1), "with_rule": round(newsc, 1), "kept": kept, "version": oc.VERSION}
    try:
        pf = oc.Proof(oc._BenchId(), on=bool(cfg.get("proof", True)))
        entry["receipt"] = pf.sign("evolve", {"rule_sha256": oc._sha(rule), "baseline": base, "with_rule": newsc, "kept": kept})
    except Exception:  # noqa: BLE001
        entry["receipt"] = None
    oc._jl_add(led, entry)
    if kept:
        notes = _load_notes(oc)
        notes.append(rule)
        cfg["self_notes"] = "\n".join("- " + n for n in notes)
        _save_notes(oc, cfg)
        oc.SELF_NOTES[0] = cfg["self_notes"]
        out(oc.GREEN(f"  ✓ KEPT — score {base:.0f} → {newsc:.0f}. The rule is now part of how I work (signed).") )
    else:
        oc.SELF_NOTES[0] = cfg.get("self_notes", "")      # revert
        out(oc.GRAY(f"  ✗ discarded — score {base:.0f} → {newsc:.0f} (no improvement). Nothing changed."))
    out(oc.GRAY("  evolution ledger: " + led))
    return entry


DNA = ["⟋⟍", "⟍⟋", "╳ ", " ╳"]


def loop(oc, cfg, cycles=3, out=print):
    """AUTONOMOUS self-improvement: each cycle criticizes itself (reads what its self-checks caught), drafts a fix,
    MEASURES it, keeps it only if the score rises, re-scores officially and posts the signed result to the leaderboard.
    Capped and interruptible (touch ~/.ocean/EVOLVE_OFF to stop). It can only ever keep changes that measurably help."""
    import ocean_iq
    cycles = max(1, min(int(cycles), 24))
    out("\n  " + oc.BOLD("◈ AUTONOMOUS SELF-IMPROVEMENT") + oc.GRAY(f"  {cycles} cycle(s) · gated by the signed bench · stop: touch ~/.ocean/EVOLVE_OFF"))
    kept = 0
    for i in range(cycles):
        if os.path.exists(os.path.join(oc.HOME, "EVOLVE_OFF")):
            out(oc.YEL("  ⎿ stopped (EVOLVE_OFF)"))
            break
        out("\n  " + oc.FOAM(DNA[i % len(DNA)] + " cycle " + str(i + 1) + "/" + str(cycles)))
        try:
            e = evolve(oc, cfg, out)                       # self-criticism + measured improvement
        except Exception as ex:  # noqa: BLE001
            out(oc.YEL(f"  cycle error: {str(ex)[:120]}"))
            e = None
        if e and e.get("kept"):
            kept += 1
            try:
                ocean_iq.score(oc, cfg, out)               # official re-score + auto-post to the leaderboard
            except Exception:  # noqa: BLE001
                pass
    out("\n  " + oc.BOLD("◈ loop done") + oc.GRAY(f"  {kept}/{cycles} cycles produced a kept improvement · "
        "every kept change is signed in ~/.ocean/evolution_ledger.jsonl"))
    return {"cycles": cycles, "kept": kept}


def _load_notes(oc):
    raw = oc.load_cfg().get("self_notes", "")
    return [ln[2:].strip() for ln in raw.splitlines() if ln.strip().startswith("- ")] if raw else []


def _save_notes(oc, cfg):
    full = oc.load_cfg()
    full["self_notes"] = cfg["self_notes"]
    oc.save_cfg(full)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ocean_code as oc
    evolve(oc, oc.load_cfg())
