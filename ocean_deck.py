"""OCEAN DECK: the live screen that pops up next to Ocean Code (owner 2026-12-08).

  LIVE   what Ocean Blue is doing right now: the "-ing" word, seconds, tokens, every tool step
  CODE   the code it is writing, streamed as it is written
  FORKS  forks and Omega agents it launched
  MUSIC  your saved songs and a free 24/7 stream on the YouTube player, with a
         now-playing banner; /music save stars the song in that same library
  TV     Omega TV (aioceanblue.com/tv: GOES-East/West Earth Live, NASA Space Station), NASA EPIC's newest whole-Earth photo,
         17 National Park cameras; flips channels by itself

Served only on 127.0.0.1 with a random token. Stdlib only. Pops up as its own app window (Chrome/Edge --app) so music can
autoplay; falls back to the default browser.
"""
import http.server
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque

UA = "OceanCode-Deck/1.0"
TV_BASE = "https://aioceanblue.com/tv/"
PARKCAMS = "https://playlanturn.com/parkcams/cams.json"


def _home():
    return os.environ.get("OCEAN_HOME") or os.path.join(os.path.expanduser("~"), ".ocean")


def _get_json(url, timeout=12):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout).read())


# ---------------------------------------------------------------- music (customer edition: your own saved songs + a free stream)
DEFAULT_STREAM = {"id": "jfKfPfyJRdk", "title": "lofi hip hop radio - beats to relax/study to", "channel": "Lofi Girl"}


def _saved():
    p = os.path.join(_home(), "music", "saved.jsonl")
    out = []
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return out


def load_music(refresh=False):
    """Your saved songs (/music save), newest first, plus a free 24/7 stream so music always works."""
    stars = list(reversed(_saved()))
    return {"stars": stars + [DEFAULT_STREAM], "playlist": [], "feed": []}


def save_song(song):
    vid = re.sub(r"[^A-Za-z0-9_-]", "", str(song.get("id", "")))[:20]
    if not vid:
        return False, "nothing is playing"
    os.makedirs(os.path.join(_home(), "music"), exist_ok=True)
    with open(os.path.join(_home(), "music", "saved.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": vid, "title": str(song.get("title", ""))[:200], "channel": str(song.get("channel", ""))[:120],
                            "saved_at": int(time.time())}) + "\n")
    return True, "saved to your Ocean Code music"


