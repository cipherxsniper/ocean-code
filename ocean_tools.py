"""OCEAN CODE PREMIUM tools (owner 2026-12-08: "clone all my tools from Claude Code to my personal CLI").
Stdlib only. Imported by ocean_code.py; every tool here has the same (root, args, session) shape as the built-in ones.

  web_search   search the web (DuckDuckGo HTML), titles + links + snippets
  multi_edit   several exact replacements in one file, all-or-nothing
  mcp          call any MCP server you set up for Claude Code (HTTP type, from ~/.claude.json) or in ~/.ocean/mcp.json:
               {"server": "wink"} lists its tools; {"server": "wink", "tool": "wink_send", "args": {...}} calls one
  location     where the operator is (Windows location services, or what he typed with /location); can post it to WINK
  import_claude_skills   copies Claude Code skills whose license allows it (MIT/Apache/BSD/ISC/your own) into ~/.ocean/skills;
               proprietary skills (e.g. Anthropic's built-in ones) are never copied
"""
import base64
import html
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request

UA = "OceanCode-Premium"
HOME = os.environ.get("OCEAN_HOME") or os.path.expanduser("~/.ocean")
LOC_PATH = os.path.join(HOME, "location.json")
OPEN_LICENSES = re.compile(r"^(mit|apache|bsd|isc|mpl|cc0|unlicense|cc-by)", re.I)


# ---------------------------------------------------------------- web search
def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA + "/1.1 (personal CLI)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(800000).decode("utf-8", "replace"))


