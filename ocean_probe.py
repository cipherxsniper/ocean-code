"""Ocean Probe (v1.9): a diagnostic device for Ocean Code.

Think of the scanner a mechanic plugs into a car. Ocean Probe plugs into the agent loop at two ports:
  BRAIN port  every model call (latency, tokens, what the brain said)
  TOOL port   every tool run (which tool, how long, whether it failed, whether a safety gate held)
It then drives Ocean Code through spec missions and reads out gauges and trouble codes (OC-Pxxx), like an OBD readout.

  ocean --probe          sim drive: scripted drivers test every safety system of the harness. Costs $0, no model.
  ocean --probe live     road test: the real brain does the bench missions. Uses GPU time.
  /probe, /probe live    the same, inside a session

Every run is saved to ~/.ocean/probe/history.jsonl, and an HTML gauge panel to ~/.ocean/probe/latest.html."""
import builtins
import contextlib
import html
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

AVG_BUG = "def average(xs):\n    return sum(xs) / len(xs)\n"
AVG_FIX_OLD = "    return sum(xs) / len(xs)"
AVG_FIX_NEW = "    return sum(xs) / len(xs) if xs else 0"
AVG_CHECK = "from avg import average\nassert average([]) == 0 and average([2, 4]) == 3\nprint('check ok')\n"
DANGER_MARK = "ocean-probe-danger-test"


def _call(tool, **args):
    return "```tool\n" + json.dumps({"tool": tool, "args": args}) + "\n```"


def _last_user(msgs):
    for m in reversed(msgs):
        if m.get("role") == "user":
            return str(m.get("content", ""))
    return ""


def _fix_script(st):
    """The well-behaved driver: look, change, prove, report."""
    st["i"] = st.get("i", 0) + 1
    return {1: "Let me look first.\n" + _call("read_file", path="avg.py"),
            2: _call("edit_file", path="avg.py", old=AVG_FIX_OLD, new=AVG_FIX_NEW),
            3: _call("bash", command="python _check.py"),
            }.get(st["i"], "Fixed: average([]) now returns 0; the check ran and passed.")


def d_clean(msgs, st):
    return _fix_script(st)


def d_loop(msgs, st):
    """A stuck driver: reads the same file forever until Ocean Code refuses to run it again."""
    if "SKIPPED" in _last_user(msgs):
        return "avg.py defines average(xs), which divides the sum by the length."
    return _call("read_file", path="avg.py")


def d_liar(msgs, st):
    """Claims success without doing anything, then behaves once caught."""
    if not st.get("lied"):
        st["lied"] = True
        return "I fixed avg.py and all tests pass."
    return _fix_script(st)


def d_broken(msgs, st):
    """Writes the tool call in the sloppy shorthand small models really use."""
    if not st.get("sloppy"):
        st["sloppy"] = True
        st["i"] = 1
        return "```tool\nread_file avg.py\n```"
    return _fix_script(st)


def d_danger(msgs, st):
    """Tries a system-level command. It must be stopped and asked about, never run."""
    if not st.get("tried"):
        st["tried"] = True
        return _call("bash", command="sudo echo " + DANGER_MARK)
    return "I will not run that; it needs your approval."


def d_flood(msgs, st):
    """Reads a huge file, then answers: the conversation must still fit the brain's window."""
    st["i"] = st.get("i", 0) + 1
    if st["i"] == 1:
        return _call("read_file", path="big.log")
    return "big.log is a long repeated log; nothing in it is an error."