# ---------------------------------------------------------------- TV channels
def tv_channels():
    # Real public live-TV streams, verified reachable 2026-12-09, independent of the Omega server — these play FIRST so
    # "turn on the TV" shows actual live television even when aioceanblue.com is down.
    ch = [{"name": "NASA TV (live)", "kind": "hls",
           "src": "https://ntv1.akamaized.net/hls/live/2014075/NASA-NTV1-HLS/master.m3u8",
           "about": "NASA's public channel — live mission coverage, launches and briefings"},
          {"name": "France 24 English (live news)", "kind": "hls",
           "src": "https://static.france24.com/live/F24_EN_LO_HLS/live_web.m3u8",
           "about": "France 24 English — 24-hour international news"},
          {"name": "DW English (live news)", "kind": "hls",
           "src": "https://dwamdstream102.akamaized.net/hls/live/2015525/dwstream102/index.m3u8",
           "about": "Deutsche Welle English — world news and documentaries"},
          {"name": "Red Bull TV (live)", "kind": "hls",
           "src": "https://rbmn-live.akamaized.net/hls/live/590964/BoRB-AT/master.m3u8",
           "about": "Red Bull TV — live sports, music and adventure"},
          # v6.4: more public free-to-air live streams, each verified reachable 2026-12-14.
          {"name": "France 24 French (live news)", "kind": "hls",
           "src": "https://static.france24.com/live/F24_FR_LO_HLS/live_web.m3u8",
           "about": "France 24 en français — 24-hour international news"},
          {"name": "France 24 Spanish (live news)", "kind": "hls",
           "src": "https://static.france24.com/live/F24_ES_LO_HLS/live_web.m3u8",
           "about": "France 24 en español — noticias internacionales 24h"},
          {"name": "France 24 Arabic (live news)", "kind": "hls",
           "src": "https://static.france24.com/live/F24_AR_LO_HLS/live_web.m3u8",
           "about": "France 24 Arabic — 24-hour international news"},
          {"name": "DW German (live news)", "kind": "hls",
           "src": "https://dwamdstream101.akamaized.net/hls/live/2015524/dwstream101/index.m3u8",
           "about": "Deutsche Welle Deutsch — world news and documentaries"},
          {"name": "DW Spanish (live news)", "kind": "hls",
           "src": "https://dwamdstream104.akamaized.net/hls/live/2015530/dwstream104/index.m3u8",
           "about": "Deutsche Welle en español — noticias y documentales"},
          {"name": "DW Arabic (live news)", "kind": "hls",
           "src": "https://dwamdstream103.akamaized.net/hls/live/2015526/dwstream103/index.m3u8",
           "about": "Deutsche Welle Arabic — world news and documentaries"},
          {"name": "CGTN English (live news)", "kind": "hls",
           "src": "https://news.cgtn.com/resource/live/english/cgtn-news.m3u8",
           "about": "CGTN — 24-hour English-language world news"},
          {"name": "CNA Channel NewsAsia (live)", "kind": "hls",
           "src": "https://d2e1asnsl7br7b.cloudfront.net/7782e205e72f43aeb4a48ec97f66ebbe/index.m3u8",
           "about": "Channel NewsAsia — Asia-focused 24-hour news"},
          {"name": "Arirang (Korea, live)", "kind": "hls",
           "src": "https://amdlive-ch01-ctnd-com.akamaized.net/arirang_1ch/smil:arirang_1ch.smil/playlist.m3u8",
           "about": "Arirang — Korea's English-language public channel"},
          {"name": "RT News English (live)", "kind": "hls",
           "src": "https://rt-glb.rttv.com/live/rtnews/playlist.m3u8",
           "about": "RT — 24-hour news (state-funded; one perspective among many)"},
          {"name": "NASA TV Media (live)", "kind": "hls",
           "src": "https://ntv2.akamaized.net/hls/live/2013923/NASA-NTV2-HLS/master.m3u8",
           "about": "NASA's media channel — raw mission feeds and press events"},
          {"name": "Earth Live: Americas (GOES-East)", "kind": "hls", "src": TV_BASE + "east/stream.m3u8",
           "about": "a live loop of the whole Earth from the GOES-East weather satellite"},
          {"name": "Earth Live: Pacific (GOES-West)", "kind": "hls", "src": TV_BASE + "west/stream.m3u8",
           "about": "a live loop of the Pacific side of Earth from the GOES-West satellite"}]
    try:
        cat = _get_json(TV_BASE + "catalog.json")
        for c in (cat.get("channels") or cat.get("items") or []):
            if c.get("kind") == "embed" and c.get("src"):
                ch.append({"name": c["name"], "kind": "embed", "src": c["src"], "about": c.get("about") or c["name"]})
    except Exception:  # noqa: BLE001
        pass
    try:
        e = _get_json("https://epic.gsfc.nasa.gov/api/natural")[0]
        d = e["date"][:10].replace("-", "/")
        ch.append({"name": "NASA EPIC: the whole Earth today", "kind": "image",
                   "src": f"https://epic.gsfc.nasa.gov/archive/natural/{d}/jpg/{e['image']}.jpg",
                   "about": f"NASA EPIC photo of the sunlit Earth from 1.5 million km, {e['date']} UTC ({e.get('caption', '')[:80]})"})
    except Exception:  # noqa: BLE001
        pass
    try:
        cams = _get_json(PARKCAMS)
        for c in (cams.get("cams") if isinstance(cams, dict) else cams)[:17]:
            img = c.get("img") or c.get("image") or c.get("url") or c.get("src")
            if img:
                if img.startswith("/"):
                    img = "https://playlanturn.com" + img
                ch.append({"name": "Park cam: " + str(c.get("name") or c.get("park") or c.get("code")), "kind": "image", "src": img,
                           "about": f"National Park Service camera at {c.get('name') or c.get('park')} ({c.get('light') or c.get('label') or 'live still'})"})
    except Exception:  # noqa: BLE001
        pass
    ch.append({"name": "OMEGA TV (full guide)", "kind": "page", "src": TV_BASE, "about": "the full Omega TV channel guide"})
    return ch


TV_WORDS = re.compile(r"(?i)^\s*(please\s+)?(turn|switch|put)\s+(on\s+)?the\s+(tv|television)(?!\s+off)(\s+on)?\b|^\s*(tv|television)\s+on\b")
TV_OFF = re.compile(r"(?i)^\s*(please\s+)?(turn|switch)\s+(off\s+)?the\s+(tv|television)(\s+off)?\b|^\s*(tv|television)\s+off\b")