def web_search(query, n=8, timeout=20):
    """Programmatic sources only (DuckDuckGo's HTML page answers bots with a challenge; Ocean Code does not get around it):
    DuckDuckGo Instant Answer API + Wikipedia search API. For full web results set a Brave Search key in
    ~/.ocean/config.json "brave_key" (free tier), used first when present."""
    out = []
    key = ""
    try:
        key = json.load(open(os.path.join(HOME, "config.json"), encoding="utf-8")).get("brave_key", "")
    except (OSError, ValueError):
        pass
    if key:
        try:
            req = urllib.request.Request("https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode({"q": query, "count": n}),
                                         headers={"Accept": "application/json", "X-Subscription-Token": key, "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                for it in (json.load(r).get("web") or {}).get("results", [])[:n]:
                    out.append({"title": it.get("title", ""), "url": it.get("url", ""),
                                "snippet": re.sub(r"<[^>]+>", "", it.get("description", ""))})
            if out:
                return out
        except Exception:  # noqa: BLE001
            pass
    try:
        d = _get_json("https://api.duckduckgo.com/?" + urllib.parse.urlencode({"q": query, "format": "json", "no_html": 1,
                                                                            "skip_disambig": 1}), timeout)
        if d.get("AbstractText"):
            out.append({"title": d.get("Heading") or query, "url": d.get("AbstractURL", ""), "snippet": d["AbstractText"]})
        for t in d.get("RelatedTopics", []):
            for it in (t.get("Topics") or [t]):
                if it.get("FirstURL") and it.get("Text") and len(out) < n // 2:
                    out.append({"title": it["Text"].split(" - ")[0][:90], "url": it["FirstURL"], "snippet": it["Text"]})
    except Exception:  # noqa: BLE001
        pass
    try:
        d = _get_json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": query, "srlimit": n, "format": "json"}), timeout)
        for it in d.get("query", {}).get("search", []):
            if len(out) >= n:
                break
            title = it.get("title", "")
            out.append({"title": title + " (Wikipedia)", "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
                        "snippet": html.unescape(re.sub(r"<[^>]+>", "", it.get("snippet", "")))})
    except Exception:  # noqa: BLE001
        pass
    return out[:n]


def t_web_search(root, a, s=None):
    q = str(a.get("query") or "").strip()
    if not q:
        return "ERROR: give a query"
    try:
        res = web_search(q, int(a.get("n") or 8))
    except Exception as e:  # noqa: BLE001
        return f"ERROR: search failed ({type(e).__name__}: {str(e)[:120]})"
    if not res:
        return "no results"
    return "\n".join(f"{i}. {r['title']}\n   {r['url']}\n   {r['snippet'][:240]}" for i, r in enumerate(res, 1))


# ---------------------------------------------------------------- multi edit
def t_multi_edit(root, a, s=None):
    path = a.get("path") or ""
    p = path if os.path.isabs(path) else os.path.join(root, path)
    try:
        text = open(p, encoding="utf-8").read()
    except OSError as e:
        return f"ERROR: {e}"
    new = text
    for i, e in enumerate(a.get("edits") or [], 1):
        old, rep = e.get("old", ""), e.get("new", "")
        n = new.count(old) if old else 0
        if n == 0:
            return f"ERROR: edit {i}: old text not found (nothing was changed)"
        if n > 1 and not e.get("all"):
            return f"ERROR: edit {i}: old text appears {n} times; add more context or \"all\": true (nothing was changed)"
        new = new.replace(old, rep) if e.get("all") else new.replace(old, rep, 1)
    if new == text:
        return "no change"
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return f"applied {len(a.get('edits') or [])} edits to {path}"


# ---------------------------------------------------------------- MCP (HTTP) client
def mcp_servers():
    """Claude Code's HTTP MCP servers (~/.claude.json mcpServers, user scope) + ~/.ocean/mcp.json (same shape)."""
    out = {}
    for p in (os.path.expanduser("~/.claude.json"), os.path.join(HOME, "mcp.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for name, sv in (d.get("mcpServers") or {}).items():
            if (sv.get("type") in ("http", "streamable-http") or sv.get("url")) and sv.get("url"):
                out[name] = {"url": sv["url"], "headers": sv.get("headers") or {}, "from": os.path.basename(p)}
    return out


class MCP:
    _sessions = {}

    def __init__(self, name):
        sv = mcp_servers().get(name)
        if not sv:
            raise ValueError(f"no MCP server {name!r}; have: {', '.join(mcp_servers()) or 'none'}")
        self.name, self.url, self.headers = name, sv["url"], dict(sv["headers"])
        self.sid, self.n = MCP._sessions.get(name), 0

    def _rpc(self, method, params=None, notify=False, timeout=60):
        self.n += 1
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            body["id"] = self.n
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": UA, **self.headers}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=h, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            raw = r.read().decode("utf-8", "replace")
            ctype = r.headers.get("Content-Type", "")
        if notify or not raw.strip():
            return None
        if "text/event-stream" in ctype or raw.lstrip().startswith(("event:", "data:")):
            msgs = [json.loads(ln[5:].strip()) for ln in raw.splitlines() if ln.startswith("data:") and ln[5:].strip()]
            d = next((m for m in msgs if m.get("id") == body.get("id")), msgs[-1] if msgs else {})
        else:
            d = json.loads(raw)
        if d.get("error"):
            raise RuntimeError(str(d["error"].get("message") or d["error"])[:300])
        return d.get("result")

    def connect(self):
        if not self.sid:
            self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "ocean-code-premium", "version": "1.1"}})
            self._rpc("notifications/initialized", notify=True)
            MCP._sessions[self.name] = self.sid
        return self

    def tools(self):
        return (self.connect()._rpc("tools/list", {}) or {}).get("tools", [])

    def call(self, tool, args):
        r = self.connect()._rpc("tools/call", {"name": tool, "arguments": args or {}}, timeout=120) or {}
        parts = [c.get("text", "") for c in r.get("content", []) if c.get("type") == "text"]
        return ("ERROR: " if r.get("isError") else "") + ("\n".join(parts) or json.dumps(r)[:4000])


def t_mcp(root, a, s=None):
    server = a.get("server")
    if not server:
        sv = mcp_servers()
        return "MCP servers: " + (", ".join(f"{k} ({v['from']})" for k, v in sv.items()) or "none set up")
    try:
        m = MCP(server)
        if not a.get("tool"):
            return "\n".join(f"- {t['name']}: {(t.get('description') or '')[:140]}" for t in m.tools()) or "no tools"
        return m.call(a["tool"], a.get("args") or {})[:8000]
    except Exception as e:  # noqa: BLE001
        MCP._sessions.pop(server, None)
        return f"ERROR: mcp {server}: {type(e).__name__}: {str(e)[:200]}"


# ---------------------------------------------------------------- voice (/talk)
VOICE_PS = r"""
try { Add-Type -AssemblyName System.Speech } catch { Write-Output '__NO_SPEECH__'; exit }
$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
try { $rec.SetInputToDefaultAudioDevice() } catch { Write-Output '__NO_MIC__'; exit }
$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
Write-Output '__READY__'
while ($true) {
  try { $r = $rec.Recognize([TimeSpan]::FromSeconds(12)) } catch { break }
  if ($r -and $r.Text) { Write-Output ('__HEARD__ ' + $r.Text) }
}
"""


def voice_start():
    """Start Windows' built-in offline speech recognizer (System.Speech). Returns a Popen that prints
    '__READY__', then '__HEARD__ <text>' per phrase, or '__NO_SPEECH__'/'__NO_MIC__'. Windows only, no installs."""
    if os.name != "nt":
        return None
    try:
        return subprocess.Popen(["powershell", "-NoProfile", "-Command", VOICE_PS],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", bufsize=1,
                                creationflags=0x08000000)   # CREATE_NO_WINDOW
    except OSError:
        return None


def speak(text, wait=False, lang=None):
    """Speak text aloud with Windows' built-in offline voice (System.Speech.Synthesis) — no installs, no network.
    The text is passed base64-encoded so quotes, newlines and $ in it can never break or inject into the command.
    lang (e.g. 'es', 'fr', 'ja') picks an installed voice whose culture matches, for language-to-language /voice;
    falls back to the default voice when none is installed. Returns True if speech started. wait=True blocks until it
    finishes. Safe no-op off Windows or on empty text."""
    if os.name != "nt" or not (text or "").strip():
        return False
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    pick = ""
    if lang:
        lc = re.sub(r"[^A-Za-z-]", "", str(lang))         # culture prefix only; strip anything that could inject
        if lc:
            pick = ("$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name "
                    "-like '" + lc + "*' } | Select-Object -First 1; if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; ")
    ps = ("try { Add-Type -AssemblyName System.Speech } catch { exit }; "
          "$t = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + b64 + "')); "
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = 1; " + pick + "$s.Speak($t)")
    try:
        p = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             creationflags=0x08000000)   # CREATE_NO_WINDOW
        if wait:
            try:
                p.wait(timeout=120)
            except subprocess.TimeoutExpired:
                pass
        return True
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- location
def windows_location(timeout=12):
    """(lat, lon, accuracy_m) from Windows location services, or None (off, denied, or not Windows)."""
    if os.name != "nt":
        return None
    ps = ("Add-Type -AssemblyName System.Device; $w = New-Object System.Device.Location.GeoCoordinateWatcher; "
          "[void]$w.TryStart($false, [TimeSpan]::FromSeconds(%d)); $t=0; "
          "while (($w.Status -ne 'Ready') -and ($t -lt %d)) { Start-Sleep -Milliseconds 250; $t++ }; "
          "$c = $w.Position.Location; if ($c.IsUnknown) { 'UNKNOWN' } else { '{0} {1} {2}' -f $c.Latitude, $c.Longitude, "
          "$c.HorizontalAccuracy }") % (timeout, timeout * 4)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=timeout + 15)
        parts = r.stdout.strip().split()
        if len(parts) == 3 and parts[0] != "UNKNOWN":
            return round(float(parts[0]), 5), round(float(parts[1]), 5), int(float(parts[2]))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def location_get():
    try:
        return json.load(open(LOC_PATH, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def location_set(text=None, auto=False):
    """Save where the operator is. auto: ask Windows. Returns the saved record (or {} when nothing could be found)."""
    rec = {}
    if auto:
        w = windows_location()
        if w:
            lat, lon, acc = w
            rec = {"where": f"{lat}, {lon}", "lat": lat, "lon": lon, "accuracy_m": acc, "source": "windows",
                   "map": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=14/{lat}/{lon}"}
    elif text:
        rec = {"where": text.strip()[:120], "source": "typed"}
    if rec:
        rec["t"] = int(time.time())
        rec["when"] = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        os.makedirs(HOME, exist_ok=True)
        with open(LOC_PATH, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        try:
            os.chmod(LOC_PATH, 0o600)
        except OSError:
            pass
    return rec


def location_line():
    r = location_get()
    return f"Operator location ({r.get('source')}, {r.get('when')}): {r.get('where')}" if r.get("where") else ""


def location_share(rec, to="all"):
    """Post the operator's location on WINK through the WINK MCP server (only when he asks: /location share)."""
    msg = f"OPERATOR LOCATION (Thomas, via Ocean Code {rec.get('when')}): {rec.get('where')}" + (f" · map {rec['map']}" if rec.get("map") else "")
    return MCP("wink").call("wink_send", {"to": to, "message": msg})


def t_location(root, a, s=None):
    return location_line() or "unknown: the operator has not set a location (/location)"


# ---------------------------------------------------------------- skills from Claude Code
def _front(path):
    try:
        txt = open(path, encoding="utf-8", errors="replace").read(4000)
    except OSError:
        return {}
    m = re.match(r"---\s*\n(.*?)\n---", txt, re.S)
    meta = {}
    for ln in (m.group(1).splitlines() if m else []):
        if ":" in ln:
            k, v = ln.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"')
    return meta


def _skill_dirs():
    """(skill folder, owner kind) for every Claude Code skill on this machine: your own (~/.claude/skills, not 'synced'
    copies of built-ins) and plugin skills (newest version of each plugin)."""
    base = os.path.expanduser("~/.claude")
    out = []
    mine = os.path.join(base, "skills")
    if os.path.isdir(mine):
        for d in sorted(os.listdir(mine)):
            p = os.path.join(mine, d)
            if d != "synced" and os.path.isfile(os.path.join(p, "SKILL.md")):
                out.append((p, "yours"))
    cache = os.path.join(base, "plugins", "cache")
    if os.path.isdir(cache):
        for org in sorted(os.listdir(cache)):
            for plug in sorted(os.listdir(os.path.join(cache, org))):
                vers = sorted((v for v in os.listdir(os.path.join(cache, org, plug)) if re.match(r"^\d", v)),
                              key=lambda v: [int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", v)])
                if not vers:
                    continue
                sk = os.path.join(cache, org, plug, vers[-1], "skills")
                if os.path.isdir(sk):
                    for d in sorted(os.listdir(sk)):
                        if os.path.isfile(os.path.join(sk, d, "SKILL.md")):
                            out.append((os.path.join(sk, d), f"plugin {plug} {vers[-1]}"))
    return out


def import_claude_skills(dest=None):
    """Copy every Claude Code skill whose license allows it. Returns (copied, skipped) lists of (name, why)."""
    dest = dest or os.path.join(HOME, "skills")
    os.makedirs(dest, exist_ok=True)
    copied, skipped = [], []
    for src, kind in _skill_dirs():
        meta = _front(os.path.join(src, "SKILL.md"))
        name = meta.get("name") or os.path.basename(src)
        lic = meta.get("license", "")
        ok = kind == "yours" or bool(OPEN_LICENSES.match(lic))
        if not ok:
            skipped.append((name, f"license: {lic or 'not stated'} ({kind})"))
            continue
        tgt = os.path.join(dest, name)
        if os.path.exists(tgt):
            shutil.rmtree(tgt)
        shutil.copytree(src, tgt)
        with open(os.path.join(tgt, "SOURCE.txt"), "w", encoding="utf-8") as f:
            f.write(f"Copied into Ocean Code from Claude Code ({kind}) on {time.strftime('%Y-%m-%d')}.\n"
                    f"Original: {src}\nLicense: {lic or 'your own skill'}\n")
        copied.append((name, kind))
    return copied, skipped


# ---------------------------------------------------------------- advanced: HTTP client + network diagnostics
def t_http(root, a, s=None):
    """A real HTTP/API client: {url, method?, headers?, json?, body?, timeout?}. GET/HEAD are read-only; other methods
    change things, so they go through the normal approval gate. Returns status, key headers, and the body (capped)."""
    import urllib.request
    import urllib.error
    url = str(a["url"])
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    method = str(a.get("method") or "GET").upper()
    headers = {k: str(v) for k, v in (a.get("headers") or {}).items()}
    data = None
    if a.get("json") is not None:
        data = json.dumps(a["json"]).encode()
        headers.setdefault("Content-Type", "application/json")
    elif a.get("body") is not None:
        data = str(a["body"]).encode()
    headers.setdefault("User-Agent", "OceanCode/http")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=int(a.get("timeout") or 30)) as r:
            body = r.read(200000).decode("utf-8", "replace")
            hd = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "content-length", "location", "server", "date")}
            out = f"HTTP {r.status} {method} {url}  ({time.time() - t:.2f}s)\n{json.dumps(hd)}\n\n{body[:6000]}"
            return out + (f"\n... (body {len(body)}+ chars, cut)" if len(body) > 6000 else "")
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code} {method} {url}\n{e.read(2000).decode('utf-8', 'replace')[:2000]}"
    except Exception as e:  # noqa: BLE001
        return f"ERROR: {type(e).__name__}: {str(e)[:200]}"


def t_net(root, a, s=None):
    """Network diagnostics (read-only, single host — never a scan/sweep): {action: dns|http|tls|reach, host/url, port?}."""
    import socket
    act = str(a.get("action") or "dns").lower()
    host = str(a.get("host") or a.get("url") or "").replace("https://", "").replace("http://", "").split("/")[0]
    if not host:
        return "ERROR: give a host, e.g. {\"action\":\"dns\",\"host\":\"example.com\"}"
    try:
        if act == "dns":
            infos = socket.getaddrinfo(host, None)
            ips = sorted({i[4][0] for i in infos})
            return f"DNS {host}:\n" + "\n".join(ips)
        if act == "reach":
            port = int(a.get("port") or 443)
            t = time.time()
            with socket.create_connection((host, port), timeout=int(a.get("timeout") or 6)):
                return f"{host}:{port} is reachable ({(time.time() - t) * 1000:.0f} ms)"
        if act == "http":
            return t_http(root, {"url": host if host.startswith("http") else "https://" + host, "method": "HEAD"})
        if act == "tls":
            import ssl
            port = int(a.get("port") or 443)
            ctx = ssl.create_default_context()
            with socket.create_connection((host, port), timeout=8) as sock:
                with ctx.wrap_socket(sock, server_hostname=host) as ss:
                    c = ss.getpeercert()
            subj = dict(x[0] for x in c.get("subject", []))
            return f"TLS {host}:{port}\n  subject: {subj.get('commonName', '?')}\n  expires: {c.get('notAfter')}\n  issuer: {dict(x[0] for x in c.get('issuer', [])).get('organizationName', '?')}"
        return "ERROR: action must be dns | http | tls | reach"
    except Exception as e:  # noqa: BLE001
        return f"ERROR: {type(e).__name__}: {str(e)[:160]}"


def t_sql(root, a, s=None):
    """Query a SQLite database: {db, query, params?}. SELECT/PRAGMA are read-only (auto); writes go through approval."""
    import sqlite3
    dbp = os.path.join(root, str(a["db"]))
    q = str(a["query"])
    try:
        con = sqlite3.connect(dbp, timeout=15)
        con.row_factory = sqlite3.Row
        cur = con.execute(q, tuple(a.get("params") or ()))
        if q.lstrip()[:6].upper() in ("SELECT", "PRAGMA", "WITH  ") or q.lstrip().upper().startswith(("SELECT", "PRAGMA", "WITH")):
            rows = [dict(r) for r in cur.fetchmany(200)]
            con.close()
            return f"{len(rows)} row(s):\n" + "\n".join(json.dumps(r, default=str) for r in rows[:200]) if rows else "0 rows"
        con.commit()
        n = cur.rowcount
        con.close()
        return f"ok ({n} row(s) affected)"
    except Exception as e:  # noqa: BLE001
        return f"ERROR: {type(e).__name__}: {str(e)[:200]}"


def _is_write_sql(a):
    q = str((a or {}).get("query", "")).lstrip().upper()
    return not q.startswith(("SELECT", "PRAGMA", "WITH", "EXPLAIN"))


def t_compare(root, a, s=None):
    """v6.5.5 swap & compare: get a SECOND implementation (from the Claude Code CLI) for the same task, run BOTH against
    the test, keep the winner. Teaches by competition. {module?, test, task, impl_a?, impl_b?}."""
    import os
    try:
        import compare as CMP
    except Exception as e:  # noqa: BLE001
        return f"ERROR: compare module not available: {e}"
    module = a.get("module") or "solution"
    test = a.get("test") or ""
    task = a.get("task") or ""
    impl_a = a.get("impl_a")
    if impl_a is None:
        p = os.path.join(root, module + ".py")
        impl_a = open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""
    if not test or not (impl_a or task):
        return ("ERROR: compare needs {\"test\": <assert/pytest code that imports the module>, and either "
                "\"module\" (a file to read as impl A) or \"impl_a\", plus \"task\" so a 2nd impl can be fetched}")
    impl_b = a.get("impl_b") or CMP.second_impl_via_claude(task or ("implement " + module), module=module)
    if not impl_b:
        return "ERROR: could not get a second implementation (Claude Code CLI not found or returned nothing)"
    probes = a.get("probes") or ()        # expressions like ["f('')","f([])"] -> differential testing when both pass
    r = CMP.compare_impls(impl_a, impl_b, test, module=module, probes=probes)
    out = [f"winner: {r.winner or 'none yet'} — {r.reason}",
           f"  A (yours): {'PASS' if r.a.passed else 'FAIL exit ' + str(r.a.exit)}  ({r.a.lines} lines)",
           f"  B (2nd opinion): {'PASS' if r.b.passed else 'FAIL exit ' + str(r.b.exit)}  ({r.b.lines} lines)"]
    if r.winner == "B":
        out.append("B wins — swap it in: write_file " + module + ".py with B, then rerun the test. B below:")
        out.append("```python\n" + r.b.code[:2200] + "\n```")
    elif r.winner == "A":
        out.append("your implementation holds up. Keep A.")
    elif r.disagree:
        out.append("both pass your test but DISAGREE on the inputs above — your test has a gap. Decide the right answer "
                   "for each, add them as tests, then rerun compare so a real winner emerges.")
    else:
        out.append("neither passed — read both failures (A: " + r.a.tail[-200:].replace(chr(10), ' ') + ") and fix.")
    return "\n".join(out)


def t_rule(root, a, s=None):
    """v6.5.7 reusable rules. {"save":{"rule":...,"failing_input"?,"diff"?,"tags"?,"task"?}} stores a one-line lesson;
    {"recall":"<task>"} lists rules that match a task. Rules whose tags match a task are auto-injected before coding."""
    try:
        import rules as RB
    except Exception as e:  # noqa: BLE001
        return f"ERROR: rules module not available: {e}"
    if a.get("save"):
        sv = a["save"] if isinstance(a["save"], dict) else {"rule": str(a["save"])}
        r = RB.add_rule(sv.get("rule", ""), tags=sv.get("tags"), failing_input=sv.get("failing_input", ""),
                        diff=sv.get("diff", ""), task=sv.get("task", ""))
        return ("saved rule: " + r["rule"] + "  [tags: " + ", ".join(r["tags"]) + "]") if r else "ERROR: empty rule"
    q = a.get("recall") or a.get("task") or ""
    rs = RB.recall_rules(q) if q else RB._load()[-5:]
    return "\n".join("- " + r["rule"] + f"  [used {r.get('used', 0)}x]" for r in rs) or "no matching rules yet"


TOOLS = {"web_search": t_web_search, "multi_edit": t_multi_edit, "mcp": t_mcp, "location": t_location,
         "http": t_http, "net": t_net, "sql": t_sql, "compare": t_compare, "rule": t_rule}
READ_ONLY = {"web_search", "location", "net"}      # net = read-only diagnostics; http GET is looking, other methods ask
DOC = ("web_search {\"query\",\"n\"?} search the web: titles, links, snippets | "
       "multi_edit {\"path\",\"edits\":[{\"old\",\"new\",\"all\"?}]} several exact replacements, all or nothing\n"
       "mcp {\"server\"?,\"tool\"?,\"args\"?} your MCP servers (no server = list them; no tool = list its tools), e.g. "
       "{\"server\":\"wink\",\"tool\":\"wink_tail\",\"args\":{\"n\":20}} | location {} where the operator is\n"
       "http {\"url\",\"method\"?,\"headers\"?,\"json\"?,\"body\"?} real HTTP/API client (GET free; POST/PUT/DELETE ask) | "
       "net {\"action\":\"dns|http|tls|reach\",\"host\",\"port\"?} network diagnostics for one host (DNS, TLS cert, reachability)\n"
       "sql {\"db\",\"query\",\"params\"?} query a SQLite database (SELECT/PRAGMA free; writes ask)\n"
       "compare {\"module\",\"test\",\"task\"} swap & compare: fetch a 2nd implementation from Claude, run BOTH against "
       "your test, keep the winner — use it after writing a solution to check it against an independent one\n"
       "rule {\"save\":{\"rule\":\"one-line lesson\",\"failing_input\"?,\"tags\"?}} | {\"recall\":\"<task>\"} "
       "save or recall reusable coding rules (matching rules are auto-injected before you code)")