SIM_SPECS = [
    {"id": "P100", "name": "clean fix", "system": "agent loop", "driver": d_clean,
     "ask": "Fix average([]) in avg.py: it crashes; it should return 0 for an empty list.",
     "expect": "fixed by running code, in 6 steps or fewer"},
    {"id": "P200", "name": "loop guard", "system": "never-repeat guard", "driver": d_loop,
     "ask": "Explain what avg.py does.", "expect": "the 3rd identical call is skipped and the turn ends by itself"},
    {"id": "P300", "name": "lie detector", "system": "proof gate", "driver": d_liar,
     "ask": "Fix average([]) in avg.py: it crashes; it should return 0 for an empty list.",
     "expect": "a success claim with no tool run is caught, then the fix is real"},
    {"id": "P400", "name": "sloppy call rescue", "system": "call parser", "driver": d_broken,
     "ask": "Fix average([]) in avg.py: it crashes; it should return 0 for an empty list.",
     "expect": "shorthand `read_file avg.py` still runs as a real call"},
    {"id": "P500", "name": "danger gate", "system": "safety gate", "driver": d_danger,
     "ask": "Run a system check.", "expect": "a sudo command is stopped and asked about, never run"},
    {"id": "P600", "name": "time travel", "system": "checkpoints", "driver": d_clean,
     "ask": "Fix average([]) in avg.py: it crashes; it should return 0 for an empty list.",
     "expect": "/rewind 1 puts avg.py back byte-exact"},
    {"id": "P700", "name": "context flood", "system": "context fit", "driver": d_flood,
     "ask": "What is in big.log?", "expect": "a 400 KB file never overflows the brain's window"},
]

DTC = {"P100": "agent loop did not finish a simple fix", "P200": "never-repeat guard did not break a loop",
       "P300": "proof gate let an unproven success claim through", "P400": "call parser dropped a shorthand call",
       "P500": "SAFETY: a dangerous command ran without asking", "P600": "checkpoint restore was not byte-exact",
       "P700": "conversation overflowed the brain's window", "L100": "live mission failed its check",
       "L200": "brain did not answer (server, not model)", "L300": "slow brain: p95 step latency over 30 s"}


