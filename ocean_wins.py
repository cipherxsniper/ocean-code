"""Proof-of-Edge (coding): a signed, append-only ledger of VERIFIED coding wins, and a scoreboard that proves the loop.

A "verified win" is one finished task where Ocean Code edited code AND a command (a test / a run) then passed. Every such
win is signed into ~/.ocean/wins/ledger.jsonl with the AgentProof local signer (Ed25519, SHA-256 hash chain) — the SAME
signer as the proof log. Only HASHES are stored (goal, answer, trace, test result), never your code or its text, so the
ledger is safe to show anyone. It proves which key signed how many real, passing wins, in which order, and that the record
was not changed afterwards. Anyone can re-check it offline:  python agentproof_local.py verify ~/.ocean/wins/ledger.jsonl

This is the thing no hosted coding CLI can do: because Ocean owns the model (Ocean Blue), every verified win here is also
training data for the free brain (the existing lesson path), so the tool provably compounds — and the number going up is
signed, not a vibe. Capture is local by default; nothing about your code leaves this machine from here.

Off: "wins": false in ~/.ocean/config.json. Any error here is swallowed — it never stops or slows the actual work."""
import os
import json
import time
import hashlib
import importlib.util

HOME = os.environ.get("OCEAN_HOME") or os.path.expanduser("~/.ocean")
WINS_DIR = os.path.join(HOME, "wins")
LEDGER = os.path.join(WINS_DIR, "ledger.jsonl")
CARD = os.path.join(WINS_DIR, "scoreboard.html")

_AP = None  # cached agentproof_local module (or False once we know it is missing)


def _sha(x):
    if isinstance(x, str):
        x = x.encode("utf-8", "replace")
    return hashlib.sha256(x or b"").hexdigest()


def _ap():
    """Load agentproof_local.py from next to this file (or ~/.ocean). Returns the module or False."""
    global _AP
    if _AP is None:
        _AP = False
        for d in (os.path.dirname(os.path.abspath(__file__)), HOME):
            p = os.path.join(d, "agentproof_local.py")
            if os.path.isfile(p):
                try:
                    spec = importlib.util.spec_from_file_location("agentproof_local", p)
                    m = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(m)
                    _AP = m
                except Exception:  # noqa: BLE001
                    _AP = False
                break
    return _AP


def _oc_version():
    try:
        import ocean_code
        return getattr(ocean_code, "VERSION", "?")
    except Exception:  # noqa: BLE001
        return "?"


def enabled(cfg):
    return bool((cfg or {}).get("wins", True)) and os.environ.get("OCEAN_NO_WINS") != "1"


# ---------------------------------------------------------------- capture
def capture(session, trace, verified=False, check_ok=False):
    """Sign one verified coding win into the ledger. Called at the end of a task that edited code and then passed a run.
    Stores only hashes + metadata. Returns the new entry hash, or None if nothing was recorded."""
    try:
        cfg = getattr(session, "cfg", {}) or {}
        if not (verified and enabled(cfg)):
            return None
        ap = _ap()
        if not ap:
            return None
        goal = next((m.get("content", "") for m in trace if m.get("role") == "user"), "")
        answer = next((m.get("content", "") for m in reversed(trace) if m.get("role") == "assistant"), "")
        if not answer:
            return None
        root = os.path.realpath(getattr(session, "root", os.getcwd()))
        last = getattr(getattr(session, "brains", None), "last", {}) or {}
        brain = str(last.get("brain") or last.get("label") or "")
        data = {
            "goal_sha256": _sha(goal),
            "answer_sha256": _sha(answer),
            "trace_sha256": _sha(json.dumps(trace, ensure_ascii=False, sort_keys=True)),
            "goal_len": len(goal),
            "repo": os.path.basename(root) or "~",
            "repo_sha256": _sha(root)[:16],
            "brain": brain[:80],
            "steps": int(getattr(session, "_last_steps", 0) or (getattr(session, "last_turn", {}) or {}).get("steps", 0) or 0),
            "check_passed": bool(check_ok),
            "oc_version": _oc_version(),
            "ts": round(time.time()),
        }
        os.makedirs(WINS_DIR, exist_ok=True)
        e = ap.sign_event("ocean_code.proof_of_edge", data, log=LEDGER)
        return e.get("entry_hash")
    except BaseException as ex:  # noqa: BLE001
        if isinstance(ex, KeyboardInterrupt):
            raise
        return None