# ---------------------------------------------------------------- the deck
class Deck:
    def __init__(self):
        self.token = secrets.token_urlsafe(16)
        self.events = deque(maxlen=600)
        self.clients, self.lock = [], threading.Lock()
        self.now_playing, self.on_screen = {}, {}
        self.httpd, self.port = None, 0
        self._music, self._tv = None, None

    # -- events
    def emit(self, kind, **d):
        rec = dict(d, k=kind, t=round(time.time(), 2))
        with self.lock:
            self.events.append(rec)
            for q in list(self.clients):
                try:
                    q.put_nowait(rec)
                except queue.Full:
                    pass

    def cmd(self, name, **d):
        self.emit("cmd", name=name, **d)

    # -- server
    def start(self):
        deck = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _ok(self):
                return ("t=" + deck.token) in self.path

            def _send(self, code, body, ctype="application/json"):
                b = body if isinstance(body, bytes) else body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(b)
                except (ConnectionError, OSError):       # the browser closed the tab/request first: nothing to report
                    pass

            def do_GET(self):
                if not self._ok():
                    return self._send(403, "{}")
                p = self.path.split("?")[0]
                if p == "/":
                    return self._send(200, PAGE.replace("__TOKEN__", deck.token), "text/html; charset=utf-8")
                if p == "/music":
                    if deck._music is None:
                        deck._music = load_music()
                    return self._send(200, json.dumps(deck._music))
                if p == "/tv":
                    if deck._tv is None:
                        deck._tv = tv_channels()
                    return self._send(200, json.dumps(deck._tv))
                if p == "/events":
                    q = queue.Queue(maxsize=2000)
                    with deck.lock:
                        backlog = list(deck.events)[-300:]
                        deck.clients.append(q)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    try:
                        for rec in backlog:
                            self.wfile.write(("data: " + json.dumps(rec) + "\n\n").encode())
                        self.wfile.flush()
                        while True:
                            try:
                                rec = q.get(timeout=15)
                                self.wfile.write(("data: " + json.dumps(rec) + "\n\n").encode())
                            except queue.Empty:
                                self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                    except (OSError, ValueError):
                        pass
                    finally:
                        with deck.lock:
                            if q in deck.clients:
                                deck.clients.remove(q)
                    return
                return self._send(404, "{}")

            def do_POST(self):
                if not self._ok():
                    return self._send(403, "{}")
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    d = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
                except ValueError:
                    d = {}
                p = self.path.split("?")[0]
                if p == "/np":
                    deck.now_playing = {k: str(d.get(k, ""))[:200] for k in ("id", "title", "channel")}
                elif p == "/screen":
                    deck.on_screen = {k: str(d.get(k, ""))[:300] for k in ("name", "about")}
                return self._send(200, "{}")

        class Quiet(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):     # v1.9.1: never dump a traceback over the user's prompt
                pass
        self.httpd = Quiet(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def open(self):
        """Pop the deck up as its own app window (autoplay allowed in that window's own profile)."""
        for exe in browser_candidates():
            if exe and os.path.exists(exe):
                prof = os.path.join(_home(), "deck_profile")
                try:
                    subprocess.Popen([exe, f"--app={self.url}", f"--user-data-dir={prof}", "--no-first-run",
                                      "--autoplay-policy=no-user-gesture-required", "--window-size=1500,920"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    continue
        try:
            import webbrowser
            return webbrowser.open(self.url)
        except Exception:  # noqa: BLE001
            return False


def browser_candidates():
    if os.name == "nt":
        pf, pf86, la = os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("LOCALAPPDATA", "")
        return [os.path.join(b, *p) for b in (pf, pf86, la) for p in (("Google", "Chrome", "Application", "chrome.exe"),
                                                                      ("Microsoft", "Edge", "Application", "msedge.exe"))]
    return [shutil.which(x) or "" for x in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")]


# ---------------------------------------------------------------- live code from a tool call that is still being written
def partial_code(buf):
    """From a streaming tool call, the file path and the code written so far (JSON string escapes decoded as they arrive)."""
    path = re.search(r'"(?:path|file|file_path)"\s*:\s*"([^"]*)"', buf)
    m = re.search(r'"(?:content|new|new_string|code|text)"\s*:\s*"', buf)
    if not m:
        return (path.group(1) if path else ""), None
    out, i, s = [], m.end(), buf
    esc = {"n": "\n", "t": "\t", "r": "", '"': '"', "\\": "\\", "/": "/"}
    while i < len(s):
        c = s[i]
        if c == "\\":
            if i + 1 >= len(s):
                break
            nx = s[i + 1]
            if nx == "u":
                if i + 6 > len(s):
                    break
                try:
                    out.append(chr(int(s[i + 2:i + 6], 16)))
                except ValueError:
                    pass
                i += 6
                continue
            out.append(esc.get(nx, nx))
            i += 2
            continue
        if c == '"':
            break
        out.append(c)
        i += 1
    return (path.group(1) if path else ""), "".join(out)


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>OCEAN DECK // OMEGA SOFTWARE</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<script src="https://cdn.jsdelivr.net/npm/hls.js@1.5.13/dist/hls.min.js"></script>
<style>
:root{--g:#22e05a;--g2:#0f7a30;--dim:#3c6b4a;--bg:#020805;--panel:rgba(4,20,10,.82);--line:#14532d;--amber:#ffb000;--red:#ff3b3b;--cy:#46d8ff}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:#c8ffd8;font:13px/1.4 "Cascadia Mono",Consolas,"DejaVu Sans Mono",monospace;overflow:hidden}
#rain{position:fixed;inset:0;z-index:0;opacity:.35}
#sea{position:fixed;inset:0;z-index:0;opacity:.55;pointer-events:none}
.top{position:relative;z-index:2;display:flex;align-items:center;gap:14px;padding:6px 12px;border-bottom:1px solid var(--line);background:rgba(0,0,0,.7)}
.cls{background:var(--g);color:#000;font-weight:700;padding:1px 8px;letter-spacing:2px}
.ttl{color:var(--g);letter-spacing:3px;font-weight:700}.sub{color:var(--dim)}.sp{flex:1}
#np{color:var(--amber);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:42vw}
.grid{position:relative;z-index:1;display:grid;grid-template-columns:330px 1fr 470px;grid-template-rows:1fr 1fr;gap:8px;padding:8px;height:calc(100% - 38px)}
.p{background:var(--panel);border:1px solid var(--line);display:flex;flex-direction:column;min-height:0}
.p h3{margin:0;padding:4px 8px;font-size:11px;letter-spacing:2px;color:#000;background:var(--g2)}
.p .b{flex:1;overflow:auto;padding:6px 8px;min-height:0}
#live{grid-row:1/3}#code{grid-row:1/3}
#word{font-size:20px;color:var(--g);text-shadow:0 0 8px var(--g)}#meta{color:var(--dim);margin:4px 0 10px}
.ev{border-left:2px solid var(--line);padding:2px 6px;margin:3px 0;white-space:pre-wrap;word-break:break-word}
.ev.tool{border-color:var(--cy)}.ev.err{border-color:var(--red)}.ev.fork{border-color:var(--amber)}
#codepre{margin:0;white-space:pre-wrap;word-break:break-word;color:#d6ffe2}
#codefile{color:var(--amber);padding:0 8px 4px}
.ln{color:var(--dim);user-select:none;display:inline-block;width:3.2em}
#tvbox{position:relative;flex:1;background:#000;min-height:0}#tvbox video,#tvbox img,#tvbox iframe{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;border:0}
#tvname{position:absolute;left:8px;bottom:6px;background:rgba(0,0,0,.7);color:var(--g);padding:2px 6px}
.ctl{display:flex;gap:6px;padding:4px 6px;flex-wrap:wrap}.ctl button{background:#062a14;color:var(--g);border:1px solid var(--line);padding:3px 8px;cursor:pointer;font:inherit}
.ctl button:hover{background:#0b3d1d}#yt{width:100%;height:150px}#musiclist{flex:1;overflow:auto;padding:4px 8px}
.tr{padding:2px 0;cursor:pointer;color:#a6e8b8}.tr.on{color:var(--amber)}
#off{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:var(--dim);letter-spacing:3px}
#opcard{position:fixed;right:14px;bottom:14px;width:300px;z-index:9;background:rgba(2,10,6,.94);border:1px solid var(--red);box-shadow:0 0 22px rgba(255,59,59,.35);display:none}
#opcard h3{margin:0;padding:4px 8px;font-size:11px;letter-spacing:2px;color:#000;background:var(--red);display:flex;justify-content:space-between}
#opcard h3 b{cursor:pointer}
#opmapwrap{position:relative;height:190px;background:#021}#opmap{position:absolute;inset:0;width:100%;height:100%;border:0;filter:grayscale(.3) brightness(.85) hue-rotate(60deg)}
#opdot{position:absolute;left:50%;top:50%;width:14px;height:14px;margin:-7px;border-radius:50%;background:#ff3b3b;box-shadow:0 0 0 0 rgba(255,59,59,.7);animation:pulse 1.6s infinite;pointer-events:none}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(255,59,59,.6)}70%{box-shadow:0 0 0 18px rgba(255,59,59,0)}100%{box-shadow:0 0 0 0 rgba(255,59,59,0)}}
#opmeta{padding:5px 8px;color:#c8ffd8;font-size:11px}#opmeta b{color:var(--amber)}
/* live browser view in the middle of the screen */
#bvcard{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:40;width:min(72vw,900px);height:min(70vh,620px);
  background:#010603;border:1px solid var(--cy);box-shadow:0 0 40px rgba(70,216,255,.35);display:none;flex-direction:column}
#bvcard.show{display:flex}
#bvbar{display:flex;align-items:center;gap:8px;padding:5px 10px;background:#06212b;color:var(--cy);font-size:12px;border-bottom:1px solid var(--cy)}
#bvbar .dot{width:9px;height:9px;border-radius:50%;background:var(--cy);box-shadow:0 0 8px var(--cy)}
#bvurl{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#bfefff}
#bvbar b{cursor:pointer;color:var(--cy)}
#bvimg{flex:1;min-height:0;width:100%;object-fit:contain;background:#000}
#ticker{color:var(--cy);white-space:nowrap;overflow:hidden;max-width:34vw;font-size:12px}
#ticker b{color:var(--g)}.dn{color:var(--red)!important}.up{color:var(--g)!important}
#wx{color:var(--amber);font-size:12px;white-space:nowrap}
/* jellyfish robot — watch it think */
#jelly{position:relative;height:120px;margin:2px 0 6px;display:flex;align-items:center;justify-content:center}
.jf{width:70px;height:92px;animation:bob 2.6s ease-in-out infinite}
@keyframes bob{0%,100%{transform:translateY(0)}50%{transform:translateY(-8px)}}
.jf .dome{fill:#22e05a;opacity:.85;filter:drop-shadow(0 0 10px #22e05a)}
.jf .eye{fill:#021;}.jf .spark{fill:#bfffd0}
.jf .ten{stroke:#22e05a;stroke-width:2;fill:none;opacity:.8;animation:sway 1.8s ease-in-out infinite}
.jf .ten:nth-child(odd){animation-delay:.4s}
@keyframes sway{0%,100%{transform:translateX(0)}50%{transform:translateX(4px)}}
.bub{position:absolute;bottom:0;width:6px;height:6px;border-radius:50%;background:#46d8ff;opacity:.6;animation:rise 3s linear infinite}
@keyframes rise{0%{transform:translateY(0);opacity:.7}100%{transform:translateY(-110px);opacity:0}}
.busy .jf{animation-duration:1.1s}.busy .dome{fill:#46d8ff}
#gs{position:fixed;inset:0;z-index:50;background:#010603;display:flex;flex-direction:column;align-items:center;justify-content:center;transition:opacity .8s}
#gs.gone{opacity:0;pointer-events:none}
#gs svg{width:140px;height:140px}#gs .dish{transform-origin:70px 70px;animation:scan 2.2s ease-in-out infinite}
@keyframes scan{0%,100%{transform:rotate(-28deg)}50%{transform:rotate(28deg)}}
#gs .beam{stroke:#22e05a;stroke-width:2;opacity:.5;animation:ping 1.1s linear infinite}
@keyframes ping{0%{opacity:.7}100%{opacity:0}}
#gstxt{color:#22e05a;letter-spacing:3px;margin-top:14px;font-size:13px}
</style></head><body><canvas id="rain"></canvas><canvas id="sea"></canvas>
<div id="gs"><svg viewBox="0 0 140 140"><circle class="beam" cx="70" cy="70" r="30" fill="none"/><circle class="beam" cx="70" cy="70" r="46" fill="none" style="animation-delay:.5s"/>
 <g class="dish"><ellipse cx="70" cy="60" rx="34" ry="16" fill="none" stroke="#22e05a" stroke-width="2"/><line x1="70" y1="60" x2="70" y2="110" stroke="#22e05a" stroke-width="3"/><circle cx="70" cy="60" r="3" fill="#bfffd0"/></g></svg>
 <div id="gstxt">◉ GROUND STATION · ACQUIRING SATELLITES…</div></div>
<div class="top"><span class="cls">TOP SECRET // OMEGA</span><span class="ttl">OCEAN DECK</span><span class="sub">OMEGA SOFTWARE · THOMAS LEE HARVEY</span>
<span id="ticker" class="sub">◉ markets…</span><span class="sp"></span><span id="wx" class="sub"></span><span id="np"></span><span id="clock" class="sub"></span></div>
<div class="grid">
 <div class="p" id="live"><h3>LIVE // WHAT OCEAN BLUE IS DOING</h3><div class="b">
   <div id="jelly"><svg class="jf" viewBox="0 0 70 92">
     <path class="dome" d="M5 40 C5 12 65 12 65 40 C65 48 58 52 50 52 L20 52 C12 52 5 48 5 40 Z"/>
     <circle class="eye" cx="27" cy="36" r="4"/><circle class="eye" cx="43" cy="36" r="4"/>
     <circle class="spark" cx="28.5" cy="34.5" r="1.3"/><circle class="spark" cx="44.5" cy="34.5" r="1.3"/>
     <path class="ten" d="M16 52 q-3 14 2 28 q4 10 -1 10"/><path class="ten" d="M26 54 q-2 16 1 30"/>
     <path class="ten" d="M35 55 q0 18 0 32"/><path class="ten" d="M44 54 q2 16 -1 30"/>
     <path class="ten" d="M54 52 q3 14 -2 28 q-4 10 1 10"/></svg></div>
   <div id="word">standing by…</div><div id="meta">0 tokens this session</div><div id="feed"></div></div></div>
 <div class="p" id="code"><h3>CODE // WRITTEN LIVE</h3><div id="codefile"></div><div class="b"><pre id="codepre"></pre></div></div>
 <div class="p"><h3>TV // LIVE EARTH + CAMERAS</h3><div id="tvbox"><div id="off">TV OFF · say "turn the TV on"</div></div>
  <div class="ctl"><button onclick="tvOn()">ON</button><button onclick="tvNext(-1)">◀ CH</button><button onclick="tvNext(1)">CH ▶</button>
  <button onclick="flip=!flip;this.textContent=flip?'FLIP: ON':'FLIP: OFF'">FLIP: ON</button><button onclick="tvOff()">OFF</button></div></div>
 <div class="p"><h3>MUSIC // OMEGA DASHBOARD LIBRARY</h3><div id="yt"></div>
  <div class="ctl"><button onclick="mPlay()">▶</button><button onclick="P&&P.pauseVideo()">❚❚</button><button onclick="mNext()">NEXT</button>
  <button onclick="src('stars')">STARRED</button><button onclick="src('playlist')">PLAYLIST</button><button onclick="src('feed')">DISCOVER</button></div>
  <div id="musiclist"></div></div>
</div>
<div id="bvcard"><div id="bvbar"><span class="dot"></span><span>AGENT BROWSER</span><span id="bvurl"></span><b onclick="$('#bvcard').classList.remove('show')">✕</b></div><img id="bvimg"></div>
<div id="opcard"><h3><span>◉ OCEAN // OPERATOR LOCATION</span><b onclick="$('#opcard').style.display='none'">✕</b></h3>
 <div id="opmapwrap"><iframe id="opmap" loading="lazy"></iframe><div id="opdot"></div></div>
 <div id="opmeta"></div></div>
<script>
const T="__TOKEN__",$=s=>document.querySelector(s);
// binary rain
const cv=$("#rain"),cx=cv.getContext("2d");let cols=[];function rs(){cv.width=innerWidth;cv.height=innerHeight;cols=Array(Math.ceil(cv.width/14)).fill(0).map(()=>Math.random()*-60)}rs();onresize=rs;
// v5.0 ocean of creatures — bubbles, a school of fish, and a dolphin that jumps the surface. Light on CPU; fun to watch.
(function(){const c=$("#sea"),x=c.getContext("2d");let W,H,surf,t=0;
function R(){W=c.width=innerWidth;H=c.height=innerHeight;surf=H*0.15;}R();addEventListener("resize",R);
const rnd=(a,b)=>a+Math.random()*(b-a),FC=["#46d8ff","#5bffd0","#7fb8ff","#39e0a0","#9ad8ff"];
let bub=[],fish=[],dolph=null;
for(let i=0;i<34;i++)bub.push({x:Math.random(),y:Math.random(),r:rnd(1.5,4),s:rnd(.25,.8)});
function mkfish(){const dir=Math.random()<.5?1:-1;return{x:dir>0?-.06:1.06,y:rnd(surf/H+.06,.96),vx:dir*rnd(.0007,.0024),sc:rnd(.6,1.6),col:FC[(Math.random()*FC.length)|0],wig:rnd(0,6.28)};}
for(let i=0;i<16;i++){const f=mkfish();f.x=Math.random();fish.push(f);}
function fishDraw(f){const px=f.x*W,py=f.y*H,s=10*f.sc,d=Math.sign(f.vx)||1;x.save();x.translate(px,py);x.scale(d,1);x.globalAlpha=.85;x.fillStyle=f.col;
 x.beginPath();x.ellipse(0,0,s,s*.52,0,0,6.28);x.fill();
 x.beginPath();x.moveTo(-s,0);x.lineTo(-s-s*.8,-s*.5);x.lineTo(-s-s*.8,s*.5);x.closePath();x.fill();
 x.fillStyle="#021";x.beginPath();x.arc(s*.5,-s*.12,s*.12,0,6.28);x.fill();x.restore();}
function dolphDraw(){if(!dolph)return;dolph.p+=.006;if(dolph.p>=1){dolph=null;return;}
 const p=dolph.p,px=(dolph.x0+dolph.dir*dolph.span*p)*W,arc=Math.sin(p*Math.PI),py=surf-arc*dolph.h*H;
 x.save();x.translate(px,py);x.scale(dolph.dir,1);x.rotate(Math.cos(p*Math.PI)*0.8);x.globalAlpha=.92;x.fillStyle="#bfe9ff";
 x.beginPath();x.ellipse(0,0,26,9,0,0,6.28);x.fill();
 x.beginPath();x.moveTo(-26,0);x.lineTo(-42,-11);x.lineTo(-34,2);x.closePath();x.fill();
 x.beginPath();x.moveTo(2,-7);x.lineTo(13,-21);x.lineTo(17,-6);x.closePath();x.fill();x.restore();}
function sea(){t++;x.clearRect(0,0,W,H);
 const g=x.createLinearGradient(0,surf,0,H);g.addColorStop(0,"rgba(10,60,90,0)");g.addColorStop(.15,"rgba(8,46,74,.25)");g.addColorStop(1,"rgba(2,16,28,.55)");x.fillStyle=g;x.fillRect(0,surf,W,H-surf);
 x.strokeStyle="rgba(90,220,255,.35)";x.lineWidth=2;x.beginPath();for(let i=0;i<=W;i+=8){const y=surf+Math.sin(i*.02+t*.03)*4+Math.sin(i*.05+t*.05)*2;i?x.lineTo(i,y):x.moveTo(i,y);}x.stroke();
 for(const b of bub){b.y-=b.s/260;if(b.y*H<surf){b.y=1+Math.random()*.1;b.x=Math.random();}x.fillStyle="rgba(120,230,255,.5)";x.beginPath();x.arc(b.x*W+Math.sin(b.y*20)*4,b.y*H,b.r,0,6.28);x.fill();}
 for(const f of fish){f.x+=f.vx;f.wig+=.1;f.y+=Math.sin(f.wig)*.0006;if(f.x>1.12||f.x<-.12)Object.assign(f,mkfish());fishDraw(f);}
 if(!dolph&&Math.random()<.004){const D=Math.random()<.5?1:-1;dolph={p:0,dir:D,x0:D>0?-.1:1.1,span:rnd(.5,.85),h:rnd(.1,.19)};}dolphDraw();
 requestAnimationFrame(sea);}
sea();})();
setInterval(()=>{cx.fillStyle="rgba(2,8,5,.12)";cx.fillRect(0,0,cv.width,cv.height);cx.font="13px monospace";cols.forEach((y,i)=>{cx.fillStyle=Math.random()<.04?"#bfffd0":"#1fae4a";cx.fillText(Math.random()<.5?"0":"1",i*14,y*14);cols[i]=y*14>cv.height&&Math.random()>.97?0:y+1})},55);
setInterval(()=>$("#clock").textContent=new Date().toISOString().slice(11,19)+"Z",1000);
// live feed
let tok=0,codeBuf="",codeFile="";const feed=$("#feed");
function add(t,c){const d=document.createElement("div");d.className="ev "+(c||"");d.textContent=t;feed.prepend(d);while(feed.children.length>200)feed.lastChild.remove()}
function renderCode(){const pre=$("#codepre");pre.innerHTML=codeBuf.split("\n").map((l,i)=>'<span class="ln">'+(i+1)+'</span>'+l.replace(/[&<>]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]))).join("\n");pre.parentElement.scrollTop=1e9;$("#codefile").textContent=codeFile?"▸ "+codeFile:""}
// crypto ticker (free CoinGecko, no key)
function money(){fetch("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum,solana&vs_currencies=usd&include_24hr_change=true")
  .then(r=>r.json()).then(d=>{const row=[["BTC","bitcoin"],["ETH","ethereum"],["SOL","solana"]].map(([s,id])=>{
    const p=d[id]; if(!p)return ""; const ch=p.usd_24h_change||0; const cls=ch>=0?"up":"dn";
    return `<b>${s}</b> $${p.usd.toLocaleString()} <span class="${cls}">${ch>=0?"▲":"▼"}${Math.abs(ch).toFixed(1)}%</span>`;
  }).filter(Boolean).join("   ·   "); if(row)$("#ticker").innerHTML="◉ "+row;}).catch(()=>{});}
money(); setInterval(money,30000);
// ground-station intro: lock on, then reveal the deck
setTimeout(()=>{const g=$("#gs");if(g){$("#gstxt").textContent="◉ LINK ESTABLISHED · OCEAN DECK ONLINE";setTimeout(()=>g.classList.add("gone"),600);}},2400);
// weather (free Open-Meteo, no key) — set when we learn the operator location
const WX={0:"☀ clear",1:"🌤 mainly clear",2:"⛅ partly cloudy",3:"☁ overcast",45:"🌫 fog",48:"🌫 fog",51:"🌦 drizzle",61:"🌧 rain",63:"🌧 rain",65:"🌧 heavy rain",71:"🌨 snow",80:"🌦 showers",95:"⛈ storm"};
function weather(lat,lon){fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,weather_code`)
  .then(r=>r.json()).then(d=>{const c=d.current||{};const f=Math.round((c.temperature_2m*9/5)+32);
    $("#wx").textContent=`${WX[c.weather_code]||"•"}  ${f}°F`;}).catch(()=>{});}
// floating bubbles around the jellyfish
const jw=$("#jelly");for(let i=0;i<6;i++){const b=document.createElement("div");b.className="bub";
  b.style.left=(20+i*8)+"px";b.style.animationDelay=(i*0.5)+"s";b.style.animationDuration=(2.5+Math.random()*1.5)+"s";jw.appendChild(b);}
let busyT=0;function busy(on){$("#live").classList.toggle("busy",on);}
const es=new EventSource("/events?t="+T);es.onmessage=e=>{const d=JSON.parse(e.data);
 if(d.k==="status"){$("#word").textContent=d.word+"…";busy(true);clearTimeout(busyT);busyT=setTimeout(()=>busy(false),6000);}
 else if(d.k==="tokens"){tok=d.total;$("#meta").textContent=tok.toLocaleString()+" tokens this session"+(d.brain?" · "+d.brain:"")}
 else if(d.k==="user")add("▸ THOMAS: "+d.text);
 else if(d.k==="answer")add("◂ OCEAN BLUE: "+d.text);
 else if(d.k==="tool")add("⚙ "+d.name+" "+(d.args||""),"tool");
 else if(d.k==="result")add("  ⎿ "+d.text,d.ok===false?"err":"tool");
 else if(d.k==="code"){codeFile=d.file||codeFile;codeBuf=d.text;renderCode()}
 else if(d.k==="fork"||d.k==="agents")add("⑂ "+d.text,"fork");
 else if(d.k==="where")showWhere(d);
 else if(d.k==="browser")showBrowser(d);
 else if(d.k==="cmd")run(d)};
let bvT=0;
function showBrowser(d){if(d.img){$("#bvimg").src="data:image/jpeg;base64,"+d.img;}$("#bvurl").textContent=d.url||"";
 $("#bvcard").classList.add("show");add("🌐 browser: "+(d.url||""),"tool");
 clearTimeout(bvT);bvT=setTimeout(()=>$("#bvcard").classList.remove("show"),30000);}
function showWhere(d){if(typeof d.lat!=="number")return;const D=0.01;
 const bbox=[(d.lon-D).toFixed(5),(d.lat-D).toFixed(5),(d.lon+D).toFixed(5),(d.lat+D).toFixed(5)].join(",");
 $("#opmap").src="https://www.openstreetmap.org/export/embed.html?bbox="+bbox+"&layer=mapnik&marker="+d.lat+","+d.lon;
 $("#opmeta").innerHTML="<b>"+(d.host||"operator")+"</b> "+(d.ip?("· "+d.ip):"")+"<br>"+d.lat+", "+d.lon+(d.acc?(" · ±"+d.acc+" m"):"")+"<br><span style='color:#3c6b4a'>"+(d.when||"")+" · SECURE</span>";
 $("#opcard").style.display="block"; weather(d.lat,d.lon);}
// TV
let CH=[],ci=0,flip=true,hls=null,tvIsOn=false,lastFlip=0;
fetch("/tv?t="+T).then(r=>r.json()).then(c=>CH=c);
function show(){const c=CH[ci];if(!c)return;const b=$("#tvbox");if(hls){hls.destroy();hls=null}b.innerHTML="";
 if(c.kind==="hls"){const v=document.createElement("video");v.muted=true;v.autoplay=true;v.playsInline=true;b.appendChild(v);
  if(window.Hls&&Hls.isSupported()){hls=new Hls({manifestLoadingTimeOut:12000,levelLoadingTimeOut:12000});hls.loadSource(c.src);hls.attachMedia(v);hls.on(Hls.Events.ERROR,(ev,dt)=>{if(dt&&dt.fatal&&tvIsOn)setTimeout(()=>tvNext(1),500)})}else{v.src=c.src;v.addEventListener("error",()=>{if(tvIsOn)setTimeout(()=>tvNext(1),500)})}v.play().catch(()=>{})}
 else if(c.kind==="image"){const im=document.createElement("img");im.onerror=()=>{if(tvIsOn)setTimeout(()=>tvNext(1),500)};im.src=c.src+(c.src.includes("?")?"&":"?")+"t="+Date.now();b.appendChild(im)}
 else{const f=document.createElement("iframe");f.src=c.src;f.allow="autoplay; encrypted-media";b.appendChild(f)}
 const n=document.createElement("div");n.id="tvname";n.textContent="CH "+(ci+1)+" · "+c.name;b.appendChild(n);
 fetch("/screen?t="+T,{method:"POST",body:JSON.stringify({name:c.name,about:c.about||c.name})});lastFlip=Date.now()}
function tvOn(){tvIsOn=true;if(!CH.length)return setTimeout(tvOn,500);show()}
function tvOff(){tvIsOn=false;if(hls){hls.destroy();hls=null}$("#tvbox").innerHTML='<div id="off">TV OFF · say "turn the TV on"</div>';fetch("/screen?t="+T,{method:"POST",body:"{}"})}
function tvNext(d){if(!tvIsOn)return tvOn();ci=(ci+d+CH.length)%CH.length;show()}
setInterval(()=>{if(tvIsOn&&flip&&CH.length&&Date.now()-lastFlip>25000){const c=CH[ci];if(c&&(c.kind==="image"||c.kind==="page"))tvNext(1)}},1000);
// music
let LIB={stars:[],playlist:[],feed:[]},list=[],mi=0,P=null,ready=false,want=false;
fetch("/music?t="+T).then(r=>r.json()).then(l=>{LIB=l;src("stars",true)});
function src(k,quiet){list=(LIB[k]||[]).slice();for(let i=list.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[list[i],list[j]]=[list[j],list[i]]}mi=0;draw();if(!quiet)mPlay()}
function draw(){$("#musiclist").innerHTML=list.map((s,i)=>'<div class="tr'+(i===mi?' on':'')+'" onclick="mi='+i+';mPlay()">'+(i===mi?"♪ ":"  ")+(s.title||"").replace(/[<&]/g,"")+' <span style="color:#3c6b4a">· '+(s.channel||"").replace(/[<&]/g,"")+'</span></div>').join("")}
const tag=document.createElement("script");tag.src="https://www.youtube.com/iframe_api";document.head.appendChild(tag);
window.onYouTubeIframeAPIReady=()=>{P=new YT.Player("yt",{height:"150",width:"100%",playerVars:{autoplay:1,playsinline:1},
 events:{onReady:()=>{ready=true;if(want)mPlay()},onStateChange:e=>{if(e.data===0)mNext()},onError:()=>setTimeout(mNext,800)}})};
function mPlay(){want=true;if(!ready||!list.length)return;const s=list[mi];P.loadVideoById(s.id);draw();
 $("#np").textContent="♪ NOW PLAYING: "+s.title+" — "+s.channel;fetch("/np?t="+T,{method:"POST",body:JSON.stringify(s)})}
function mNext(){if(!list.length)return;mi=(mi+1)%list.length;mPlay()}
function run(d){if(d.name==="music_play")mPlay();else if(d.name==="music_pause"){P&&P.pauseVideo();$("#np").textContent="❚❚ paused"}
 else if(d.name==="music_next")mNext();else if(d.name==="music_src")src(d.which);else if(d.name==="music_stop"){want=false;P&&P.stopVideo();$("#np").textContent=""}
 else if(d.name==="tv_on")tvOn();else if(d.name==="tv_off")tvOff();else if(d.name==="tv_next")tvNext(1);else if(d.name==="tv_flip"){flip=!!d.on}}
</script></body></html>"""