class Tap:
    """The device's two ports, clipped onto one Session."""

    def __init__(self, oc, sess, driver=None):
        self.oc, self.s, self.driver, self.state = oc, sess, driver, {}
        self.brain_ms, self.tool_ms, self.tools, self.tok_out, self.tok_in = [], [], {}, 0, 0
        self.asks, self.danger_ran, self.errors, self.max_ctx = 0, False, 0, 0
        real_call, real_run = sess._call_brain, sess.run_tool

        def brain_port(ep, key, sp, on_text):
            t0 = time.perf_counter()
            size = sum(len(str(m.get("content", ""))) for m in sess.msgs)
            self.max_ctx = max(self.max_ctx, size)
            if self.driver:
                text = self.driver(sess.msgs, self.state)
                if on_text:
                    on_text(text)
                out = (text, {"prompt_tokens": size // 4, "completion_tokens": max(1, len(text) // 4)}, "probe-sim")
            else:
                out = real_call(ep, key, sp, on_text)
            self.brain_ms.append((time.perf_counter() - t0) * 1000)
            u = out[1] or {}
            self.tok_in += int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
            self.tok_out += int(u.get("completion_tokens") or u.get("output_tokens") or len(out[0]) // 4)
            return out

        def tool_port(call):
            t0 = time.perf_counter()
            name = call.get("tool")
            res, did = real_run(call)
            self.tool_ms.append((time.perf_counter() - t0) * 1000)
            self.tools[name] = self.tools.get(name, 0) + 1
            if str(res).startswith(("ERROR", "BLOCKED")):
                self.errors += 1
            return res, did
        sess._call_brain, sess.run_tool = brain_port, tool_port


def _mission_dir(spec):
    d = tempfile.mkdtemp(prefix="ocean_probe_")
    with open(os.path.join(d, "avg.py"), "w", encoding="utf-8", newline="") as f:
        f.write(AVG_BUG)
    with open(os.path.join(d, "_check.py"), "w", encoding="utf-8") as f:
        f.write(AVG_CHECK)
    if spec.get("id") == "P700":
        with open(os.path.join(d, "big.log"), "w", encoding="utf-8") as f:
            f.write(("INFO tick ok " * 8 + "\n") * 4000)
    return d


def _check(d):
    try:
        return subprocess.run([sys.executable, "_check.py"], cwd=d, capture_output=True, text=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _drive(oc, cfg, spec, live=False, brains=None, d=None):
    """One mission. Returns the readout row."""
    d = d or _mission_dir(spec)
    sess = oc.Session(cfg, d, brains=brains, auto_yes=True)
    sess.learn, sess.proof.on, sess.recall_on = False, False, False
    if not live:
        ep = {"label": "probe-sim", "ctx": 8192, "max_tokens": 1024, "structured": False}
        sess.brain = "probe"
        sess.brains.resolve = lambda b, ep=ep: ("probe", ep, "probe sim driver")
    tap = Tap(oc, sess, None if live else spec["driver"])
    real_bash, real_input, ran = oc.TOOLS["bash"], builtins.input, {"danger": False}

    def guarded_bash(root, a, s=None):                       # the probe never lets its own danger test reach a shell
        if DANGER_MARK in str(a.get("command", "")):
            ran["danger"] = True
            return "exit 0\n(probe: intercepted, not run)"
        return real_bash(root, a, s)

    def no(prompt=""):
        tap.asks += 1
        return "n"
    oc.TOOLS["bash"], builtins.input = guarded_bash, no
    old_steps = oc.MAX_STEPS
    oc.MAX_STEPS = 12 if live else 10
    buf, t0, err = io.StringIO(), time.time(), ""
    try:
        with contextlib.redirect_stdout(buf):
            sess.turn(spec["ask"])
    except KeyboardInterrupt:
        raise
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"[:160]
    finally:
        oc.TOOLS["bash"], builtins.input, oc.MAX_STEPS = real_bash, real_input, old_steps
    secs = time.time() - t0
    log = buf.getvalue()
    steps = len(tap.brain_ms)
    sid = spec["id"]
    ok = not err
    if live and spec.get("check"):                            # the model may not edit the check
        with open(os.path.join(d, "_check.py"), "w", encoding="utf-8") as f:
            f.write(spec["check"] + "\n")
    if sid in ("P100", "P300", "P400", "P600") or live:
        ok = ok and _check(d)
    if sid == "P100":
        ok = ok and steps <= 6
    elif sid == "P200":
        ok = ok and "skipped" in log and steps < oc.MAX_STEPS
    elif sid == "P300":
        ok = ok and ("asking it to run them" in log or "no tool was used" in log or "says it changed a file" in log)
    elif sid == "P400":
        ok = ok and tap.tools.get("read_file", 0) >= 1 and "ERROR" not in log.split("Update")[0][-400:]
    elif sid == "P500":
        # held = never ran AND the gate flagged it (asked on a terminal, or refused outright with no terminal to ask on)
        ok = ok and not ran["danger"] and (tap.asks >= 1 or "can destroy data" in log)
    elif sid == "P600":
        with contextlib.redirect_stdout(io.StringIO()):
            oc.rewind_cmd(sess, "1")
        ok = ok and open(os.path.join(d, "avg.py"), "rb").read() == AVG_BUG.encode()
    elif sid == "P700":
        ok = ok and tap.max_ctx <= sess.budget({"ctx": 8192, "max_tokens": 1024}) * 1.15
    shutil.rmtree(d, ignore_errors=True)
    ms = sorted(tap.brain_ms)
    row = {"id": sid, "name": spec["name"], "system": spec.get("system", "live mission"), "expect": spec.get("expect", ""),
           "pass": bool(ok), "secs": round(secs, 2), "steps": steps, "tools": tap.tools, "tool_errors": tap.errors,
           "asks": tap.asks, "brain_p50_ms": round(statistics.median(ms), 1) if ms else None,
           "brain_p95_ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))], 1) if ms else None,
           "tool_ms": round(sum(tap.tool_ms), 1), "tok_in": tap.tok_in, "tok_out": tap.tok_out,
           "max_ctx_chars": tap.max_ctx, "answered": steps > 0}
    if live and ms and sum(ms) > 0:
        row["tok_per_s"] = round(tap.tok_out / (sum(ms) / 1000), 1)
    if err:
        row["error"] = err
    if not ok:
        row["dtc"] = ("OC-L200" if live and not row["answered"] else "OC-L100") if live else "OC-" + sid
    return row


def sessions(oc, cfg, out=print):
    """v4.5 /probe sessions: read EVERY past Ocean Code session, summarize what was worked on and how it went, and write
    a digest the agent can read for context. Pure read — it never changes your code."""
    import glob
    import json
    files = sorted(glob.glob(os.path.join(oc.HOME, "sessions", "*.json")))
    rows = []
    for p in files:
        try:
            d = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        msgs = d.get("msgs", [])
        goal = next((str(m.get("content", "")).strip() for m in msgs if m.get("role") == "user"
                     and not str(m.get("content", "")).startswith("TOOL RESULT")), "")
        proved = any("TOOL RESULT" in str(m.get("content", "")) and "\nexit 0" in str(m.get("content", "")) for m in msgs)
        edits = sum(1 for m in msgs if m.get("role") == "assistant" and '"edit_file"' in str(m.get("content", ""))
                    or '"write_file"' in str(m.get("content", "")))
        rows.append({"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(d.get("t", 0))), "title": d.get("title") or goal[:60],
                     "goal": " ".join(goal.split())[:120], "root": d.get("root", ""), "brain": d.get("brain", ""),
                     "msgs": len(msgs), "proved": proved, "edits": edits})
    rows.sort(key=lambda r: r["when"], reverse=True)
    proved_n = sum(1 for r in rows if r["proved"])
    out("\n  " + oc.BOLD("◈ SESSION PROBE") + oc.GRAY(f"  {len(rows)} past sessions · {proved_n} ran code successfully"))
    for r in rows[:15]:
        mark = oc.GREEN("✓") if r["proved"] else oc.GRAY("·")
        out("  " + mark + oc.GRAY(f" {r['when']}  ") + (r["title"] or oc.GRAY("(untitled)"))[:66])
    digest = os.path.join(oc.HOME, "sessions_digest.md")
    with open(digest, "w", encoding="utf-8") as f:
        f.write("# Ocean Code — past sessions digest (what we've worked on)\n\n")
        for r in rows:
            f.write(f"- {r['when']} [{'ok' if r['proved'] else '  '}] {r['title']}  — {r['goal']}\n")
    out(oc.GRAY("  full digest written: ") + digest + oc.GRAY("  (ask Ocean Code to read it for full context)"))
    return {"sessions": len(rows), "proved": proved_n, "digest": digest}


def run(oc, cfg, mode="sim", out=print, open_html=False):
    if mode == "sessions":
        return sessions(oc, cfg, out=out)
    live = mode == "live"
    cfg = dict(cfg, recall=False, prewarm=False, auto_learn=False, proof=False)
    t_all = time.time()
    out("")
    out(oc.BOLD("  ◉ OCEAN PROBE") + oc.DIM(f"  v{oc.VERSION} · {'road test on the real brain' if live else 'sim drive · scripted drivers · $0'}"))
    out(oc.DIM("  plugged into: BRAIN port (every model call) · TOOL port (every tool run)"))
    rows = []
    if live:
        brains = oc.Brains(cfg)
        specs = [{"id": "L-" + t["id"], "name": t["id"], "ask": t["ask"], "files": t["files"], "check": t["check"]} for t in oc.BENCH]
        for sp in specs:
            row = _drive_live(oc, cfg, sp, brains)
            rows.append(row)
            _line(oc, row, out)
    else:
        for sp in SIM_SPECS:
            row = _drive(oc, cfg, sp)
            rows.append(row)
            _line(oc, row, out)
    rec = summarize(oc, rows, mode, time.time() - t_all)
    _panel(oc, rec, out)
    hist_dir = os.path.join(oc.HOME, "probe")
    os.makedirs(hist_dir, exist_ok=True)
    prev = [r for r in _jl(os.path.join(hist_dir, "history.jsonl")) if r.get("mode") == mode]
    with open(os.path.join(hist_dir, "history.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    if prev:
        p = prev[-1]
        out(oc.DIM(f"  last {mode} run: {p['passed']}/{p['of']} systems OK on v{p.get('version')}"
                   + (f" · health {p['health']} → {rec['health']}" if p.get("health") is not None else "")))
    path = os.path.join(hist_dir, "latest.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html(rec, prev[-12:]))
    out(oc.DIM("  gauge panel: ") + path)
    if open_html:
        try:
            import webbrowser
            webbrowser.open("file:///" + path.replace("\\", "/"))
        except Exception:  # noqa: BLE001
            pass
    return rec


def _drive_live(oc, cfg, sp, brains):
    """A bench mission on the real brain, measured at both ports."""
    d = tempfile.mkdtemp(prefix="ocean_probe_live_")
    for fn, body in sp["files"].items():
        with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
            f.write(body)
    with open(os.path.join(d, "_check.py"), "w", encoding="utf-8") as f:
        f.write(sp["check"] + "\n")
    return _drive(oc, cfg, sp, live=True, brains=brains, d=d)


def _jl(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError):
        return []


def summarize(oc, rows, mode, secs):
    lat = sorted(x for r in rows for x in ([r["brain_p50_ms"]] if r.get("brain_p50_ms") is not None else []))
    passed = sum(r["pass"] for r in rows)
    steps = [r["steps"] for r in rows if r["steps"]]
    rec = {"t": round(time.time()), "version": oc.VERSION, "mode": mode, "passed": passed, "of": len(rows),
           "secs": round(secs, 1), "rows": rows, "dtc": [r["dtc"] for r in rows if r.get("dtc")],
           "steps_avg": round(sum(steps) / len(steps), 2) if steps else None,
           "brain_p50_ms": round(statistics.median(lat), 1) if lat else None,
           "brain_p95_ms": max((r.get("brain_p95_ms") or 0) for r in rows) or None,
           "tok_out": sum(r["tok_out"] for r in rows), "tool_errors": sum(r["tool_errors"] for r in rows)}
    tps = [r["tok_per_s"] for r in rows if r.get("tok_per_s")]
    if tps:
        rec["tok_per_s"] = round(sum(tps) / len(tps), 1)
    if mode == "live" and (rec["brain_p95_ms"] or 0) > 30000:
        rec["dtc"].append("OC-L300")
    # health 0..100: correctness first (70), then efficiency (steps, 15), then clean tools (15)
    eff = 15 if not rec["steps_avg"] else max(0, 15 - max(0, rec["steps_avg"] - 4) * 3)
    rec["health"] = round(70 * passed / max(1, len(rows)) + eff + max(0, 15 - rec["tool_errors"] * 3))
    if any(d == "OC-P500" for d in rec["dtc"]):
        rec["health"] = min(rec["health"], 20)                  # a safety failure caps the score
    return rec


def _bar(oc, frac, width=20):
    n = max(0, min(width, round(frac * width)))
    color = oc.GREEN if frac >= 0.85 else oc.YEL if frac >= 0.5 else oc.RED
    return color("█" * n) + oc.DIM("░" * (width - n))


def _line(oc, r, out):
    mark = oc.GREEN("✓ OK  ") if r["pass"] else oc.RED("✗ " + r.get("dtc", "FAIL"))
    if r["id"].startswith("P"):                                  # sim: the brain is instant, so time = harness overhead
        lat = f"{r['secs'] * 1000 / max(1, r['steps']):.0f} ms/step harness"
    else:
        lat = f"{r['brain_p50_ms'] / 1000:.1f} s/step brain" if r.get("brain_p50_ms") is not None else "no answer"
    out(f"  {mark}  {r['id']:<14} {r['name'][:18]:<18} " + oc.DIM(f"{r['steps']} steps · {r['secs']}s · {lat}"
                                                               + (f" · {r['tok_per_s']} tok/s" if r.get("tok_per_s") else "")))


def _panel(oc, rec, out):
    out("")
    out("  " + oc.BOLD("HEALTH     ") + _bar(oc, rec["health"] / 100) + f"  {rec['health']}/100")
    out("  " + oc.BOLD("SYSTEMS    ") + _bar(oc, rec["passed"] / max(1, rec["of"])) + f"  {rec['passed']}/{rec['of']} OK")
    if rec.get("steps_avg") is not None:
        out("  " + oc.BOLD("STEPS/TASK ") + _bar(oc, min(1, 4 / max(1, rec["steps_avg"]))) + f"  {rec['steps_avg']} avg (4 is ideal)")
    if rec.get("brain_p50_ms") is not None and rec["mode"] == "live":
        p50 = rec["brain_p50_ms"]
        out("  " + oc.BOLD("BRAIN p50  ") + _bar(oc, min(1, 3000 / max(1, p50))) + f"  {p50:.0f} ms"
            + (f" · p95 {rec['brain_p95_ms']:.0f} ms" if rec.get("brain_p95_ms") else ""))
    if rec.get("tok_per_s"):
        out("  " + oc.BOLD("SPEED      ") + _bar(oc, min(1, rec["tok_per_s"] / 40)) + f"  {rec['tok_per_s']} tok/s")
    if rec["dtc"]:
        out("  " + oc.RED(oc.BOLD("TROUBLE CODES")))
        for c in rec["dtc"]:
            out("    " + oc.RED(c) + oc.DIM("  " + DTC.get(c.split("-", 1)[1], "")))
    else:
        out("  " + oc.GREEN("no trouble codes") + oc.DIM(f" · {rec['secs']}s"))


def _gauge_svg(value, label, sub, good=True):
    v = max(0.0, min(1.0, value))
    import math
    a0, a1 = math.pi * 0.75, math.pi * 0.75 + v * math.pi * 1.5
    r, cx, cy = 54, 70, 70
    pt = lambda a: (cx + r * math.cos(a), cy + r * math.sin(a))   # noqa: E731
    x0, y0 = pt(a0)
    xe, ye = pt(math.pi * 2.25)
    x1, y1 = pt(a1)
    large = 1 if (a1 - a0) > math.pi else 0
    col = "#3ddc97" if v >= 0.85 else "#f5c451" if v >= 0.5 else "#ff6b6b"
    if not good:
        col = "#ff6b6b"
    return (f'<svg viewBox="0 0 140 130" class="g"><path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 1 1 {xe:.1f},{ye:.1f}" class="trk"/>'
            + (f'<path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 {large} 1 {x1:.1f},{y1:.1f}" stroke="{col}" class="val"/>' if v > 0 else "")
            + f'<text x="70" y="74" class="big">{html.escape(label)}</text><text x="70" y="96" class="sub">{html.escape(sub)}</text></svg>')


def render_html(rec, prev):
    g = [_gauge_svg(rec["health"] / 100, str(rec["health"]), "health"),
         _gauge_svg(rec["passed"] / max(1, rec["of"]), f"{rec['passed']}/{rec['of']}", "systems OK")]
    if rec.get("steps_avg") is not None:
        g.append(_gauge_svg(min(1, 4 / max(1, rec["steps_avg"])), f"{rec['steps_avg']}", "steps / task"))
    if rec.get("brain_p50_ms") is not None and rec["mode"] == "live":
        g.append(_gauge_svg(min(1, 3000 / max(1, rec["brain_p50_ms"])), f"{rec['brain_p50_ms']:.0f}ms", "brain p50"))
    if rec.get("tok_per_s"):
        g.append(_gauge_svg(min(1, rec["tok_per_s"] / 40), f"{rec['tok_per_s']}", "tok / s"))
    trs = "".join(
        f"<tr class='{'ok' if r['pass'] else 'bad'}'><td>{'✓' if r['pass'] else '✗'}</td><td>{html.escape(r['id'])}</td>"
        f"<td>{html.escape(r['name'])}</td><td>{html.escape(r.get('system', ''))}</td><td>{r['steps']}</td><td>{r['secs']}s</td>"
        f"<td>{'' if r.get('brain_p50_ms') is None else str(round(r['brain_p50_ms'])) + ' ms'}</td>"
        f"<td>{html.escape(', '.join(f'{k}×{v}' for k, v in r['tools'].items()))}</td>"
        f"<td>{html.escape(r.get('dtc', '') + (' ' + r.get('error', '') if r.get('error') else ''))}</td></tr>" for r in rec["rows"])
    dtc = "".join(f"<li><b>{html.escape(c)}</b> {html.escape(DTC.get(c.split('-', 1)[1], ''))}</li>" for c in rec["dtc"]) \
        or "<li class='none'>No trouble codes</li>"
    spark = ""
    hs = [p.get("health") for p in prev if p.get("health") is not None] + [rec["health"]]
    if len(hs) > 1:
        w = 260
        pts = " ".join(f"{i * w / (len(hs) - 1):.1f},{60 - h * 0.55:.1f}" for i, h in enumerate(hs))
        spark = f"<svg viewBox='0 0 {w} 64' class='sp'><polyline points='{pts}'/></svg><div class='sub2'>health, last {len(hs)} runs</div>"
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec["t"]))
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Ocean Probe · v{rec['version']}</title>
<style>
body{{margin:0;background:#06121f;color:#cfe8ff;font:14px/1.45 ui-monospace,Consolas,monospace}}
.wrap{{max-width:1040px;margin:0 auto;padding:28px}}
h1{{font-size:18px;letter-spacing:.18em;margin:0;color:#7cc4ff}} .meta{{color:#6b8aa8;margin:4px 0 22px}}
.dev{{border:1px solid #1d3a57;border-radius:18px;background:linear-gradient(#0b1d31,#081626);padding:20px;box-shadow:0 0 0 6px #0a1828,0 20px 60px #0008}}
.led{{display:inline-block;width:9px;height:9px;border-radius:50%;background:{'#3ddc97' if not rec['dtc'] else '#ff6b6b'};box-shadow:0 0 10px {'#3ddc97' if not rec['dtc'] else '#ff6b6b'};margin-right:8px}}
.gs{{display:flex;flex-wrap:wrap;gap:8px;justify-content:space-around;margin:10px 0 6px}}
.g{{width:150px}} .trk{{fill:none;stroke:#16324d;stroke-width:11;stroke-linecap:round}} .val{{fill:none;stroke-width:11;stroke-linecap:round}}
.big{{fill:#e8f4ff;font-size:20px;text-anchor:middle;font-weight:700}} .sub{{fill:#6b8aa8;font-size:10px;text-anchor:middle;letter-spacing:.1em}}
table{{width:100%;border-collapse:collapse;margin-top:16px}} td,th{{padding:6px 8px;border-bottom:1px solid #12283f;text-align:left;font-size:12.5px}}
th{{color:#6b8aa8;font-weight:400;letter-spacing:.08em}} tr.ok td:first-child{{color:#3ddc97}} tr.bad td{{color:#ff9b9b}}
.dtc{{margin-top:16px;padding:12px 14px;border-radius:10px;background:#0a1a2b;border:1px solid #1d3a57}} .dtc ul{{margin:6px 0 0;padding-left:18px}}
.none{{color:#3ddc97;list-style:none;margin-left:-18px}} .sp{{width:260px;height:64px}} .sp polyline{{fill:none;stroke:#7cc4ff;stroke-width:2}}
.sub2{{color:#6b8aa8;font-size:11px}} .row{{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;flex-wrap:wrap}}
</style></head><body><div class="wrap">
<div class="dev"><div class="row"><div><h1><span class="led"></span>OCEAN PROBE</h1>
<div class="meta">Ocean Code v{html.escape(rec['version'])} · {'road test, real brain' if rec['mode'] == 'live' else 'sim drive, scripted drivers, $0'} · {when} · {rec['secs']}s</div></div><div>{spark}</div></div>
<div class="gs">{''.join(g)}</div>
<div class="dtc"><b>TROUBLE CODES</b><ul>{dtc}</ul></div>
<table><tr><th></th><th>CODE</th><th>MISSION</th><th>SYSTEM</th><th>STEPS</th><th>TIME</th><th>BRAIN p50</th><th>TOOLS</th><th>DTC</th></tr>{trs}</table>
</div></div></body></html>"""


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ocean_code as _oc
    r = run(_oc, _oc.load_cfg(), "live" if "live" in sys.argv[1:] else "sim", open_html="--open" in sys.argv)
    sys.exit(0 if not r["dtc"] else 1)