# ---------------------------------------------------------------- read / stats
def _entries():
    out = []
    if not os.path.isfile(LEDGER):
        return out
    try:
        for ln in open(LEDGER, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def _chain_ok():
    """(ok, n, pubkey) from the AgentProof verifier over the ledger — proves the record is intact and who signed it."""
    ap = _ap()
    if not ap or not os.path.isfile(LEDGER):
        return (None, 0, "")
    try:
        import base64
        pub = ap.pub_b64()
        with open(LEDGER, encoding="utf-8") as f:
            ok, _msg, n = ap.verify_lines(f.read().splitlines(), base64.b64decode(pub))
        return (bool(ok), n, pub)
    except Exception:  # noqa: BLE001
        return (False, 0, "")


def _ts(e):
    """Epoch seconds for an entry: prefer the numeric ts in the payload, else parse the ISO signed_at."""
    d = e.get("data") or e
    if d.get("ts"):
        return float(d["ts"])
    sa = e.get("signed_at") or ""
    if sa:
        try:
            import datetime
            return datetime.datetime.fromisoformat(sa.replace("Z", "+00:00")).timestamp()
        except Exception:  # noqa: BLE001
            pass
    return 0.0


def stats():
    es = _entries()

    def _d(e):
        return (e.get("data") or e)  # entries wrap payload under "data"; be tolerant

    wins = [_d(e) for e in es]
    now = time.time()
    week = sum(1 for e in es if _ts(e) >= now - 7 * 86400)
    ts_list = sorted(_ts(e) for e in es)
    by_brain, by_repo = {}, {}
    for w in wins:
        by_brain[w.get("brain") or "?"] = by_brain.get(w.get("brain") or "?", 0) + 1
        by_repo[w.get("repo") or "?"] = by_repo.get(w.get("repo") or "?", 0) + 1
    # day streak: consecutive UTC days ending today/yesterday that each have >= 1 win
    days = sorted({int((t) // 86400) for t in ts_list if t})
    streak = 0
    if days:
        today = int(now // 86400)
        d = today if today in days else (today - 1 if (today - 1) in days else None)
        while d is not None and d in days:
            streak += 1
            d -= 1
    ok, n, pub = _chain_ok()
    return {
        "total": len(es),
        "week": week,
        "streak_days": streak,
        "by_brain": dict(sorted(by_brain.items(), key=lambda kv: -kv[1])),
        "by_repo": dict(sorted(by_repo.items(), key=lambda kv: -kv[1])),
        "first_ts": ts_list[0] if ts_list else 0,
        "last_ts": ts_list[-1] if ts_list else 0,
        "chain_ok": ok,
        "chain_n": n,
        "pubkey": pub,
        "oc_version": _oc_version(),
    }


# ---------------------------------------------------------------- scoreboard (terminal + HTML)
def scoreboard(session=None, write_html=True):
    st = stats()
    lines = []
    if st["total"] == 0:
        lines.append("  No verified coding wins yet. Finish a task where Ocean Code edits code and a test/run then passes —")
        lines.append("  it signs the win here automatically, and it becomes training data for the free brain.")
        lines.append("  (turn it off with \"wins\": false in ~/.ocean/config.json)")
        return "\n".join(lines), st
    import datetime
    def _dt(t):
        return datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d") if t else "—"
    chain = ("chain verified \u2713" if st["chain_ok"] else ("chain CHANGED \u2717" if st["chain_ok"] is False else "unsigned"))
    lines.append("  \u2248 Proof-of-Edge \u00b7 verified coding wins, signed")
    lines.append("")
    lines.append(f"    total wins   {st['total']}            this week  {st['week']}            day streak  {st['streak_days']}")
    lines.append(f"    span         {_dt(st['first_ts'])} \u2192 {_dt(st['last_ts'])}")
    if st["by_brain"]:
        top = "  ".join(f"{k}:{v}" for k, v in list(st["by_brain"].items())[:4])
        lines.append(f"    by brain     {top}")
    if st["by_repo"]:
        top = "  ".join(f"{k}:{v}" for k, v in list(st["by_repo"].items())[:4])
        lines.append(f"    by repo      {top}")
    pk = (st["pubkey"][:24] + "\u2026") if st["pubkey"] else "(no key)"
    lines.append(f"    proof        {chain}  \u00b7  {st['chain_n']} signed  \u00b7  key {pk}")
    lines.append(f"    re-verify    python agentproof_local.py verify {LEDGER}")
    if write_html:
        try:
            html_card(st)
            lines.append(f"    card         {CARD}")
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(lines), st


def html_card(st=None):
    st = st or stats()
    import html as _h
    import datetime
    def _dt(t):
        return datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d") if t else "\u2014"
    chain = ("chain verified \u2713" if st["chain_ok"] else ("chain CHANGED \u2717" if st["chain_ok"] is False else "unsigned"))
    chain_cls = "ok" if st["chain_ok"] else ("bad" if st["chain_ok"] is False else "dim")
    brains = "".join(f"<span class=chip>{_h.escape(str(k))} <b>{v}</b></span>" for k, v in list(st["by_brain"].items())[:8])
    repos = "".join(f"<span class=chip>{_h.escape(str(k))} <b>{v}</b></span>" for k, v in list(st["by_repo"].items())[:8])
    doc = """<!doctype html><html><head><meta charset=utf-8><title>Ocean Code \u2014 Proof-of-Edge</title>
<meta name=viewport content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:dark}
body{margin:0;background:#05080c;color:#cfe8f2;font:15px/1.5 ui-monospace,Menlo,Consolas,monospace;padding:32px}
.wrap{max-width:720px;margin:0 auto}
h1{font-size:20px;color:#7fe3ff;font-weight:600;margin:0 0 4px}
.sub{color:#5f7a86;margin:0 0 24px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:0 0 22px}
.tile{background:#0b141c;border:1px solid #16343f;border-radius:12px;padding:16px}
.tile .n{font-size:30px;color:#eafcff;font-weight:700}
.tile .l{color:#5f7a86;font-size:12px;text-transform:uppercase;letter-spacing:.08em}
.row{margin:6px 0;color:#9fc3d0}
.chip{display:inline-block;background:#0b141c;border:1px solid #16343f;border-radius:999px;padding:3px 10px;margin:3px 4px 3px 0;font-size:13px}
.chip b{color:#7fe3ff}
.ok{color:#58e08a}.bad{color:#ff6b6b}.dim{color:#5f7a86}
code{background:#0b141c;border:1px solid #16343f;border-radius:6px;padding:2px 6px;color:#9fe0ff;word-break:break-all}
.foot{margin-top:24px;color:#5f7a86;font-size:13px}
</style></head><body><div class=wrap>
<h1>\u2248 Proof-of-Edge</h1>
<p class=sub>Verified coding wins, signed \u2014 Ocean Code v%(ver)s</p>
<div class=grid>
<div class=tile><div class=n>%(total)d</div><div class=l>verified wins</div></div>
<div class=tile><div class=n>%(week)d</div><div class=l>this week</div></div>
<div class=tile><div class=n>%(streak)d</div><div class=l>day streak</div></div>
</div>
<div class=row>span &nbsp; %(first)s &rarr; %(last)s</div>
<div class=row>by brain &nbsp; %(brains)s</div>
<div class=row>by repo &nbsp; %(repos)s</div>
<div class=row>proof &nbsp; <span class=%(chain_cls)s>%(chain)s</span> &nbsp;\u00b7&nbsp; %(n)d signed &nbsp;\u00b7&nbsp; key <code>%(pk)s</code></div>
<p class=foot>A win is one task where Ocean Code edited code and a test/run then passed. Only hashes are stored, never your code.
Re-verify this record offline, independently:<br><code>python agentproof_local.py verify ledger.jsonl</code></p>
</div></body></html>""" % {
        "ver": _h.escape(str(st["oc_version"])),
        "total": st["total"], "week": st["week"], "streak": st["streak_days"],
        "first": _dt(st["first_ts"]), "last": _dt(st["last_ts"]),
        "brains": brains or "<span class=dim>\u2014</span>", "repos": repos or "<span class=dim>\u2014</span>",
        "chain": chain, "chain_cls": chain_cls, "n": st["chain_n"],
        "pk": _h.escape((st["pubkey"][:44] + "\u2026") if st["pubkey"] else "(no key)"),
    }
    os.makedirs(WINS_DIR, exist_ok=True)
    with open(CARD, "w", encoding="utf-8") as f:
        f.write(doc)
    return CARD


if __name__ == "__main__":
    print(scoreboard()[0])
