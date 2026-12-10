#!/usr/bin/env python3
"""Ocean Code - a terminal coding agent powered by Ocean Blue, the owner's own models.

An original agentic coding CLI in the same spirit as Claude Code (written from scratch; no Claude Code source was used):
you chat in your terminal, the model reads and edits your files and runs commands for you, and asks before anything
changes. Python standard library only, so it runs on Windows, Linux and Termux.

  ocean                       interactive session in the current folder
  ocean -p "fix the tests"    one task, then exit
  ocean -c                    continue the last session in this folder
  ocean --brain free|fast|max|auto

BRAINS (v0.2, owner 12-04: "both free and fast, CPU or GPU, use all my real models, add the smartest one"):
  free   Ocean Blue's CPU brains on the research server (Blue Mini, mini-v1), $0. Reached over an SSH tunnel that Ocean Code
         opens by itself (host alias "your-server"), or directly when running on that server.
  fast   Blue-5 (7B) on a RunPod GPU. Paid per second only while it works; sleeps when idle. (Checked 12-04 in the
         worker's own log: the "champion" endpoint loads cipherxsnier/ocean-blue-blue5, not Blue-20.)
  max    the smartest Ocean Blue (Blue-20, 32.8B) once its GPU endpoint exists: set brains.max.base_url in the config.
  auto   (default) the smartest brain that is ready; falls back by itself when one is stuck.

v0.4 (owner 12-04: "use all my brains, AgentProof, my own look"):
  /council QUESTION   every ready brain answers at the same time, they vote, the strongest one settles disagreements
  /proof              every tool step and answer of this session is signed into a tamper-evident AgentProof log
  /verify CMD         a check (your tests) that runs by itself after edits; failures go back to the model to fix
  /jelly              the jellyfish

v0.5 (owner 12-04: "its own advanced agent setup, grow intelligence"):
  recall     before each task Ocean Code looks up YOUR verified past work that is most like it and shows the model how it
             was solved. It gets better the more you use it, with no training run. Off: "recall": false
  project map  the model starts every session already knowing the files and the functions in them. Off: "repo_map": false
  ocean --bench [--brain X]   8 real fix-the-code tasks, checked by running code; the score is signed and kept, so you can
             see whether a new brain or a new setup is actually better
v0.6 (owner 12-04: "run the fastest model, a screen pops up when it opens its browser, make the agent smarter"):
  browser    the agent has its own browser: a real window opens on your screen and you watch it open pages, read them,
             click and type. Its own profile (~/.ocean/browser), never your logged-in one. Clicking and typing ask first.
  /speed     asks every brain for a few words and times it; auto then uses whichever brain is really fastest right now,
             and skips a GPU whose queue is jammed without sending it a job (so a stuck GPU costs you no wait and no money)
  smarter    before it says "done" after an edit it must prove it by running something; when a brain goes in circles or
             its fix keeps failing your check, auto hands the task to the next stronger brain that is ready
Config: ~/.ocean/config.json   Project memory: OCEAN.md   Settings (permissions, hooks): ~/.ocean/settings.json and
./.ocean/settings.json   Skills: ./.ocean/skills/*/SKILL.md and ~/.ocean/skills/*/SKILL.md
"""
import argparse
import atexit
import base64
import contextlib
import difflib
import io
import fnmatch
import glob as _glob
import hashlib
import html
import importlib.util
import http.client
import json
import math
import os
import platform
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:                                   # v0.8 (owner 12-08): the live deck (screen, music, TV) and the login gate, bundled alongside
    import ocean_deck as DK
except ImportError:                    # pragma: no cover
    DK = None
try:
    import ocean_gate as GATE
except ImportError:                    # pragma: no cover
    GATE = None
DECK = None                            # the running deck, once the REPL opens it


def deck(kind, **d):
    """Send one live event to the pop-up deck (no-op when it isn't open)."""
    if DECK is not None:
        try:
            DECK.emit(kind, **d)
        except Exception:  # noqa: BLE001
            pass


VERSION = "4.13.0"
EDITION = "CUSTOMER"
HOME = os.environ.get("OCEAN_HOME") or os.path.expanduser("~/.ocean")   # tests set OCEAN_HOME: they must never touch the real one
CFG_PATH = os.path.join(HOME, "config.json")
SESS_DIR = os.path.join(HOME, "sessions")
MAX_STEPS = 40
MAX_TOOL_OUT = 8000

# ================================================================ look: the Ocean theme
if sys.platform == "win32":
    os.system("")                                       # turn on ANSI colours in the Windows console
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
TTY = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

# the Ocean Deep palette (same as the Windows Terminal scheme), 16 colours in console order
OCEAN_PALETTE = ["#04111D", "#1E3A6E", "#3A9A5C", "#1F8FA8", "#8A2E3C", "#6A4FB0", "#B08A2E", "#CFEFFF",
                 "#3A5A75", "#2E9BFF", "#7FE3A8", "#5FE1FF", "#FF6B7A", "#BBAFFF", "#FFD36B", "#FFFFFF"]


def ocean_console():
    """In a classic Windows console window (not Windows Terminal), switch THIS window's 16-colour table to the Ocean palette.
    Old consoles squeeze 256 colours into those 16, so without this a green 'hacker' theme turns every blue green."""
    if sys.platform != "win32" or not TTY or os.environ.get("WT_SESSION") or os.environ.get("OCEAN_KEEP_COLORS"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class RECT(ctypes.Structure):
            _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]

        class INFOEX(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.ULONG), ("dwSize", COORD), ("dwCursorPosition", COORD), ("wAttributes", wintypes.WORD),
                        ("srWindow", RECT), ("dwMaximumWindowSize", COORD), ("wPopupAttributes", wintypes.WORD),
                        ("bFullscreenSupported", wintypes.BOOL), ("ColorTable", wintypes.DWORD * 16)]
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)
        info = INFOEX()
        info.cbSize = ctypes.sizeof(INFOEX)
        if not k32.GetConsoleScreenBufferInfoEx(h, ctypes.byref(info)):
            return False
        for i, hx in enumerate(OCEAN_PALETTE):
            r, g, b = int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16)
            info.ColorTable[i] = r | (g << 8) | (b << 16)
        info.wAttributes = 0x07                                  # default text = palette 7 on palette 0
        info.srWindow.Right += 1                                 # Windows quirk: otherwise the window shrinks by one
        info.srWindow.Bottom += 1
        ok = bool(k32.SetConsoleScreenBufferInfoEx(h, ctypes.byref(info)))
        k32.SetConsoleTitleW("Ocean Code")
        if ok:
            sys.stdout.write("\033[2J\033[H")                     # repaint the whole window in the new background
            sys.stdout.flush()
        return ok
    except Exception:  # noqa: BLE001
        return False


def col(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else str(s)


def _theme():
    """v1.0 (owner 12-08: "make it look military grade"): "military" (default) or "ocean" (the v0.x look).
    Set "theme" in the config, /theme in the REPL, or OCEAN_THEME=ocean|military."""
    t = os.environ.get("OCEAN_THEME")
    if not t:
        try:
            with open(CFG_PATH, encoding="utf-8") as f:
                t = json.load(f).get("theme")
        except (OSError, ValueError):
            t = None
    return t if t in ("military", "ocean", "code", "reef", "midnight", "sunrise") else "code"   # owner 12-08 later: "make it look like claude code but ocean code"
    # 2026-12-10 owner: 3 new palettes added (reef/midnight/sunrise) alongside the original 3


THEME = _theme()
_PAL = {"ocean": {"brand": "38;5;39", "foam": "38;5;123", "deep": "38;5;25", "gold": "38;5;178", "ok": "38;5;114", "warn": "38;5;221"},
        "military": {"brand": "38;5;106", "foam": "38;5;150", "deep": "38;5;58", "gold": "38;5;214", "ok": "38;5;112",
                     "warn": "38;5;214"},
        "code": {"brand": "38;5;39", "foam": "38;5;117", "deep": "38;5;240", "gold": "38;5;39", "ok": "38;5;114", "warn": "38;5;221"},
        "reef": {"brand": "38;5;43", "foam": "38;5;209", "deep": "38;5;30", "gold": "38;5;215", "ok": "38;5;78", "warn": "38;5;203"},
        "midnight": {"brand": "38;5;99", "foam": "38;5;189", "deep": "38;5;54", "gold": "38;5;226", "ok": "38;5;85", "warn": "38;5;213"},
        "sunrise": {"brand": "38;5;208", "foam": "38;5;222", "deep": "38;5;95", "gold": "38;5;220", "ok": "38;5;150", "warn": "38;5;203"}}
PAL = _PAL[THEME]
OCEAN = lambda s: col(PAL["brand"], s)     # noqa: E731  brand (ocean blue / tactical olive)
FOAM = lambda s: col(PAL["foam"], s)       # noqa: E731  highlight (cyan / phosphor green)
DEEP = lambda s: col(PAL["deep"], s)       # noqa: E731  frames (deep blue / drab)
DIM = lambda s: col("2", s)                # noqa: E731
BOLD = lambda s: col("1", s)               # noqa: E731
RED = lambda s: col("38;5;203", s)         # noqa: E731
GREEN = lambda s: col(PAL["ok"], s)        # noqa: E731
YEL = lambda s: col(PAL["warn"], s)        # noqa: E731
GOLD = lambda s: col(PAL["gold"], s)       # noqa: E731
DOT = ("■" if THEME == "military" else "⏺") if TTY else "*"
GRAY = lambda s: col("38;5;245", s)     # noqa: E731
WAVE = "◆" if THEME == "military" else "≋"
BOX = {"ocean": "╭─╮│╰╯", "military": "┏━┓┃┗┛", "code": "╭─╮│╰╯",
       "reef": "╭─╮│╰╯", "midnight": "╭─╮│╰╯", "sunrise": "╭─╮│╰╯"}[THEME]
BANNER = r"""
   ____                          ______          __
  / __ \_________  ____ _____   / ____/___  ____/ /__
 / / / / ___/ _ \/ __ `/ __ \ / /   / __ \/ __  / _ \
/ /_/ / /__/  __/ /_/ / / / // /___/ /_/ / /_/ /  __/
\____/\___/\___/\__,_/_/ /_/ \____/\____/\__,_/\___/
""" if THEME == "ocean" else r"""
 ▄██████▄   ▄████████    ▄████████    ▄████████ ███▄▄▄▄
███    ███ ███    ███   ███    ███   ███    ███ ███▀▀▀██▄
███    ███ ███    █▀    ███    █▀    ███    ███ ███   ███
███    ███ ███         ▄███▄▄▄       ███    ███ ███   ███
███    ███ ███        ▀▀███▀▀▀     ▀███████████ ███   ███
 ▀██████▀  ████████▀    ██████████   ███    █▀   ▀█   █▀
   OMEGA SOFTWARE  //  OCEAN CODE SUPER AGENT CLI  //  PREMIUM
"""


# The Ocean Code jellyfish (original art). Row colours run from the bell (violet) down the tentacles (sea blue).
JELLY = r"""
     .-~~~~~~~-.
   .'   o   o   '.
  (      \_/      )
   `~-.,_____,.-~`
     / |  \ /  | \
    (  )  ( )  (  )
     \ (  ) (  ) /
      `  '  `  '
"""
JELLY_ROWS = [213, 177, 177, 141, 123, 87, 45, 39]
BUBBLES = "°oO∘." if TTY else "oO."


def jelly_art(flip=False):
    art = JELLY.strip("\n").splitlines()
    if flip:                                             # the tentacles sway the other way
        sw = {"/": "\\", "\\": "/", "(": ")", ")": "("}
        art = art[:4] + ["".join(sw.get(c, c) for c in ln) for ln in art[4:]]
    w = max(len(a) for a in art)
    return [a.ljust(w) for a in art]


def bubble_col(rows, rng, width=7, density=0.45):
    """`rows` short strings with a few bubbles in them."""
    out = []
    for _ in range(rows):
        cells = [" "] * width
        if rng.random() < density:
            cells[rng.randrange(width)] = rng.choice(BUBBLES)
        out.append("".join(cells))
    return out


def jelly_lines(seed=None, flip=False, bubbles=None, side=None):
    """The jellyfish with bubbles beside it; `side` (a list of lines) is drawn to its right when the window is wide enough."""
    rng = random.Random(seed)
    art = jelly_art(flip)
    bub = bubbles if bubbles is not None else bubble_col(len(art), rng)
    out = []
    for i, a in enumerate(art):
        ln = col(f"38;5;{JELLY_ROWS[min(i, len(JELLY_ROWS) - 1)]}", a) + " " + FOAM(bub[i] if i < len(bub) else "")
        if side and 1 <= i <= len(side):
            ln += " " + side[i - 1]
        out.append(ln)
    return out


def jelly_swim(seconds=2.4):
    """A short animation: the jellyfish pulses and its bubbles rise. Plain print when this is not a terminal."""
    if not TTY:
        print("\n".join(jelly_lines(seed=1)))
        return
    rng = random.Random()
    h = len(jelly_art())
    bub = bubble_col(h, rng)
    t0, i = time.time(), 0
    sys.stdout.write("\n" * h)
    try:
        while time.time() - t0 < seconds:
            bub = bub[1:] + bubble_col(1, rng, density=0.7)          # bubbles rise one row per frame
            sys.stdout.write(f"\033[{h}A")
            for ln in jelly_lines(flip=bool((i // 3) % 2), bubbles=bub):
                sys.stdout.write("\r  " + ln + "\033[K\n")
            sys.stdout.flush()
            i += 1
            time.sleep(0.12)
    except KeyboardInterrupt:
        pass


def vis_len(s):
    return len(re.sub(r"\033\[[0-9;]*m", "", s))


def ui_width():
    return max(min(shutil.get_terminal_size((90, 20)).columns - 1, 110), 40)


def box(lines, color=OCEAN, width=None):
    w = width or ui_width()
    tl, hz, tr, vt, bl, br = BOX
    out = [color(tl + hz * (w - 2) + tr)]
    for ln in lines:
        pad = w - 4 - vis_len(ln)
        out.append(color(vt + " ") + ln + " " * max(0, pad) + color(" " + vt))
    out.append(color(bl + hz * (w - 2) + br))
    return "\n".join(out)


def rule(label=""):
    w = max(min(shutil.get_terminal_size((90, 20)).columns, 100), 40)
    if not label:
        return DEEP("─" * w)
    return DEEP("─" * 2 + " ") + DIM(label) + DEEP(" " + "─" * max(2, w - 4 - vis_len(label)))


# ---------------------------------------------------------------- thinking words: always "-ing", never the same one twice
_WORDS = """Pondering Fidgeting Brewing Conjuring Percolating Mulling Noodling Tinkering Untangling Sifting Charting Navigating
Drifting Surfacing Diving Snorkeling Trawling Dredging Anchoring Rowing Sailing Tacking Jibing Moonwalking Whirlpooling Rippling
Bubbling Simmering Marinating Steeping Distilling Fermenting Crystallizing Synthesizing Calibrating Triangulating Reticulating
Spelunking Excavating Unearthing Decoding Deciphering Translating Riddling Puzzling Scheming Plotting Mapping Sketching Doodling
Weaving Knitting Stitching Splicing Forging Smithing Hammering Chiseling Sculpting Whittling Polishing Burnishing Buffing
Shimmering Glimmering Glowing Sparkling Twinkling Beaming Radiating Humming Whistling Strumming Drumming Jamming Riffing
Improvising Juggling Shuffling Wrangling Herding Corralling Lassoing Harpooning Fishing Netting Casting Reeling Baiting Luring
Combing Raking Gardening Pruning Grafting Sprouting Blooming Ripening Harvesting Composting Tilling Seeding Cultivating
Booting Compiling Linking Parsing Lexing Tokenizing Indexing Caching Hashing Sharding Vectorizing Embedding Transforming
Attending Inferring Deducing Reasoning Hypothesizing Theorizing Philosophizing Contemplating Meditating Daydreaming Stargazing
Moonbathing Beachcombing Sandcastling Surfing Bodyboarding Paddling Kayaking Canoeing Ferrying Lighthousing Beaconing Signaling
Semaphoring Telegraphing Radioing Pinging Echoing Rigging Hoisting Bailing Swabbing Caulking Moseying Sauntering Meandering
Wandering Pacing Tiptoeing Scurrying Zooming Zigzagging Somersaulting Cartwheeling Pirouetting Waltzing Tangoing Grooving
Vibing Bopping Boogieing Shimmying Concocting Alchemizing Transmuting Enchanting Spellcasting Summoning Divining Scrying
Prophesying Bamboozling Hornswoggling Flummoxing Discombobulating Recombobulating Kerfuffling Lollygagging Dillydallying
Gallivanting Galumphing Skedaddling Bumbling Rumbling Crunching Munching Nibbling Chewing Digesting Savoring Sipping Slurping
Snacking Feasting Baking Frosting Sprinkling Whisking Kneading Folding Flipping Toasting Roasting Grilling Searing Caramelizing
Glazing Plating Orbiting Rocketing Launching Docking Warping Teleporting Quantum-leaping Hyperspacing Moonshotting Stargliding
Zapping Sparking Fizzing Crackling Thundering Lightning-bolting Rainmaking Cloudbursting Snowballing Avalanching Glaciering"""
_PRE = "Deep Tide Wave Current Reef Salt Moon Foam Kelp Abyss Coral Pearl Storm Mist Drift Harbor Lagoon Sonar Riptide Undertow".split()
_VERB = ("diving reading sifting charting weaving dreaming humming spinning surfing drifting brewing scanning stitching mapping "
         "chasing wrangling polishing tuning sketching juggling").split()


def _word_pool():
    pool = {w for w in _WORDS.split() if w.endswith("ing")}
    pool |= {f"{p}-{v}" for p in _PRE for v in _VERB}
    return sorted(pool)


_USED_PATH = os.path.join(HOME, "words_used.json")
_used_lock = threading.Lock()


_ON = ("Tim Glim Zor Flum Quib Snor Wib Blor Fizz Kran Mop Dib Plon Zib Grum Whiz Sprock Tum Bram Clox Drem Frob Gloop Hum Jib "
       "Klop Lum Morb Nib Oob Pim Quoz Rub Skib Trin Vor Wum Yib Zan Bloop Crum Dwin Flib Grib Snoz Twib Zorp Blim Spork Wimble").split()
_MID = ("fool ble dazz wob ger snick wizz doo mur flip quan tum zle nom bur jang pop dle zin wump fiz ram dor sprin kle lop "
        "mib nog pud tav gloo bop sizz ruf").split()
_LINK = ["in", "a", "o", "er", "i", "el", "um", "", ""]
_END = "ring ling ning ting zing king ping bing ming ging ding sing ing".split()


def invent_word(rng=random):
    """A made-up word that always ends in -ing, like Timfoolinring (owner 12-08). Millions of combinations."""
    w = rng.choice(_ON) + (rng.choice(_MID) if rng.random() < 0.75 else "") + rng.choice(_LINK) + rng.choice(_END)
    w = re.sub(r"(.)\1\1+", r"\1\1", w)                  # no triple letters
    return w[0].upper() + w[1:].lower()


def next_word():
    """A thinking word that has not been shown before (remembered across sessions). Mostly invented words (Timfoolinring),
    sometimes a real one (Pondering); every one ends in -ing."""
    with _used_lock:
        try:
            used = set(json.load(open(_USED_PATH, encoding="utf-8")))
        except (OSError, ValueError):
            used = set()
        w = None
        if random.random() < 0.8:
            for _ in range(60):
                cand = invent_word()
                if cand not in used:
                    w = cand
                    break
        if w is None:
            pool = [x for x in _word_pool() if x not in used]
            if not pool:
                used, pool = {x for x in used if x not in set(_word_pool())}, _word_pool()
            w = random.choice(pool)
        used.add(w)
        try:
            os.makedirs(HOME, exist_ok=True)
            with open(_USED_PATH, "w", encoding="utf-8") as f:
                json.dump(sorted(used), f)
        except OSError:
            pass
        return w


def shimmer(text, i):
    """A light band that sweeps across the text, like sun on water."""
    if not TTY:
        return text
    n = len(text)
    p = i % (n + 12) - 4
    out = []
    for k, ch in enumerate(text):
        d = abs(k - p)
        hi, near, base = {"military": ("1;38;5;230", "38;5;192", "38;5;106"), "code": ("1;38;5;231", "38;5;153", "38;5;74")}.get(
            THEME, ("1;38;5;231", "38;5;159", "38;5;39"))
        out.append(f"\033[{hi}m{ch}" if d == 0 else f"\033[{near}m{ch}" if d <= 2 else f"\033[{base}m{ch}")
    return "".join(out) + "\033[0m"


CODE_GLYPHS = ["·", "✢", "✳", "∗", "✻", "✽", "✻", "∗", "✳", "✢"] if "utf" in (getattr(sys.stdout, "encoding", "") or "").lower() else ["-", "\\", "|", "/"]
RADAR = "◜◝◞◟" if "utf" in (getattr(sys.stdout, "encoding", "") or "").lower() else "|/-\\"


def radar(i, width=6):
    """v1.1 military thinking glyph: a turning radar arm and a scan bar that sweeps (fits where the stars were)."""
    if not TTY:
        return ""
    k = i % (2 * width - 2)
    pos = k if k < width else 2 * width - 2 - k
    bar = "".join("▮" if j == pos else ("▯" if abs(j - pos) == 1 else "·") for j in range(width))
    return f"\033[1;38;5;214m{RADAR[i % len(RADAR)]}\033[0m \033[38;5;112m{bar}\033[0m"


_UTF = "utf" in (getattr(sys.stdout, "encoding", "") or "").lower()
# a star's life: appears, grows, POPS, fades (all single-width characters)
POP = (["·", "✧", "✦", "✶", "✷", "✺", "*", "˙"] if _UTF else [".", "+", "*", "x", "X", "*", ".", "'"])
POP_COL = ["38;5;240", "38;5;117", "38;5;231", "38;5;228", "1;38;5;226", "1;38;5;214", "38;5;208", "38;5;240"]
# 2026-12-10 owner ("always have bubble pops stars waves... mini pixelated animals jumping and swimming"):
# a few cells pop as a tiny sea-creature doodle instead of a plain star. Same 8-frame cadence as POP so
# StarField doesn't need its own timing -- just a different glyph/colour table, picked at spawn time.
CRITTERS = {
    "fish": (["·", "≺", "≪", "〈", "≪", "≺", "·", " "] if _UTF else [".", "<", "<<", "(", "<<", "<", ".", " "],
             ["38;5;240", "38;5;45", "38;5;39", "1;38;5;51", "38;5;39", "38;5;45", "38;5;240", "38;5;240"]),
    "crab": (["·", "x", "X", "✕", "X", "x", "·", " "] if _UTF else [".", "x", "X", "+", "X", "x", ".", " "],
             ["38;5;240", "38;5;209", "38;5;203", "1;38;5;202", "38;5;203", "38;5;209", "38;5;240", "38;5;240"]),
    "star": (["·", "⋆", "✢", "✺", "✢", "⋆", "·", " "] if _UTF else [".", "*", "+", "x", "+", "*", ".", " "],
             ["38;5;240", "38;5;228", "1;38;5;226", "1;38;5;220", "1;38;5;226", "38;5;228", "38;5;240", "38;5;240"]),
}
CRITTER_NAMES = list(CRITTERS)


class StarField:
    """Stars that pop around the thinking line (v0.9, owner 12-08: "with stars that pop").
    2026-12-10 (owner: "mini pixelated animals jumping and swimming"): a fraction of spawns are a tiny
    critter doodle (fish/crab/star-twinkle) instead of a plain star, same 8-frame cadence either way."""

    def __init__(self, n, rng=random, spawn=0.16, critter_chance=0.25):
        self.cells, self.rng, self.spawn, self.critter_chance = [-1] * n, rng, spawn, critter_chance
        self.kind = [None] * n   # None = plain star (POP/POP_COL); else a CRITTERS key

    def step(self):
        for k, st in enumerate(self.cells):
            if st >= 0:
                frames = CRITTERS[self.kind[k]][0] if self.kind[k] else POP
                self.cells[k] = st + 1 if st + 1 < len(frames) else -1
            elif self.rng.random() < self.spawn:
                self.cells[k] = 0
                self.kind[k] = self.rng.choice(CRITTER_NAMES) if self.rng.random() < self.critter_chance else None
        return self

    def render(self, color=True):
        out = []
        for k, st in enumerate(self.cells):
            if st < 0:
                out.append(" ")
                continue
            glyphs, cols = CRITTERS[self.kind[k]] if self.kind[k] else (POP, POP_COL)
            out.append(f"\033[{cols[st]}m{glyphs[st]}\033[0m" if color else glyphs[st])
        return "".join(out)


ACTIVITY = {"step": 0, "what": "", "t": 0.0}
WAVE = "▁▂▃▄▅▆▇█▇▆▅▄▃▂"
POP_FRAMES = [".", "∘", "°", "o", "O", "°", "∘", " "]   # a bubble rising and popping, one cell


def set_activity(step=None, what=None):
    if step is not None:
        ACTIVITY["step"] = step
    if what is not None:
        ACTIVITY["what"], ACTIVITY["t"] = what, time.time()


def activity_line(i, room=60):
    """`  ▂▄▆█▆▄ step 3 ⎿ Update avg.py` -- shrinks (what, then step, then wave) to fit `room` visible columns."""
    if room < 8:
        return ""
    wave = "".join(WAVE[(i + k * 2) % len(WAVE)] for k in range(6))
    parts = [" " + col("38;5;39", wave)]
    if ACTIVITY["step"]:
        parts.append(GRAY(f" step {ACTIVITY['step']}"))
    what = ACTIVITY["what"]
    if what:
        used = sum(vis_len(p) for p in parts)
        left = room - used - 4
        if left >= 10:
            parts.append(GRAY(" ⎿ ") + FOAM(what[:left]))
    out = "".join(parts)
    while vis_len(out) > room and len(parts) > 1:
        parts.pop()
        out = "".join(parts)
    return out if vis_len(out) <= room else ""


class Spinner:
    """The thinking line:  ✦·✶ Ocean Blue is Timfoolinring… ✺˙ (12s · ↓ 85 tokens · ctrl+c to interrupt)"""
    STARS = ".∘°oO°∘." if TTY else "|/-\\"           # (v0.8 bubble; v0.9 draws popping stars instead)

    def __init__(self, fixed=None, who="Ocean Blue"):
        self.fixed, self.who = fixed, who
        self.word = fixed or next_word()
        self.label = None                       # a note shown in the brackets (e.g. "GPU waking 20s")
        self.tokens = 0
        self.on, self.t0, self.th = False, time.time(), None

    def start(self):
        if not TTY or self.on:
            return self
        self.on = True
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()
        return self

    def _run(self):
        i, changed = 0, time.time()
        left, right = StarField(4), StarField(4)
        deck("status", word=f"{self.who} is {self.word}" if self.who else str(self.word))
        while self.on:
          try:                                                        # v2.0.1: a draw error must NEVER freeze the animation
            cols = shutil.get_terminal_size((90, 20)).columns - 1     # every frame: the window may have been resized
            if not self.fixed and time.time() - changed > 4.0:
                self.word, changed = next_word(), time.time()
                deck("status", word=f"{self.who} is {self.word}" if self.who else str(self.word))
            head = f"{self.who} is {self.word}…" if self.who else f"{self.word}…"
            head = head[:max(8, cols - 3)]
            bits = [f"{int(time.time() - self.t0)}s"]
            if self.tokens:
                bits.append(f"↓ {self.tokens} tokens")
            if self.label:
                bits.append(self.label)
            bits.append("ctrl+c to interrupt")
            tail = " (" + " · ".join(bits) + ")"
            while len(head) + len(tail) + 11 > cols and len(bits) > 1:
                bits.pop(-2 if len(bits) > 1 else 0)
                tail = " (" + " · ".join(bits) + ")"
            if i % 9 == 0 and HUDM is not None and HUDM.HUD_ is not None and CUR_SESSION is not None:
                HUDM.HUD_.draw(CUR_SESSION)                        # keep the pinned HUD live (clock, timer, tokens)
            if THEME == "code":      # v1.4: one pulsing glyph + the -ing word + (time · tokens · how to stop)
                g = CODE_GLYPHS[(i // 2) % len(CODE_GLYPHS)]
                # v1.9.2: a moving sonar wave, the step number, and the last real action, fitted to the window width.
                # v3.2 (owner: "always have bubble pops stars waves"): a popping bubble leads the line.
                pop = POP_FRAMES[i % len(POP_FRAMES)]
                act = activity_line(i, room=cols - len(head) - len(tail) - 8)
                sys.stdout.write("\r" + col("38;5;45", pop) + col("1;38;5;39", g) + " " + shimmer(head, i) + act
                                 + GRAY(tail[:max(0, cols - len(head) - vis_len(act) - 6)]) + "\033[K")
                sys.stdout.flush()
                i += 1
                time.sleep(0.11)
                continue
            sky_l, sky_r = ((radar(i), "") if THEME == "military" else (left.step().render(), right.step().render()))
            sys.stdout.write("\r" + sky_l + " " + shimmer(head, i) + " " + sky_r
                             + DIM(tail[:max(0, cols - len(head) - 11)]) + "\033[K")
            sys.stdout.flush()
            i += 1
            time.sleep(0.11)
          except Exception:  # noqa: BLE001  — never let the spinner thread die; just keep ticking
            i += 1
            time.sleep(0.11)

    def stop(self):
        if self.on:
            self.on = False
            if self.th and self.th is not threading.current_thread():
                self.th.join(0.3)
            sys.stdout.write("\r\033[K")
            sys.stdout.flush()


# ---------------------------------------------------------------- answer rendering (light markdown, line by line)
def md_line(ln, st):
    s = ln.strip()
    if s.startswith("```"):
        st["code"] = not st["code"]
        return DEEP("┌─ " + (s[3:] or "code")) if st["code"] else DEEP("└─")
    if st["code"]:
        return DEEP("│ ") + FOAM(ln)
    m = re.match(r"(#{1,6})\s+(.*)", s)
    if m:
        return BOLD(OCEAN(m.group(2)))
    ln = re.sub(r"\*\*(.+?)\*\*", lambda m: BOLD(m.group(1)), ln)
    ln = re.sub(r"`([^`\n]+)`", lambda m: FOAM(m.group(1)), ln)
    ln = re.sub(r"^(\s*)[-*] ", lambda m: m.group(1) + OCEAN("• "), ln)
    ln = re.sub(r"^(\s*)(\d+)\. ", lambda m: m.group(1) + OCEAN(m.group(2) + ". "), ln)
    return ln


def _pending_input(wait=0.06):
    """True when more typed/pasted text is already waiting (a multi-line paste arrives as several lines at once)."""
    try:
        if os.name == "nt":
            import msvcrt
            end = time.time() + wait
            while time.time() < end:
                if msvcrt.kbhit():
                    return True
                time.sleep(0.01)
            return False
        import select
        return bool(select.select([sys.stdin], [], [], wait)[0])
    except Exception:  # noqa: BLE001
        return False


def read_message(first, more=_pending_input, read=input, limit=2000):
    """A pasted block = one message: keep reading while lines are still arriving."""
    lines = [first]
    while len(lines) < limit and more():
        try:
            lines.append(read())
        except EOFError:
            break
    return "\n".join(lines)


INPUT_HISTORY = []


def edit_key(st, key, paste_more=False, commands=()):
    """v1.9.2 line editor, one key at a time (pure: testable). st = {"buf": [chars], "pos": int, "hist": int}.
    Returns "submit", "interrupt", "eof" or None. Keys: printable, \\r, \\b, ctrl+c/z/d, esc, tab (complete /commands),
    and ("ext", code) for arrows/home/end/delete/history."""
    buf, pos = st["buf"], st["pos"]
    if key == "\r" or key == "\n":
        if paste_more:                                   # a newline inside a paste stays in the message
            buf.insert(pos, "\n")
            st["pos"] = pos + 1
            return None
        return "submit"
    if key == "\x03":
        return "interrupt"
    if key in ("\x1a", "\x04") and not buf:
        return "eof"
    if key == "\x08" or key == "\x7f":
        if pos > 0:
            del buf[pos - 1]
            st["pos"] = pos - 1
        return None
    if key == "\x1b":
        buf.clear()
        st["pos"] = 0
        return None
    if key == "\t":
        text = "".join(buf)
        if text.startswith("/") and " " not in text:
            hits = sorted(c for c in commands if c.startswith(text))
            if hits:
                common = os.path.commonprefix(hits)
                fill = (common if len(hits) > 1 else hits[0] + " ")[len(text):]
                buf.extend(fill)
                st["pos"] = len(buf)
        return None
    if isinstance(key, tuple):
        code = key[1]
        if code == "K":
            st["pos"] = max(0, pos - 1)
        elif code == "M":
            st["pos"] = min(len(buf), pos + 1)
        elif code == "G":
            st["pos"] = 0
        elif code == "O":
            st["pos"] = len(buf)
        elif code == "S" and pos < len(buf):
            del buf[pos]
        elif code in ("H", "P") and INPUT_HISTORY:
            h = st.get("hist", len(INPUT_HISTORY))
            h = max(0, h - 1) if code == "H" else min(len(INPUT_HISTORY), h + 1)
            st["hist"] = h
            buf[:] = list(INPUT_HISTORY[h]) if h < len(INPUT_HISTORY) else []
            st["pos"] = len(buf)
        return None
    if key and (key >= " " or key == "\n"):
        buf.insert(pos, key)
        st["pos"] = pos + 1
    return None


def box_view(buf, pos, inner):
    """What fits inside the box: newlines shown as ⏎, scrolled so the cursor is always visible. -> (text, cursor col)."""
    shown = "".join("⏎" if c == "\n" else c for c in buf)
    start = max(0, pos - inner + 1)
    return shown[start:start + inner], pos - start


def _box_read_windows(w):
    """Reads the line inside the drawn box, redrawing the row (with its right border) after every key: the box never opens."""
    import msvcrt
    st = {"buf": [], "pos": 0}
    cmds = [c.split(" ")[0].split("·")[0].strip() for c, _ in HELP] + ["/exit", "/help", "/clear"]
    inner = w - 5                                          # "│ > " (4) + text(inner) + "│" (1) = w, flush with the corners
    while True:
        text, cur = box_view(st["buf"], st["pos"], inner)
        sys.stdout.write("\r" + GRAY("│") + " " + BOLD(OCEAN(">")) + " " + text + " " * (inner - len(text)) + GRAY("│")
                         + "\r\033[" + str(4 + cur) + "C")
        sys.stdout.flush()
        ch = msvcrt.getwch()
        key = (ch, msvcrt.getwch()) if ch in ("\x00", "\xe0") else ch
        more = isinstance(key, str) and key == "\r" and _pending_input(0.03)
        r = edit_key(st, key, paste_more=more, commands=cmds)
        if r == "submit":
            line = "".join(st["buf"])
            if line.strip():
                INPUT_HISTORY.append(line)
            return line
        if r == "interrupt":
            raise KeyboardInterrupt
        if r == "eof":
            raise EOFError


def input_box_code(hint_right):
    """v1.4 clean input (owner: "make it look like claude code but ocean code"): a rounded box with a > prompt and a short
    hint line under it. After Enter the box is wiped and the message is echoed above as `> message`, like a transcript.
    v1.9.2 (owner: "make sure the box is closed where you type"): on Windows the row is redrawn every key, so the right
    border stays put, long lines scroll inside the box, and pastes stay one message. Tab completes /commands."""
    w = ui_width()
    left = GRAY("  ? for shortcuts · tab completes /commands · ↑ history")
    right = GRAY(hint_right)
    gap = max(2, w - vis_len(left) - vis_len(right))
    print(GRAY("╭" + "─" * (w - 2) + "╮"))
    print(GRAY("│") + " " * (w - 2) + GRAY("│"))
    print(GRAY("╰" + "─" * (w - 2) + "╯"))
    print(left + " " * gap + right if gap > 2 else left)
    sys.stdout.write("\033[3A\r" + GRAY("│") + " " + BOLD(">") + " ")
    sys.stdout.flush()
    try:
        if os.name == "nt" and os.environ.get("OCEAN_PLAIN_INPUT") != "1":
            try:
                line = _box_read_windows(w)
            except ImportError:
                line = read_message(input())
            finally:
                sys.stdout.write("\n")                     # input() ends on the next row; match it for the wipe below
        else:
            line = read_message(input())
    finally:
        sys.stdout.write("\033[2A\r\033[J")                # wipe the box: the message stays as a transcript line
        sys.stdout.flush()
    shown = line.split("\n")[0][:w - 4]
    print(GRAY("> ") + shown + (GRAY(f"  (+{line.count(chr(10))} more lines)") if "\n" in line else ""))
    return line


def input_box(status):
    """The chat bubble: type or paste anything (a multi-line paste stays one message)."""
    if not (TTY and sys.stdin.isatty()):
        return read_message(input(OCEAN("❯ ")))
    if THEME == "code":
        return input_box_code(status)
    w = ui_width()
    print(DEEP("╭─ ") + FOAM("message Ocean Blue") + DEEP(" · type or paste anything " + "─" * max(0, w - 48) + "╮"))
    print(DEEP("│") + " " * (w - 2) + DEEP("│"))
    print(DEEP("╰" + "─" * (w - 2) + "╯"))
    print(status)
    sys.stdout.write("\033[3A\r" + DEEP("│") + " " + OCEAN("❯") + " ")
    sys.stdout.flush()
    try:
        line = read_message(input())
    finally:
        sys.stdout.write("\033[1B\r\n")                 # step past the bottom line and the status line
        sys.stdout.flush()
    n = line.count("\n") + 1
    if n > 1:
        print(DIM(f"  ⎿ pasted {n} lines ({len(line):,} characters) as one message"))
    return line


TIPS = ["/speed times every brain; auto then uses the one that is really fastest right now",
        "ask it to look something up: its own browser window opens and you watch it work",
        "/council QUESTION asks every brain at once and takes the answer they agree on",
        "/proof shows the signed, tamper-evident record of what Ocean Code did this session",
        "/verify pytest -q makes Ocean Code run your tests by itself after every change", "/good after a great answer teaches Ocean Blue that answer",
        "/learn shows what Ocean Blue has learned from you", "/mode edits lets Ocean Code edit without asking (it still asks to run)",
        "ocean -c picks up where you left off", "/compact frees room in a long session", "/init writes OCEAN.md so it remembers your project",
        "/learn import my_qa.jsonl teaches Ocean Blue your own Q&A", "Ctrl+C stops an answer at once"]


# ================================================================ config
FAST_URL = ""


def default_cfg():
    return {
        "brain": "cloud",
        "temperature": 0.2,
        "browser": {"path": "", "headless": False},      # path "" = find Chrome/Edge; headless True = no window (servers)
        "brains": {
            "free": {"label": "local CPU (not in this edition)", "ctx": 4096, "max_tokens": 900, "paid": False, "host": "",
                     "candidates": [], "router_port": 0},
            "fast": {"label": "(not in this edition)", "base_url": "", "model": "", "api_key": "", "ctx": 4096, "max_tokens": 1024, "paid": True},
            "max": {"label": "(not in this edition)", "base_url": "", "model": "", "api_key": "", "ctx": 8192, "max_tokens": 1500, "paid": True},
            "cloud": {"label": "Ocean Code Cloud (champion)", "provider": "oceancloud", "base_url": "https://aioceanblue.com/api/oc/v1",
                      "api_key": "", "ctx": 8192, "max_tokens": 1024, "paid": True},
            "claude": {"label": "Claude (your own API key)", "provider": "anthropic", "model": "claude-fable-5-2", "api_key": "",
                       "ctx": 64000, "max_tokens": 32000, "effort": "high", "paid": True,
                       "price": {"in": 8.0, "out": 40.0, "cache_read": 0.20, "cache_write": 10.0}},
        },
    }


def load_cfg():
    cfg = default_cfg()
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        user = {}
    if "brains" not in user and (user.get("api_key") or user.get("base_url")):    # v0.1 config: one endpoint = "fast"
        for k in ("api_key", "base_url", "model"):
            if user.get(k):
                cfg["brains"]["fast"][k] = user[k]
    for k, v in user.items():
        if k == "brains" and isinstance(v, dict):
            for b, bv in v.items():
                cfg["brains"].setdefault(b, {}).update(bv or {})
        elif k not in ("api_key", "base_url", "model"):
            cfg[k] = v
    if not cfg["brains"]["max"].get("api_key"):
        cfg["brains"]["max"]["api_key"] = cfg["brains"]["fast"].get("api_key", "")
    if os.environ.get("OCEAN_BASE_URL"):                                            # one explicit endpoint (tests, other servers)
        cfg["brains"]["env"] = {"label": "custom endpoint", "base_url": os.environ["OCEAN_BASE_URL"].rstrip("/"),
                                "model": os.environ.get("OCEAN_MODEL", "ocean-blue"), "api_key": os.environ.get("OCEAN_API_KEY", ""),
                                "ctx": int(os.environ.get("OCEAN_CTX", "8192")), "max_tokens": 1024, "paid": False}
        cfg["brain"] = "env"
    elif os.environ.get("OCEAN_API_KEY"):
        cfg["brains"]["fast"]["api_key"] = os.environ["OCEAN_API_KEY"]
    return cfg


def save_cfg(cfg):
    os.makedirs(HOME, exist_ok=True)
    keep = {k: v for k, v in cfg.items() if k != "brains"}
    keep["brains"] = {k: v for k, v in cfg["brains"].items() if k != "env"}
    tmp = CFG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f, indent=1)
    os.replace(tmp, CFG_PATH)
    try:
        os.chmod(CFG_PATH, 0o600)
    except OSError:
        pass


def auto_verify_cmd(root):
    """v0.9: find the project's own tests, so Ocean Code checks its work by itself after every change (no /verify needed).
    Python: tests/ or test_*.py (pytest if installed, else each test file); Node: npm test when package.json has a test script."""
    try:
        names = os.listdir(root)
    except OSError:
        return ""
    py = sys.executable or "python"
    tests = sorted(n for n in names if re.match(r"test_.*\.py$|.*_test\.py$", n))
    has_dir = os.path.isdir(os.path.join(root, "tests"))
    if tests or has_dir:
        def pytest_style(p):       # v1.1: script-style tests (plain asserts) make pytest exit 5 "no tests ran" -> run them directly
            try:
                return re.search(r"^\s*(async\s+)?def test_|^class Test", open(p, encoding="utf-8", errors="replace").read(200000), re.M)
            except OSError:
                return False
        styled = has_dir or any(pytest_style(os.path.join(root, t)) for t in tests)
        if styled and importlib.util.find_spec("pytest") is not None:
            return f'"{py}" -m pytest -q -x'
        if tests:
            return " && ".join(f'"{py}" {t}' for t in tests[:6])
    if "package.json" in names:
        try:
            pkg = json.load(open(os.path.join(root, "package.json"), encoding="utf-8"))
            if (pkg.get("scripts") or {}).get("test") and "no test specified" not in pkg["scripts"]["test"]:
                return "npm test --silent"
        except (OSError, ValueError):
            pass
    return ""


def load_settings(root):
    s = {"allow": [], "deny": [], "hooks": {"pre_tool": [], "post_tool": []}, "verify": ""}
    for p in (os.path.join(HOME, "settings.json"), os.path.join(root, ".ocean", "settings.json")):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        s["allow"] += d.get("allow", [])
        s["deny"] += d.get("deny", [])
        if isinstance(d.get("verify"), str):
            s["verify"] = d["verify"].strip()
        for k in ("pre_tool", "post_tool"):
            s["hooks"][k] += (d.get("hooks") or {}).get(k, [])
    return s


# ================================================================ the free brains: SSH tunnel to research
def port_open(port, host="127.0.0.1", timeout=0.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class Tunnel:
    """Forwards local 18xxx ports to the brains on research. Reuses a tunnel another Ocean Code window already opened."""
    OFFSET = 10000

    def __init__(self, bc):
        self.bc, self.proc, self.direct = bc, None, False

    def ports(self):
        return [c["port"] for c in self.bc["candidates"]] + [self.bc["router_port"]]

    def local(self, port):
        return port if self.direct else port + self.OFFSET

    def ensure(self):
        if self.direct or port_open(self.bc["router_port"]) and port_open(self.bc["candidates"][0]["port"]):
            self.direct = True                                  # we ARE on the research server
            return True
        if all(port_open(p + self.OFFSET) for p in self.ports()):
            return True
        if self.proc and self.proc.poll() is None:
            pass
        else:
            ssh = shutil.which("ssh")
            if not ssh:
                return False
            args = [ssh, "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30", "-o", "BatchMode=yes"]
            for p in self.ports():
                args += ["-L", f"{p + self.OFFSET}:127.0.0.1:{p}"]
            args.append(self.bc.get("host", "your-server"))
            kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
            if sys.platform == "win32":
                kw["creationflags"] = 0x08000000                # CREATE_NO_WINDOW
            try:
                self.proc = subprocess.Popen(args, **kw)
            except OSError:
                return False
            atexit.register(self.close)
        for _ in range(60):
            if all(port_open(p + self.OFFSET) for p in self.ports()):
                return True
            if self.proc and self.proc.poll() is not None:
                return False
            time.sleep(0.25)
        return False

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def brains(self):
        """[{name, port, healthy, in_flight}] from the router's live view."""
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.local(self.bc['router_port'])}/brains", timeout=4) as r:
                live = json.load(r)
        except Exception:  # noqa: BLE001
            live = {}
        out = []
        for c in self.bc["candidates"]:
            v = live.get(c["name"]) or {}
            out.append({"name": c["name"], "port": c["port"], "healthy": bool(v.get("healthy", True)), "in_flight": int(v.get("in_flight", 0))})
        return out

    def pick(self):
        bs = [b for b in self.brains() if b["healthy"]]
        if not bs:
            return None
        return sorted(bs, key=lambda b: b["in_flight"])[0]


# ================================================================ model calls (OpenAI-compatible, streamed)
class ModelError(Exception):
    pass


SPEED_PATH = os.path.join(HOME, "speed.json")
SPEED_FRESH_S = 900            # a speed reading steers auto for 15 minutes, then it is measured again
SPEED_WORK = 150               # score = seconds to start + seconds to write this many tokens (one agent step)


def speed_load(fresh_only=True):
    try:
        with open(SPEED_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    now = time.time()
    return {k: v for k, v in d.items() if isinstance(v, dict) and (not fresh_only or now - float(v.get("t", 0)) < SPEED_FRESH_S)}


def speed_save(rows):
    d = speed_load(fresh_only=False)
    d.update(rows)
    try:
        os.makedirs(HOME, exist_ok=True)
        tmp = SPEED_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
        os.replace(tmp, SPEED_PATH)
    except OSError:
        pass


class StuckError(ModelError):
    """The brain took the request but no answer started in time (a stuck GPU queue, or a worker that never woke)."""


class Brains:
    def __init__(self, cfg):
        self.cfg = cfg
        self.tunnel = Tunnel(cfg["brains"]["free"]) if "free" in cfg["brains"] else None
        self.last = {}
        self.gpu_s = 0.0
        self.stuck_until = {}
        self.warm = ""
        self.active, self.last_call, self.inflight, self._kw = time.time(), 0.0, 0, None   # v0.7 keep-warm
        self.cost_usd = 0.0
        self.pool, self.lock = {}, threading.Lock()
        self.no_struct = set()                    # v1.2 endpoints that refused forced-JSON steps

    def usable(self, name):
        b = self.cfg["brains"].get(name) or {}
        if name == "free":
            return True
        return bool(b.get("base_url"))

    def ready(self, name):
        b = self.cfg["brains"].get(name) or {}
        if time.time() <= self.stuck_until.get(name, 0):
            return False
        if b.get("provider") == "anthropic":
            return bool(b.get("api_key") or os.environ.get("ANTHROPIC_API_KEY"))
        if b.get("provider") == "oceancloud":
            return bool(b.get("api_key") or os.environ.get("OCEAN_KEY"))
        return bool(b.get("base_url") and b.get("api_key"))

    def cloud_post(self, ep, path, body, timeout=330):
        """v1.5: one call to the Ocean Code gateway with the license key."""
        key = ep.get("api_key") or os.environ.get("OCEAN_KEY", "")
        req = urllib.request.Request(ep["base_url"].rstrip("/") + path, data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                              "User-Agent": "OceanCode/" + VERSION})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                detail = json.load(e).get("detail")
            except Exception:  # noqa: BLE001
                detail = ""
            raise ModelError({401: "no license key: buy Ocean Code Premium (https://buy.stripe.com/7sY8wOdf14t7bVx2JOa7E3p), "
                                   "then /key ocx_...", 403: "this license key is not active"}.get(e.code, f"Ocean Code Cloud: {detail or e.code}"))

    def resolve(self, want):
        """-> (brain key, endpoint dict, why). auto = Claude (smartest) when a key is set; otherwise the Ocean Blue brain
        that MEASURED fastest in the last 15 minutes (/speed); with no measurement, the GPU brain, then the free CPU
        brains. A brain that fails or measured dead is skipped."""
        if want == "cloud":
            if not self.ready("cloud"):
                raise ModelError("Ocean Code Cloud needs a license key: buy Premium at https://buy.stripe.com/7sY8wOdf14t7bVx2JOa7E3p, "
                                 "then type /key ocx_...")
            return "cloud", self.cfg["brains"]["cloud"], "chosen"
        if want == "auto":
            fg = self.cfg["brains"].get("freegpu")
            if fg and fg.get("base_url"):                               # v2.0.1: a free Colab/Kaggle GPU you started wins (it's free)
                return "freegpu", fg, "your free GPU"
            rt = self.cfg["brains"].get("router")
            if rt and rt.get("base_url") and rt.get("api_key"):          # v2.2: a free router you connected (Groq/Gemini/…)
                return "router", rt, "free router " + str(rt.get("provider_name") or "")
            if self.ready("claude"):
                return "claude", self.cfg["brains"]["claude"], "smartest"
            if self.ready("cloud") and not self.ready("fast"):          # a customer: the cloud is their champion brain
                return "cloud", self.cfg["brains"]["cloud"], "champion via Ocean Code Cloud"
            if self.ready("max") and self.gpu_state(self.cfg["brains"]["max"], again_s=0) == "ready":
                return "max", self.cfg["brains"]["max"], "champion is warm"          # v1.1: the champion first when it's up
            sp = speed_load()
            gpus = [n for n in ("fast", "max") if self.ready(n)]
            good = sorted((v["score"], n) for n, v in sp.items() if n in gpus + ["free"] and v.get("ok") and "score" in v)
            if good and good[0][1] != "free":
                n = good[0][1]
                return n, self.cfg["brains"][n], f"fastest right now ({sp[n].get('first_s')}s to start, {sp[n].get('tok_s')} tok/s)"
            if not good:
                for n in gpus:
                    if n not in sp:                              # never measured: try it, as before
                        return n, self.cfg["brains"][n], "fastest"
            want = "free"
        if want == "claude":
            if not self.ready("claude"):
                raise ModelError("the claude brain needs an Anthropic API key: put it in brains.claude.api_key in "
                                 f"{CFG_PATH} or set ANTHROPIC_API_KEY (get one at console.anthropic.com)")
            return "claude", self.cfg["brains"]["claude"], "chosen"
        if want == "free":
            if not (self.tunnel and self.tunnel.ensure()):
                raise ModelError("can't reach the free brains (ssh your-server failed). Try /brain fast")
            p = self.tunnel.pick()
            if not p:
                raise ModelError("no free brain is healthy right now. Try /brain fast")
            best = (speed_load().get("free") or {}).get("name")
            if best:                                             # the CPU brain that measured fastest, if it is still up
                p = next((b for b in self.tunnel.brains() if b["healthy"] and b["name"] == best), p)
            return self._free(p, "chosen")
        b = self.cfg["brains"].get(want)
        if not b:
            raise ModelError(f"no brain called {want!r}")
        if not b.get("base_url"):
            raise ModelError(f"the {want} brain has no endpoint yet ({b.get('label')}). Set brains.{want}.base_url in {CFG_PATH}")
        return want, b, "chosen"

    def gpu_state(self, ep, timeout=4, again_s=2.5):
        """RunPod endpoints only, and free to ask (no job is sent): "ready" (a worker is idle or working), "cold" (no
        worker up: the next request wakes one), "jammed" (a worker is up, jobs wait, none is being worked on; seen twice,
        a few seconds apart) or "" (not RunPod / can't tell)."""
        m = re.match(r"(https://api\.runpod\.ai/v2/[A-Za-z0-9_-]+)(?:/|$)", str(ep.get("base_url") or ""))
        if not m or not ep.get("api_key"):
            return ""

        def read():
            req = urllib.request.Request(m.group(1) + "/health", headers={"Authorization": "Bearer " + ep["api_key"],
                                                                         "User-Agent": "OceanCode/" + VERSION})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.load(r)
            j, w = d.get("jobs") or {}, d.get("workers") or {}
            q, prog = int(j.get("inQueue") or 0), int(j.get("inProgress") or 0)
            idle, run = int(w.get("idle") or 0) + int(w.get("ready") or 0), int(w.get("running") or 0)
            if q > 0 and prog == 0 and run > 0:
                return "jammed"
            return "ready" if (idle or prog or run) else "cold"
        try:
            st = read()
            if st == "jammed":
                time.sleep(again_s)
                st = read()
            return st
        except Exception:  # noqa: BLE001
            return ""

    def _time_one(self, ep, limit_s):
        """One tiny real request. -> {ok, first_s, tok_s, score} or {ok: False, why}."""
        t0, seen = time.time(), {"first": None, "n": 0}

        def on_text(chunk):
            if seen["first"] is None:
                seen["first"] = time.time() - t0
            seen["n"] += max(1, len(chunk) // 4)
        try:
            self.chat(dict(ep, max_tokens=24, first_byte_s=limit_s, retry_s=limit_s),
                      [{"role": "user", "content": "Count from 1 to 20, numbers only."}], on_text=on_text)
        except ModelError as e:
            return {"ok": False, "why": str(e)[:160], "t": time.time()}
        if seen["first"] is None:
            return {"ok": False, "why": "it answered with nothing", "t": time.time()}
        total = time.time() - t0
        tok_s = round(seen["n"] / max(total - seen["first"], 0.05), 1) if seen["n"] > 1 else 0.5
        first = round(seen["first"], 1)
        return {"ok": True, "first_s": first, "tok_s": tok_s, "score": round(first + SPEED_WORK / max(tok_s, 0.05), 1), "t": time.time()}

    def speedtest(self, limit_s=60):
        """Times every brain that could answer, all at once. Saved to ~/.ocean/speed.json; auto reads it for 15 minutes.
        A RunPod brain whose queue is jammed is NOT sent a job (it would only wait, and wake a paid worker for nothing)."""
        jobs, out = {}, {}
        for n in ("fast", "max"):
            b = self.cfg["brains"].get(n) or {}
            if not (b.get("base_url") and b.get("api_key")):
                continue
            if self.gpu_state(b) == "jammed":
                out[n] = {"ok": False, "why": "its GPU queue is jammed: a worker is up but takes no jobs (no request sent)", "t": time.time()}
            else:
                jobs[n] = b
        if self.tunnel and self.tunnel.ensure():
            for p in self.tunnel.brains():
                if p["healthy"]:
                    jobs["free:" + p["name"]] = self._free(p, "speed")[1]
        ths = []
        for n, ep in jobs.items():
            th = threading.Thread(target=lambda n=n, ep=ep: out.__setitem__(n, self._time_one(ep, limit_s)), daemon=True)
            th.start()
            ths.append(th)
        end = time.time() + limit_s + 15
        for th in ths:
            th.join(max(0.1, end - time.time()))
        for n in jobs:
            out.setdefault(n, {"ok": False, "why": f"no answer in {int(limit_s)}s", "t": time.time()})
        frees = sorted((v["score"], n) for n, v in out.items() if n.startswith("free:") and v.get("ok"))
        if frees:
            out["free"] = dict(out[frees[0][1]], name=frees[0][1][5:])
        elif any(n.startswith("free:") for n in out):
            out["free"] = {"ok": False, "why": "no CPU brain answered in time", "t": time.time()}
        for n, v in out.items():
            if n in ("fast", "max") and not v.get("ok"):
                self.stuck_until[n] = time.time() + 600
        speed_save(out)
        return out

    def _free(self, p, why):
        bc = dict(self.cfg["brains"]["free"])
        bc.update(base_url=f"http://127.0.0.1:{self.tunnel.local(p['port'])}/v1", model="ocean-blue", api_key="",
                  label=f"{p['name']} · CPU · free")
        return "free", bc, why

    # ---------- HTTP with kept-alive connections (no new TLS handshake on every step)
    def _post(self, url, body, headers, timeout):
        u = urllib.parse.urlsplit(url)
        key = (u.scheme, u.hostname, u.port)
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        for attempt in (0, 1):
            with self.lock:
                conns = self.pool.setdefault(key, [])
                c = conns.pop() if conns else None
            fresh = c is None
            if fresh:
                cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
                c = cls(u.hostname, u.port, timeout=timeout)
            else:
                c.timeout = timeout
                if c.sock:
                    c.sock.settimeout(timeout)
            try:
                c.request("POST", path, body=body, headers=headers)
                return c, key, c.getresponse()
            except (http.client.RemoteDisconnected, http.client.CannotSendRequest, http.client.BadStatusLine,
                    BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                c.close()
                if fresh or attempt:
                    raise
        raise ModelError("could not connect")

    def _release(self, c, key, r, clean):
        if clean and not r.will_close and r.isclosed():
            with self.lock:
                self.pool.setdefault(key, []).append(c)
        else:
            c.close()

    # ---------- Claude, through Anthropic's official SDK
    def _chat_anthropic(self, ep, messages, on_text=None, stop=None):
        try:
            import anthropic
        except ImportError:
            raise ModelError("the claude brain needs Anthropic's library: python -m pip install anthropic")
        client = anthropic.Anthropic(api_key=ep.get("api_key") or None, max_retries=2, timeout=900)
        system = [m["content"] for m in messages if m["role"] == "system"]
        sys_text = "\n\n".join(system).replace("powered by Ocean Blue", f"running on Claude ({ep.get('label', 'Claude')})")
        convo = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] in ("user", "assistant") and m["content"]]
        while convo and convo[0]["role"] != "user":
            convo.pop(0)
        if convo and convo[-1]["role"] == "assistant":          # no prefill on current Claude models
            convo.append({"role": "user", "content": "Continue."})
        kw = dict(model=ep.get("model", "claude-fable-5-2"), max_tokens=int(ep.get("max_tokens", 32000)),
                  system=[{"type": "text", "text": sys_text, "cache_control": {"type": "ephemeral"}}],
                  messages=convo, cache_control={"type": "ephemeral"},            # caches the growing history between steps
                  output_config={"effort": ep.get("effort", "high")},
                  betas=["server-side-fallback-2026-07-01"], fallbacks="default")  # a refused request is retried on a fallback model
        parts = []
        try:
            with client.beta.messages.stream(**kw) as st:
                for piece in st.text_stream:
                    if stop and stop.is_set():
                        break
                    parts.append(piece)
                    if on_text:
                        on_text(piece)
                final = None if (stop and stop.is_set()) else st.get_final_message()
        except anthropic.AuthenticationError:
            raise ModelError("Anthropic refused the API key (401). Check brains.claude.api_key / ANTHROPIC_API_KEY")
        except anthropic.PermissionDeniedError as e:
            raise ModelError(f"this API key can't use {kw['model']} (403): {getattr(e, 'message', e)}")
        except anthropic.RateLimitError:
            raise ModelError("Anthropic rate limit hit (429); try again in a minute")
        except anthropic.BadRequestError as e:
            msg = str(getattr(e, "message", e))
            if "credit" in msg.lower():
                raise ModelError("the Anthropic account is out of credit: add credit at console.anthropic.com (Billing)")
            raise ModelError(f"Anthropic said the request was bad (400): {msg[:300]}")
        except anthropic.APIStatusError as e:
            raise ModelError(f"Anthropic error {e.status_code}: {str(getattr(e, 'message', e))[:300]}")
        except anthropic.APIConnectionError:
            raise ModelError("can't reach api.anthropic.com (network)")
        text = "".join(parts)
        usage, model = {}, kw["model"]
        if final is not None:
            model = getattr(final, "model", model) or model
            u = final.usage
            usage = {"prompt_tokens": (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
                     + (getattr(u, "cache_creation_input_tokens", 0) or 0), "completion_tokens": u.output_tokens or 0}
            p = ep.get("price") or {}
            self.cost_usd += ((u.input_tokens or 0) * p.get("in", 0) + (u.output_tokens or 0) * p.get("out", 0)
                              + (getattr(u, "cache_read_input_tokens", 0) or 0) * p.get("cache_read", 0)
                              + (getattr(u, "cache_creation_input_tokens", 0) or 0) * p.get("cache_write", 0)) / 1e6
            if final.stop_reason == "refusal":
                d = getattr(final, "stop_details", None)
                note = f"\n\n(Claude declined this request{': ' + d.category if d is not None and getattr(d, 'category', None) else ''}.)"
                text += note
                if on_text:
                    on_text(note)
        return text, usage, model

    def chat(self, ep, messages, on_text=None, on_wait=None, stop=None, extra=None):
        """Every model call goes through here: counts calls in flight so keep_warm never pings during a real answer."""
        self.inflight = getattr(self, "inflight", 0) + 1
        self.last_call = time.time()
        try:
            return (self._chat(ep, messages, on_text, on_wait, stop, extra) if extra
                    else self._chat(ep, messages, on_text, on_wait, stop))
        finally:
            self.inflight -= 1
            self.last_call = time.time()

    STRUCT_NOTE = ""

    def chat_step(self, ep, messages, on_text=None, on_wait=None, stop=None):
        """v1.2: an AGENT STEP. On OpenAI-style endpoints (RunPod vLLM, llama.cpp) the server is made to produce a JSON
        tool call that matches the tool schema, so a broken call cannot happen (Blue-5 looped on `list_dir C:\\path` on 12-07).
        The JSON is turned back into Ocean Code's normal reply shape. Falls back by itself if a server can't do it."""
        if ep.get("provider") == "oceancloud":          # v1.5: the gateway does all of this server-side
            self.inflight += 1
            try:
                ban = sorted(getattr(self, "ban_once", set()) or [])
                self.ban_once = set()
                d = self.cloud_post(ep, "/step", {"messages": messages, "tools": sorted(TOOLS), "ban": ban,
                                                  "max_tokens": ep.get("max_tokens", 1024)})
            finally:
                self.inflight -= 1
                self.last_call = time.time()
            text = d.get("text") or ""
            self.last = {"label": "Ocean Code Cloud · " + str(d.get("brain") or "")}
            if on_text and text:
                on_text(text)
            return text, d.get("usage") or {}, "cloud:" + str(d.get("brain") or "")
        if ep.get("provider") == "anthropic" or not ep.get("structured", self.cfg.get("structured", True)) \
                or (ep.get("label") or "") in self.no_struct:
            return self.chat(ep, messages, on_text, on_wait, stop)
        # Discipline the schema itself (12-08 live: Blue-5 picked "final" at once and claimed a fix it never made):
        # for a task, "final" is not offered until a tool has run; after an edit, not until a command has run since.
        last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"
                         and not str(m.get("content", "")).startswith("TOOL RESULT")), default=0)
        task_text = str(messages[last_user].get("content", "")) if messages else ""
        later = [str(m.get("content", "")) for m in messages[last_user + 1:]]
        results = [c for c in later if c.startswith("TOOL RESULT")]
        calls = re.findall(r'"tool":\s*"(\w+)"', " ".join(str(m.get("content", "")) for m in messages[last_user + 1:]
                                                       if m.get("role") == "assistant"))
        edited = any(c in ("write_file", "edit_file", "multi_edit") for c in calls)
        ran_after = edited and any(c == "bash" for c in calls[max(i for i, c in enumerate(calls) if c in ("write_file", "edit_file", "multi_edit")):])
        is_task = bool(Session.ACTION.search(task_text))
        allow_final = not is_task or (bool(results) and (not edited or ran_after))
        try:
            import tool_schema  # one variant per tool with its required arguments; keys sort reason < tool < tool_args
        except ImportError:     # the customer build ships without it (the gateway does this server-side)
            return self.chat(ep, messages, on_text, on_wait, stop)
        ban = getattr(self, "ban_once", set()) or set()
        self.ban_once = set()                                    # a repeated tool is off the menu for ONE step only
        schema = tool_schema.step_schema([t for t in TOOLS if t not in ban] or list(TOOLS), allow_final)
        msgs = [dict(m) for m in messages]
        if msgs and msgs[0].get("role") == "system":
            msgs[0]["content"] = msgs[0]["content"] + self.STRUCT_NOTE
        try:
            raw, usage, brain = self.chat(ep, msgs, None, on_wait, stop,
                                          extra={"response_format": {"type": "json_schema", "json_schema": {"name": "step", "schema": schema}}})
        except ModelError as e:
            if "response_format" in str(e) or "json_schema" in str(e) or "HTTP 400" in str(e):
                self.no_struct.add(ep.get("label") or "")
                return self.chat(ep, messages, on_text, on_wait, stop)
            raise
        text = self.struct_to_text(raw)
        if on_text and text:
            on_text(text)
        return text, usage, brain

    @staticmethod
    def struct_to_text(raw):
        try:
            d = json.loads(raw)
        except (ValueError, TypeError):
            return raw or ""
        if not isinstance(d, dict):
            return raw
        tool = d.get("tool")
        thought = str(d.get("reason") or d.get("thought") or "").strip()
        if not tool or tool == "final":
            return str(d.get("tool_answer") or d.get("answer") or thought or "").strip()
        args = d.get("tool_args") if d.get("tool_args") is not None else (d.get("args") or {})
        return (thought + "\n\n" if thought else "") + "```tool\n" + json.dumps({"tool": tool, "args": args}) + "\n```"

    def _chat(self, ep, messages, on_text=None, on_wait=None, stop=None, extra=None):
        if ep.get("provider") == "anthropic":
            return self._chat_anthropic(ep, messages, on_text, stop)
        if ep.get("provider") == "oceancloud":            # v1.5 plain completions (summaries, council) through the gateway
            d = self.cloud_post(ep, "/chat", {"messages": messages, "max_tokens": ep.get("max_tokens", 600)})
            if on_text and d.get("text"):
                on_text(d["text"])
            return d.get("text") or "", d.get("usage") or {}, "cloud:" + str(d.get("brain") or "")
        """Streams one completion. on_text(chunk) gets text as it arrives. Retries while a GPU worker wakes up;
        raises StuckError when no answer starts within first_byte_s (GPU 240 s, CPU 900 s)."""
        body = {"model": ep.get("model", "ocean-blue"), "messages": messages, "temperature": self.cfg.get("temperature", 0.2),
                "max_tokens": ep.get("max_tokens", 1024), "stream": True, "stream_options": {"include_usage": True}}
        body.update(ep.get("body_extra") or {})          # v2.6: per-brain params, e.g. NVIDIA thinking off for speed
        body.update(extra or {})
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "Connection": "keep-alive",
                   "User-Agent": "OceanCode/" + VERSION}
        if ep.get("api_key"):
            headers["Authorization"] = "Bearer " + ep["api_key"]
        url = ep["base_url"].rstrip("/") + "/chat/completions"
        first_byte = float(ep.get("first_byte_s") or (90 if ep.get("paid") else 180))   # v2.0.1: fail loud and fast, don't hang blank
        delay, t0, streamed = 3, time.time(), True
        while True:
            try:
                c, key, r = self._post(url, json.dumps(body).encode(), headers, first_byte)
            except TimeoutError:
                raise StuckError(f"no answer from {ep.get('label', 'the brain')} in {int(first_byte)}s "
                                 + ("(the GPU never woke — it is cold, or the RunPod balance is too low to start a worker). "
                                    "Top up RunPod, or /brain free / /gpu <url> to use a free GPU." if ep.get("paid") else
                                    "(the server is overloaded or the brain is busy with other work)"))
            except (OSError, http.client.HTTPException) as e:
                retry, err = True, repr(e)
            else:
                if r.status >= 400:
                    detail = r.read().decode(errors="replace")[:300]
                    c.close()
                    if r.status in (401, 403):
                        raise ModelError(f"the endpoint refused the key (HTTP {r.status}). Put it in {CFG_PATH}")
                    if r.status == 404:
                        raise ModelError(f"no such endpoint/model (HTTP 404): {detail}")
                    if r.status == 400 and "context" in detail.lower():
                        raise ModelError("the conversation is too long for this brain: /compact or /clear")
                    if r.status == 400 and "stream_options" in body:          # an older server: drop the usage request first
                        body.pop("stream_options")
                        continue
                    if r.status == 400 and streamed and "stream" in detail.lower():
                        body["stream"], streamed = False, False
                        continue
                    retry, err = r.status in (408, 425, 429, 500, 502, 503, 504), f"HTTP {r.status}: {detail}"
                else:
                    clean = False
                    try:
                        out = self._read(r, on_text, stop)
                        clean = not (stop and stop.is_set())
                        return out
                    except TimeoutError:
                        raise StuckError("the answer stopped half way (no data for a long time)")
                    finally:
                        self._release(c, key, r, clean)
            if not retry or time.time() - t0 > float(ep.get("retry_s", 480)):     # how long to keep knocking while a GPU wakes
                raise ModelError(err)
            if on_wait:
                on_wait(int(time.time() - t0), err)
            time.sleep(delay)
            delay = min(delay * 2, 30)

    @staticmethod
    def _read(r, on_text, stop):
        brain = r.getheader("X-Ocean-Blue-Brain", "") or ""
        if "event-stream" not in (r.getheader("Content-Type", "") or ""):      # a server that ignores stream=true
            d = json.loads(r.read() or b"{}")
            ch0 = (d.get("choices") or [{}])[0]
            msg = ch0.get("message") or {}
            text = msg.get("content") or msg.get("reasoning_content") or ""
            if on_text and text:
                on_text(text)
            u = d.get("usage") or {}
            if ch0.get("finish_reason"):
                u["finish_reason"] = ch0["finish_reason"]
            return text, u, brain
        parts, usage = [], {}
        while True:
            raw = r.readline()
            if not raw:
                break
            if stop and stop.is_set():
                break
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                r.read()                                    # drain the end of the stream so the connection can be reused
                break
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if ev.get("usage"):
                usage = ev["usage"]
            ch = (ev.get("choices") or [{}])[0]
            if ch.get("finish_reason"):
                usage["finish_reason"] = ch["finish_reason"]     # v3.9: 'length' = the model was cut off at max_tokens
            piece = (ch.get("delta") or {}).get("content") or (ch.get("message") or {}).get("content") or ""
            if piece:
                parts.append(piece)
                if on_text:
                    on_text(piece)
        return "".join(parts), usage, brain

    def prewarm(self):
        """Wake the GPU brain in the background while you type, so the first answer doesn't wait for a cold start."""
        b = self.cfg["brains"].get("fast") or {}
        if not self.cfg.get("prewarm", True) or not self.ready("fast"):
            return

        def go():
            self.warm = "waking"
            if self.gpu_state(b) == "jammed":                    # a worker is up but takes no jobs: do not add one
                self.warm = "jammed"
                self.stuck_until["fast"] = time.time() + 600
                return
            t = time.time()
            try:
                self.chat(dict(b, max_tokens=1, first_byte_s=300), [{"role": "user", "content": "hi"}])
                self.warm = "warm"
            except ModelError as e:
                self.warm = "cold"
                if isinstance(e, StuckError):                    # it never woke: auto goes straight to another brain
                    self.stuck_until["fast"] = time.time() + 600
            self.gpu_s += time.time() - t
        threading.Thread(target=go, daemon=True).start()
        self.keep_warm()

    def touch(self):
        """The person did something (sent a message, got an answer): keep the GPU warm for keep_warm_s more seconds."""
        self.active = time.time()

    def keep_warm(self):
        """v0.7 (owner 12-08: "make it work super quick"). Measured: a warm Blue-5 worker starts answering in 0.7 s, but the
        endpoint stops a worker 10 s after its last job and a restart takes ~46 s. So while you are chatting (activity in the
        last keep_warm_s, default 300 s) a 1-token ping every keep_warm_every (8 s) keeps the worker up. After that it stops
        and RunPod stops billing 10 s later. GPU time is billed while warm. Off: /warm off or "keep_warm_s": 0."""
        if getattr(self, "_kw", None) or not self.ready("fast"):
            return
        self.active = getattr(self, "active", time.time())
        self.last_call = getattr(self, "last_call", 0.0)
        b = self.cfg["brains"].get("fast") or {}

        def loop():
            while True:
                every = float(self.cfg.get("keep_warm_every", 8))
                time.sleep(max(3.0, every))
                span = float(self.cfg.get("keep_warm_s", 300))
                if (span <= 0 or time.time() - self.active > span or getattr(self, "inflight", 0) > 0
                        or time.time() - self.last_call < every):
                    continue
                if time.time() < self.stuck_until.get("fast", 0):
                    continue
                t = time.time()
                try:
                    self.chat(dict(b, max_tokens=1, first_byte_s=120, retry_s=120), [{"role": "user", "content": "."}])
                    self.warm = "warm"
                except Exception:  # noqa: BLE001
                    self.warm = "cold"
                self.gpu_s += time.time() - t
        self._kw = threading.Thread(target=loop, daemon=True)
        self._kw.start()


# ================================================================ tools
SAFE = {"read_file", "list_dir", "glob", "grep", "read_skill", "todo", "web_fetch", "task"}
# v0.9: even with "approve everything", these always ask first (they can wipe data or the machine)
DANGER_RE = re.compile(r"(?ix)(\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)[a-z]*\s+(/|~|\$HOME|\*|[a-z]:\\?)(\s|$)|\brmdir\s+/s\b.*\b[a-z]:\\?\s*$|"
                       r"\bdel\s+/[a-z\s/]*\s+[a-z]:\\|\bformat\s+[a-z]:|\bmkfs(\.\w+)?\b|\bdd\s+if=.*\bof=/dev/|"
                       r"\b(shutdown|reboot|poweroff|halt)\b|Remove-Item\b.*-Recurse.*\b[a-z]:\\\s*$|"
                       r"\bgit\s+push\b.*(--force|-f\b)|\bgit\s+reset\s+--hard\b|\bgit\s+clean\s+-[a-z]*f|:\(\)\s*\{\s*:\|:&\s*\};:|"
                       # v1.2 (12-08 live: Blue-5 ran `sudo apt-get install` by itself in --yes mode): system-level changes
                       r"\bsudo\b|\b(apt|apt-get|yum|dnf|pacman|zypper|apk|snap|brew|choco|winget|scoop)\s+(install|remove|purge|upgrade|"
                       r"dist-upgrade|uninstall|update)\b|\bsystemctl\s+(stop|disable|mask|restart|kill)\b|\bkill(all)?\s+-9\b|"
                       r"\b(curl|wget|iwr|Invoke-WebRequest)\b[^|\n]*\|\s*(sudo\s+)?(sh|bash|zsh|iex|python3?)\b|"
                       r"\bchmod\s+-R\b|\bchown\s+-R\b|\bcrontab\s+-r\b|\b(useradd|userdel|passwd|visudo)\b|"
                       r"\breg\s+(add|delete)\b|\bSet-ExecutionPolicy\b|\bnetsh\b|\biptables\b|\bufw\s+(disable|reset|delete)\b)")


def py3_fix(command):
    """v1.2: Linux boxes often have python3 but no `python` (12-08 live: exit 127, then Blue-5 tried to install Python)."""
    if sys.platform == "win32" or shutil.which("python") or not shutil.which("python3"):
        return command
    return re.sub(r"(^|[;&|(]\s*|\s&&\s*)python(\s)", r"\1python3\2", command)
EDITS = {"write_file", "edit_file"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", "dist", "build", ".ocean"}


def _p(root, path):
    return os.path.realpath(os.path.join(root, os.path.expanduser(str(path))))


def t_read_file(root, a, s=None):
    p = _p(root, a["path"])
    with open(p, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    off = max(1, int(a.get("offset") or 1))
    lim = int(a.get("limit") or 250)
    chunk = lines[off - 1:off - 1 + lim]
    out = "\n".join(f"{i:>5}  {ln[:400]}" for i, ln in enumerate(chunk, off))
    more = f"\n... ({len(lines) - (off - 1 + lim)} more lines; use offset)" if len(lines) > off - 1 + lim else ""
    return f"{a['path']} ({len(lines)} lines)\n{out}{more}"


def t_list_dir(root, a, s=None):
    p = _p(root, a.get("path") or ".")
    rows = []
    for n in sorted(os.listdir(p))[:300]:
        q = os.path.join(p, n)
        rows.append(n + ("/" if os.path.isdir(q) else f"  ({os.path.getsize(q)} B)"))
    return "\n".join(rows) or "(empty)"


def _walk(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            yield os.path.join(d, f)


def t_glob(root, a, s=None):
    pat = a["pattern"]
    hits = [os.path.relpath(p, root) for p in _walk(root)
            if fnmatch.fnmatch(os.path.relpath(p, root).replace(os.sep, "/"), pat) or fnmatch.fnmatch(os.path.basename(p), pat)]
    return "\n".join(sorted(hits)[:200]) or "(no files)"


def t_grep(root, a, s=None):
    rx = re.compile(a["pattern"])
    base = _p(root, a.get("path") or ".")
    g = a.get("glob")
    files = [base] if os.path.isfile(base) else _walk(base)
    out = []
    for p in files:
        if g and not fnmatch.fnmatch(os.path.basename(p), g):
            continue
        try:
            with open(p, encoding="utf-8", errors="strict") as f:
                for i, ln in enumerate(f, 1):
                    if rx.search(ln):
                        out.append(f"{os.path.relpath(p, root)}:{i}: {ln.rstrip()[:200]}")
                        if len(out) >= 150:
                            return "\n".join(out) + "\n... (150 hits, narrow the search)"
        except (UnicodeDecodeError, OSError):
            continue
    return "\n".join(out) or "(no matches)"


def unescape(s):
    return s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')


CODE_FLAT = re.compile(r"[)\w'\"\]:]  (?:import|from|def|class|return|if|elif|else|for|while|with|try|except|finally|print|raise|yield|async|await)\b")
FLAT_STEER = ("ERROR: that content arrived as ONE LINE — the newlines were lost (statements are separated by spaces). "
              "I did NOT write it, so the file is not corrupted. Write it again with REAL line breaks: one statement per "
              "line and proper indentation. If the file is long, write it in SMALL pieces (a few functions at a time) "
              "rather than one giant block.")


def flattened_code(path, content):
    """v3.8: catch the failure where a code file comes through as one line (newlines collapsed to spaces), which produced
    corrupt one-line files and token-burning retry loops on 12-09. True = refuse to write it."""
    if content.count("\n") >= 3 or len(content) < 200:
        return False
    ext = os.path.splitext(str(path))[1].lower()
    codey = ext in (".py", ".js", ".ts", ".tsx", ".jsx", ".sh", ".go", ".rs", ".java", ".rb", ".c", ".cpp", ".html", ".css") \
        or "import " in content or "def " in content or "function " in content
    return codey and len(CODE_FLAT.findall(content)) >= 2


def t_write_file(root, a, s=None):
    p = _p(root, a["path"])
    content = a["content"]
    if "\\n" in content and "\n" not in content:                  # double-escaped by the model: one long line of \n
        content = unescape(content)
    if flattened_code(a["path"], content):                        # v3.8: never write a one-line (newline-stripped) code file
        return FLAT_STEER
    append = bool(a.get("append"))                                # v3.9: build big files in parts without rewriting
    if not append and (len(content) > 6000 or content.count("\n") > 130):   # v4.0: oversized single writes truncate -> loop
        return ("ERROR: that file is too large to write in one call — it would get cut off at the output limit and corrupt "
                "(this is what caused the earlier loops). Write it in PARTS: write_file the first ~100 lines now, then "
                "write_file with \"append\": true for each remaining chunk. Run it at the end to prove it works.")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "a" if append else "w", encoding="utf-8", newline="") as f:
        f.write(content)
    total = len(open(p, encoding="utf-8", errors="replace").read().splitlines())
    return f"{'appended to' if append else 'wrote'} {a['path']} ({'+' if append else ''}{len(content.splitlines())} lines, {total} total)"


def trim_overlap(new, after):
    """12-08 live: Blue-5's replacement also contained the lines that FOLLOW the replaced text, so they appeared twice.
    Drop trailing lines of `new` that repeat the next lines already in the file."""
    nl = new.split("\n")
    nxt = [ln.strip() for ln in after.split("\n") if ln.strip()]
    for k in range(min(len(nl), len(nxt)), 0, -1):
        tail = [ln.strip() for ln in nl[-k:] if ln.strip()]
        if tail and tail == nxt[:len(tail)]:
            keep = nl[:-k]
            while keep and not keep[-1].strip():
                keep.pop()
            return "\n".join(keep)
    return new


def t_edit_file(root, a, s=None):
    p = _p(root, a["path"])
    with open(p, encoding="utf-8", newline="") as f:
        txt = f.read()
    old, new = a["old"], a["new"]
    if flattened_code(a["path"], new):                            # v3.8: don't apply an edit whose new text lost its newlines
        return FLAT_STEER
    # v1.7 (acceptance job 1, 12-08): Blue-5 put the WHOLE file into `new` with a small `old`, so the file ended up twice.
    # Refuse an edit whose new lines mostly already exist elsewhere in the file; whole-file rewrites go through write_file.
    lines_new = [ln.strip() for ln in new.splitlines() if len(ln.strip()) > 3]
    if len(lines_new) >= 4 and old.strip() in txt:
        i = txt.find(old.strip())
        outside = set(ln.strip() for ln in (txt[:i] + txt[i + len(old.strip()):]).splitlines() if len(ln.strip()) > 3)
        dup = [ln for ln in lines_new if ln in outside]
        if len(dup) >= max(4, int(0.6 * len(lines_new))):
            return ("ERROR: your new text repeats " + str(len(dup)) + " lines that are already in the file outside the part you "
                    "are replacing, so the file would contain them twice. To rewrite the whole file use write_file with the "
                    "complete new content; to change one part, put only that part in old and its replacement in new.")
    n = txt.count(old)
    if n == 0 and "\\n" in old and "\n" not in old:              # small models double-escape: a literal \n for a line break
        old, new = unescape(old), unescape(new)
        n = txt.count(old)
    if n == 0 and "\r\n" in txt and "\r\n" not in old:            # the file uses Windows line endings
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        n = txt.count(old)
    if n == 0 and old.strip():
        # v1.2 (12-08 live): Blue-5 copies "def mean(xs):\n    return ..." as "def mean(xs): return ...". Match the same
        # tokens with any whitespace between them; use it only when exactly ONE place matches (never a guess).
        toks = [re.escape(t) for t in re.split(r"\s+", old.strip()) if t]
        hits = list(re.finditer(r"\s*".join(toks), txt))
        if len(hits) == 1:
            h = hits[0]
            body = trim_overlap(new.replace("\r\n", "\n").strip("\n"), txt[h.end():].replace("\r\n", "\n"))
            if "\r\n" in txt:                                      # keep the file's own line endings
                body = body.replace("\n", "\r\n")
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(txt[:h.start()] + body + txt[h.end():])
            return f"edited {a['path']} (matched ignoring whitespace differences)"
        if len(hits) > 1:
            return f"ERROR: old text matches {len(hits)} places when whitespace is ignored. Include more surrounding lines."
    if n == 0:
        lines = [ln for ln in old.strip().splitlines() if ln.strip()]
        near = ""
        if lines:
            key = lines[0].strip()[:40]
            for i, ln in enumerate(txt.splitlines(), 1):
                if key and key.split()[0] in ln:
                    near = f" The closest line is {i}: {ln.strip()[:120]!r}."
                    break
        return "ERROR: old text not found. Read the file again and copy the text exactly (whitespace too)." + near
    if n > 1 and not a.get("all"):
        return f"ERROR: old text appears {n} times. Include more surrounding lines so it is unique, or pass \"all\": true."
    if not a.get("all"):
        i = txt.find(old)
        if new.strip():
            crlf = "\r\n" in new
            new = trim_overlap(new.replace("\r\n", "\n"), txt[i + len(old):].replace("\r\n", "\n"))
            new = new.replace("\n", "\r\n") if crlf else new
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(txt.replace(old, new) if a.get("all") else txt.replace(old, new, 1))
    return f"edited {a['path']}" + (f" ({n} places)" if a.get("all") else "")


def grep_fix(command):
    """v3.0 (12-08: the 550B wrote `grep 'a|b|c'` without -E, so it matched nothing and looked like 'no results').
    Add -E to a grep whose pattern uses alternation `|` but has no -E/-P/-F flag. Leaves everything else alone."""
    def fix(m):
        g = m.group(0)
        if re.search(r"\s-[a-zA-Z]*[EPF]", g) or "|" not in g:
            return g
        return g.replace("grep ", "grep -E ", 1)
    # only touch simple `grep ...` invocations (start of command or after a pipe/;/&&)
    return re.sub(r"(?:(?<=^)|(?<=[|;&]\s))grep (?:-[a-zA-Z]+ )*['\"][^'\"]*\|[^'\"]*['\"]", fix, command)


def shell_cmd():
    if sys.platform == "win32":
        for c in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if os.path.exists(c):
                return [c, "-c"], "bash (Git Bash)"
        return ["powershell", "-NoProfile", "-Command"], "PowerShell"
    sh = os.environ.get("SHELL") or ""
    if not os.path.exists(sh):
        sh = shutil.which("bash") or shutil.which("sh") or "/bin/sh"
    return [sh, "-c"], os.path.basename(sh)


def t_bash(root, a, s=None):
    cmd, name = shell_cmd()
    command = win_paths(a["command"]) if "bash" in str(name).lower() or "sh" == str(name) else a["command"]
    command = py3_fix(command)
    command = grep_fix(command)
    try:
        r = subprocess.run(cmd + [command], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=int(a.get("timeout") or 120))
        out = ((r.stdout or "") + ("\n[stderr]\n" + r.stderr if (r.stderr or "").strip() else "")).strip()
        return f"exit {r.returncode}\n{out}" if out else f"exit {r.returncode} (no output)"
    except subprocess.TimeoutExpired:
        return "ERROR: timed out"


def t_web_fetch(root, a, s=None):
    url = str(a["url"])
    if not re.match(r"^https?://", url):
        return "ERROR: only http(s) URLs"
    req = urllib.request.Request(url, headers={"User-Agent": "OceanCode/" + VERSION})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(600000).decode("utf-8", "replace")
    txt = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
    txt = html.unescape(re.sub(r"<[^>]+>", " ", txt))
    return url + "\n" + re.sub(r"\s+", " ", txt).strip()[:6000]


# ================================================================ the agent's own browser (a real window you can watch)
BROWSER_DIR = os.path.join(HOME, "browser")
BROWSER_SAFE = {"open", "read", "screenshot", "back"}         # looking; click and type ask first (they can submit things)


def find_browser(cfg=None):
    p = ((cfg or {}).get("browser") or {}).get("path") or os.environ.get("OCEAN_BROWSER") or ""
    if p:
        return p if os.path.isfile(p) else shutil.which(p)
    if sys.platform == "win32":
        roots = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for sub in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                    r"BraveSoftware\Brave-Browser\Application\brave.exe"):
            for r in roots:
                if r and os.path.isfile(os.path.join(r, sub)):
                    return os.path.join(r, sub)
    elif sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser"):
            c = f"/Applications/{app}.app/Contents/MacOS/{app}"
            if os.path.isfile(c):
                return c
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "msedge", "brave-browser"):
        if shutil.which(n):
            return shutil.which(n)
    return None


class WS:
    """The small part of WebSocket the browser's control port needs (text messages, client side). Standard library only."""

    def __init__(self, url, timeout=20):
        u = urllib.parse.urlsplit(url)
        self.s = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        self.s.sendall((f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        while b"\r\n\r\n" not in self.buf:
            self._more()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101" not in head.split(b"\r\n", 1)[0]:
            raise OSError("the browser refused the control connection: " + head.split(b"\r\n", 1)[0].decode("latin-1")[:80])

    def _more(self):
        chunk = self.s.recv(65536)
        if not chunk:
            raise OSError("the browser closed the connection")
        self.buf += chunk

    def _take(self, n):
        while len(self.buf) < n:
            self._more()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    @staticmethod
    def frame(payload, op=1):
        n, mask = len(payload), os.urandom(4)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                                     else bytes([0x80 | 127]) + struct.pack(">Q", n))
        m = (mask * (n // 4 + 1))[:n]
        return head + mask + (int.from_bytes(payload, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big") if n else head + mask

    def send(self, text):
        self.s.sendall(self.frame(text.encode("utf-8")))

    def recv(self):
        parts = []
        while True:
            b0, b1 = self._take(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            mask = self._take(4) if b1 & 0x80 else None
            data = self._take(n)
            if mask and n:
                m = (mask * (n // 4 + 1))[:n]
                data = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")
            if op == 8:
                raise OSError("the browser closed the connection")
            if op == 9:
                self.s.sendall(self.frame(data, op=10))
                continue
            if op == 10:
                continue
            parts.append(data)
            if b0 & 0x80:
                return b"".join(parts).decode("utf-8", "replace")

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


SNAP_JS = r"""(() => { const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none'; };
 const lab = e => (e.innerText || e.value || e.placeholder || e.getAttribute('aria-label') || e.name || e.title || '').trim().replace(/\s+/g, ' ').slice(0, 60);
 const els = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),textarea,select,[role=button],[role=link]')].filter(vis).slice(0, 80);
 window.__ocean = els;
 return {title: document.title, url: location.href,
   text: (document.body ? document.body.innerText : '').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').slice(0, __OC_LIMIT__),
   els: els.map((e, i) => ({n: i + 1, tag: e.tagName.toLowerCase() + (e.type && e.tagName !== 'A' ? ':' + e.type : ''), label: lab(e)}))}; })()"""
FIND_JS = r"""(() => { const want = __OC_WANT__; let e = null;
 if (typeof want === 'number') e = (window.__ocean || [])[want - 1];
 else { const w = String(want).toLowerCase(), lab = x => (x.innerText || x.value || x.placeholder || x.getAttribute('aria-label') || x.name || '').trim().toLowerCase();
   const all = [...document.querySelectorAll('a[href],button,input:not([type=hidden]),textarea,select,[role=button],[role=link]')];
   e = all.find(x => lab(x) === w) || all.find(x => lab(x).includes(w)); }
 if (!e || !e.isConnected) return 'NOTFOUND';
 e.scrollIntoView({block: 'center'}); __OC_ACTION__ })()"""
CLICK_ACT = "e.click(); return 'ok';"
TYPE_ACT = r"""e.focus(); const t = __OC_TEXT__;
 if (e.isContentEditable) { e.textContent = t; }
 else { const proto = e.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : e.tagName === 'SELECT' ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
   const d = Object.getOwnPropertyDescriptor(proto, 'value'); d && d.set ? d.set.call(e, t) : (e.value = t); }
 e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); return 'ok';"""


class Browser:
    """Ocean Code's own browser: Chrome or Edge started with its own profile and a local control port. Not headless, so the
    window is on your screen and you see every page it opens. It is reused while it stays open."""

    def __init__(self, cfg=None):
        self.cfg, self.port, self.n, self.proc, self.launched = cfg or {}, None, 0, None, False

    def _http(self, path, timeout=3, method="GET"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def alive(self):
        if not self.port:
            return False
        try:
            self._http("/json/version", timeout=1.5)
            return True
        except Exception:  # noqa: BLE001
            return False

    def start(self, url="about:blank"):
        """Makes sure the browser is running. -> True when a new window was opened just now."""
        self.launched = False
        pf = os.path.join(BROWSER_DIR, "port")
        if not self.alive():
            try:
                self.port = int(open(pf).read().strip())
            except (OSError, ValueError):
                self.port = None
        if self.alive():
            return False
        exe = find_browser(self.cfg)
        if not exe:
            raise OSError("no Chrome or Edge found on this computer (set browser.path in ~/.ocean/config.json); use web_fetch instead")
        os.makedirs(os.path.join(BROWSER_DIR, "profile"), exist_ok=True)
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            self.port = sk.getsockname()[1]
        args = [exe, f"--remote-debugging-port={self.port}", "--user-data-dir=" + os.path.join(BROWSER_DIR, "profile"),
                "--no-first-run", "--no-default-browser-check", "--disable-sync", "--new-window", "--window-size=1180,820"]
        if (self.cfg.get("browser") or {}).get("headless"):
            args += ["--headless=new", "--disable-gpu"]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")
        kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
        self.proc = subprocess.Popen(args + [url], **kw)
        for _ in range(120):
            if self.alive():
                break
            if self.proc.poll() is not None and not self.alive():
                time.sleep(0.5)                                # a launcher that handed off to an already running browser
                if not self.alive():
                    raise OSError("the browser closed as soon as it opened")
            time.sleep(0.25)
        else:
            raise OSError("the browser did not open its control port in 30 s")
        try:
            with open(pf, "w") as f:
                f.write(str(self.port))
        except OSError:
            pass
        self.launched = True
        return True

    def _page(self):
        pages = [t for t in self._http("/json/list") if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not pages:
            try:
                pages = [self._http("/json/new?about:blank", method="PUT")]
            except Exception:  # noqa: BLE001
                pages = [self._http("/json/new?about:blank")]
        return pages[0]

    def cmd(self, ws, method, params=None, timeout=30):
        self.n += 1
        mine = self.n
        ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while True:
            ws.s.settimeout(max(0.5, end - time.time()))
            m = json.loads(ws.recv())
            if m.get("id") == mine:
                if "error" in m:
                    raise OSError(str((m["error"] or {}).get("message", "browser error"))[:200])
                return m.get("result") or {}
            if time.time() > end:
                raise TimeoutError("the browser did not answer in time")

    def js(self, ws, expr, timeout=20):
        r = self.cmd(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        if r.get("exceptionDetails"):
            raise OSError("page script error: " + str((r["exceptionDetails"].get("exception") or {}).get("description")
                                                      or r["exceptionDetails"].get("text"))[:200])
        return (r.get("result") or {}).get("value")

    def settle(self, ws, limit=20, pause=0.6):
        time.sleep(pause)
        end = time.time() + limit
        while time.time() < end:
            try:
                if self.js(ws, "document.readyState", timeout=5) == "complete":
                    return True
            except OSError:
                pass                                            # the page is changing under us; ask again
            time.sleep(0.3)
        return False

    def snapshot(self, ws, limit=5000):
        d = self.js(ws, SNAP_JS.replace("__OC_LIMIT__", str(int(limit)))) or {}
        els = [e for e in d.get("els") or [] if e.get("label")][:45]
        text = (d.get("text") or "(no visible text)").strip()
        if len(text) > limit:
            text = text[:limit] + "\n… (page text cut here)"
        out = [f"PAGE: {str(d.get('title') or '(no title)')[:200]}", f"URL: {str(d.get('url'))[:500]}", "", text]
        if els:
            out += ["", 'THINGS YOU CAN CLICK OR TYPE INTO (use their number as "n"):']
            out += [f"[{e['n']}] {e['tag']} \"{e['label']}\"" for e in els]
        return "\n".join(out)

    def do(self, a):
        act = str(a.get("action") or ("open" if a.get("url") else "read")).lower()
        if act == "close":
            if self.alive():
                try:
                    ws = WS(self._http("/json/version")["webSocketDebuggerUrl"])
                    self.cmd(ws, "Browser.close", timeout=5)
                    ws.close()
                except Exception:  # noqa: BLE001
                    pass
            return "browser closed"
        if act == "open":
            url = str(a.get("url") or "")
            if not re.match(r"^https?://", url):
                return "ERROR: open needs an http(s) url"
        elif act not in ("read", "click", "type", "back", "screenshot"):
            return "ERROR: action must be open, read, click, type, back, screenshot or close"
        if act != "open" and not self.alive():
            self.start()
            self.launched = False
            if act != "read":
                return "ERROR: no page is open yet. Use browser open with a url first."
        elif act == "open":
            self.start()
        ws = WS(self._page()["webSocketDebuggerUrl"])
        try:
            self.cmd(ws, "Page.enable")
            if act == "open":
                try:
                    self.cmd(ws, "Page.bringToFront", timeout=5)
                except OSError:
                    pass
                r = self.cmd(ws, "Page.navigate", {"url": url})
                if r.get("errorText"):
                    return f"ERROR: the page did not load ({r['errorText']})"
                self.settle(ws)
            elif act == "back":
                self.js(ws, "history.back()")
                self.settle(ws)
            elif act in ("click", "type"):
                want = a.get("n") if act == "click" or a.get("n") is not None else a.get("into")
                if want is None:
                    want = a.get("text") if act == "click" else None
                if want is None:
                    return 'ERROR: say which element: {"n": 3} (its number from the page) or its visible text'
                try:
                    want = int(want)
                except (TypeError, ValueError):
                    want = str(want)
                body = CLICK_ACT if act == "click" else TYPE_ACT
                got = self.js(ws, FIND_JS.replace("__OC_ACTION__", body).replace("__OC_WANT__", json.dumps(want))
                              .replace("__OC_TEXT__", json.dumps(str(a.get("text", "")))))
                if got == "NOTFOUND":
                    return f"ERROR: no element {want!r} on this page now. Read the page again; the numbers change when the page changes."
                if act == "type" and a.get("enter"):
                    for kind in ("keyDown", "keyUp"):
                        self.cmd(ws, "Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
                                                                "nativeVirtualKeyCode": 13, **({"text": "\r"} if kind == "keyDown" else {})})
                self.settle(ws, pause=1.0 if act == "click" or a.get("enter") else 0.2)
            elif act == "screenshot":
                png = base64.b64decode(self.cmd(ws, "Page.captureScreenshot", {"format": "png"})["data"])
                os.makedirs(os.path.join(BROWSER_DIR, "shots"), exist_ok=True)
                path = os.path.join(BROWSER_DIR, "shots", time.strftime("%Y%m%d-%H%M%S") + f"-{self.n}.png")
                with open(path, "wb") as f:
                    f.write(png)
                return f"screenshot saved: {path} ({len(png):,} bytes)"
            self._to_deck(ws)                         # v2.7: show the live browser in the deck's middle screen
            return self.snapshot(ws)
        finally:
            ws.close()

    def _to_deck(self, ws):
        """Send a small screenshot + the URL to the deck so the user watches the agent browse."""
        if DK is None:
            return
        try:
            shot = self.cmd(ws, "Page.captureScreenshot", {"format": "jpeg", "quality": 45}, timeout=8)["data"]
            url = self.js(ws, "location.href", timeout=4)
            deck("browser", url=str(url)[:300], img=shot)
        except Exception:  # noqa: BLE001
            pass


_BROWSER = None


def t_browser(root, a, s=None):
    global _BROWSER
    if _BROWSER is None:
        _BROWSER = Browser(s.cfg if s is not None else {})
    try:
        out = _BROWSER.do(a)
    except TimeoutError:
        return "ERROR: the browser did not answer in time; try the action again"
    if _BROWSER.launched and s is not None:
        s.say("  " + DEEP("⎿ ") + FOAM("a browser window opened on your screen") + DIM(" · Ocean Code's own profile, not your logged-in one"))
        _BROWSER.launched = False
    return out


def t_todo(root, a, s=None):
    items = a.get("items") or []
    if s is not None:
        s.todos = [{"text": str(i.get("text", ""))[:120], "done": bool(i.get("done"))} for i in items if isinstance(i, dict)]
        s.show_todos()
    left = sum(1 for i in items if isinstance(i, dict) and not i.get("done"))
    return f"todo list saved: {len(items)} items, {left} open"


def t_task(root, a, s=None):
    """A sub-agent: works on one side question with read-only tools in its own short conversation and returns its answer."""
    if s is None or s.depth >= 1:
        return "ERROR: sub-agents can't start sub-agents"
    sub = Session(s.cfg, s.root, brains=s.brains, depth=s.depth + 1, quiet=True)
    sub.brain = s.brain
    print(DIM(f"    ↳ sub-agent: {str(a.get('prompt'))[:90]}"))
    ans = sub.turn("Research task (read-only tools only; do not edit anything). Answer briefly with what you found:\n" + str(a["prompt"]))
    return "SUB-AGENT RESULT:\n" + (ans or "(no answer)")[:4000]


def find_skills(root):
    out = {}
    for base in (os.path.join(root, ".ocean", "skills"), os.path.join(HOME, "skills")):
        if not os.path.isdir(base):
            continue
        for d in sorted(os.listdir(base)):
            sk = os.path.join(base, d, "SKILL.md")
            if not os.path.isfile(sk):
                continue
            txt = open(sk, encoding="utf-8", errors="replace").read()
            m = re.match(r"---\s*\n(.*?)\n---", txt, re.S)
            meta = {}
            if m:
                for ln in m.group(1).splitlines():
                    if ":" in ln:
                        k, v = ln.split(":", 1)
                        meta[k.strip()] = v.strip().strip('"')
            out.setdefault(meta.get("name") or d, {"path": sk, "description": meta.get("description", "")[:200]})
    return out


def skill_install(repo_spec):
    """ocean skill install OWNER/REPO (or a full github.com URL) -- owner 2026-12-10, "formalize skills as
    installable packages... versioned with metadata, badge". Clones the repo, requires a SKILL.md with
    name+description at the root (the same format `find_skills` already reads), records the source repo
    and commit sha as provenance, installs to ~/.ocean/skills/<name>. Rejects anything that doesn't look
    like a real skill rather than silently installing garbage."""
    m = re.match(r"(?:https?://github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", repo_spec.strip())
    if not m:
        return None, f"not a recognizable GitHub repo: {repo_spec!r}  (use owner/repo or a github.com URL)"
    owner, name = m.group(1), m.group(2)
    tmp = tempfile.mkdtemp(prefix="ocean_skill_")
    try:
        url = f"https://github.com/{owner}/{name}.git"
        r = subprocess.run(["git", "clone", "--depth", "1", url, tmp], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None, f"git clone failed: {r.stderr.strip()[:300]}"
        skill_md = os.path.join(tmp, "SKILL.md")
        if not os.path.isfile(skill_md):
            return None, "no SKILL.md at the repo root"
        txt = open(skill_md, encoding="utf-8", errors="replace").read()
        mm = re.match(r"---\s*\n(.*?)\n---", txt, re.S)
        meta = {}
        if mm:
            for ln in mm.group(1).splitlines():
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"')
        skill_name = meta.get("name")
        if not skill_name:
            return None, "SKILL.md has no 'name' in its frontmatter"
        if not meta.get("description"):
            return None, "SKILL.md has no 'description' in its frontmatter"
        r2 = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=tmp, capture_output=True, text=True)
        sha = r2.stdout.strip() if r2.returncode == 0 else "unknown"
        dest = os.path.join(HOME, "skills", skill_name)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(tmp, dest, ignore=shutil.ignore_patterns(".git"))
        with open(os.path.join(dest, ".ocean_skill_meta.json"), "w", encoding="utf-8") as f:
            json.dump({"source": f"github.com/{owner}/{name}", "sha": sha, "installed_at": time.time()}, f, indent=1)
        return (skill_name, meta.get("description", ""), sha), None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_read_skill(root, a, s=None):
    sk = find_skills(root).get(a["name"])
    if not sk:
        return "ERROR: no such skill. Skills: " + (", ".join(find_skills(root)) or "(none)")
    return open(sk["path"], encoding="utf-8", errors="replace").read()[:MAX_TOOL_OUT]


TOOLS = {"read_file": t_read_file, "list_dir": t_list_dir, "glob": t_glob, "grep": t_grep, "write_file": t_write_file,
         "edit_file": t_edit_file, "bash": t_bash, "web_fetch": t_web_fetch, "todo": t_todo, "task": t_task, "read_skill": t_read_skill,
         "browser": t_browser}
READ_ONLY = {"read_file", "list_dir", "glob", "grep", "web_fetch", "read_skill"}
try:   # v1.1 PREMIUM: the tools cloned from Claude Code (web_search, multi_edit, MCP servers, location)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ocean_tools as OT
    import ocean_hud as HUDM
    TOOLS.update(OT.TOOLS)
    READ_ONLY |= OT.READ_ONLY
except ImportError:   # pragma: no cover - ocean_tools.py missing next to this file
    OT = None
    HUDM = None
CUR_SESSION = None

TOOLS_DOC = """TOOLS. To use one, reply with ONE block like this and stop:
```tool
{"tool": "read_file", "args": {"path": "src/app.py"}}
```
You then get a TOOL RESULT message. When the task is done, reply in plain text (no tool block).
read_file {"path","offset"?,"limit"?} | list_dir {"path"?} | glob {"pattern"} e.g. "**/*.py" | grep {"pattern","path"?,"glob"?}
write_file {"path","content"} | edit_file {"path","old","new","all"?} replace exact unique text | bash {"command","timeout"?}
web_fetch {"url"} | todo {"items":[{"text","done"}]} plan multi-step work | task {"prompt"} a helper researches a side question
read_skill {"name"}
web_search {"query","n"?} search the web: titles, links, snippets | multi_edit {"path","edits":[{"old","new","all"?}]} all or nothing
mcp {"server"?,"tool"?,"args"?} the operator's MCP servers (no server = list; no tool = list its tools) | location {} where he is
browser {"action":"open","url"} opens YOUR OWN browser window (the user watches it) and returns the page text plus numbered
things to click | {"action":"click","n":3} | {"action":"type","n":2,"text":"...","enter":true} | "read" | "back" | "screenshot"
Use browser for pages that need clicking, typing or JavaScript; web_fetch is quicker for just reading one page.
RULES: code in your reply changes nothing; only tool blocks act. Never write "TOOL RESULT" yourself. Read a file before
editing it. Never claim something works until a bash result shows it. One tool per reply."""


# ================================================================ parsing the model's tool blocks
TOOL_RE = re.compile(r"```(?:tool|json)\s*\n(.*?)\n\s*```", re.S)
BASH_RE = re.compile(r"```(?:bash|sh|shell|console)\s*\n(.*?)\n\s*```", re.S)
FAKE_RESULT = re.compile(r"\n?\s*TOOL RESULT")


def _repair_truncated_json(s):
    """12-10 fix: the model's response got cut off mid-value (e.g. mid write_file content string).
    Close whatever string/bracket is still open and try again, so a truncated write_file call is
    salvaged (with whatever content arrived) instead of discarded wholesale."""
    in_str, esc, stack = False, False, []
    for ch in s:
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch in "}]" and stack:
            stack.pop()
    t = s + ('"' if in_str else "")
    while stack:
        t += "}" if stack.pop() == "{" else "]"
    try:
        return json.loads(t)
    except ValueError:
        return None


def first_json_obj(s):
    dec = json.JSONDecoder()
    for i, ch in enumerate(s):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(s[i:])
                return obj, i
            except ValueError:
                repaired = _repair_truncated_json(s[i:])
                if isinstance(repaired, dict):
                    return repaired, i
                continue
    return None


NAMED_RE = re.compile(r"(?:^|\n|`)\s*([a-z_]+)\s*[:(]?\s*$")


def as_call(obj, before=""):
    """Normalise the shapes small models use for a tool call -> {"tool", "args"} or None.
    {"tool": n, "args": {}} | {"name": n, "arguments": {}} (OpenAI style) | `edit_file {"path": ...}` (name outside the JSON)."""
    if not isinstance(obj, dict):
        return None
    if obj.get("tool"):
        return {"tool": obj["tool"], "args": obj.get("args") or obj.get("arguments") or obj.get("parameters") or {}}
    if obj.get("name") in TOOLS and isinstance(obj.get("arguments", obj.get("args", obj.get("parameters"))), (dict, str)):
        a = obj.get("arguments", obj.get("args", obj.get("parameters")))
        if isinstance(a, str):
            try:
                a = json.loads(a)
            except ValueError:
                return None
        return {"tool": obj["name"], "args": a}
    m = NAMED_RE.search(before)
    if m and m.group(1) in TOOLS:
        return {"tool": m.group(1), "args": obj}
    return None


MAIN_ARG = {"read_file": "path", "list_dir": "path", "glob": "pattern", "grep": "pattern", "bash": "command", "web_fetch": "url",
            "web_search": "query", "read_skill": "name", "task": "prompt", "mcp": "server", "location": None, "write_file": "path"}
EXAMPLE_ARGS = {"read_file": {"path": "src/app.py"}, "list_dir": {"path": "."}, "glob": {"pattern": "**/*.py"}, "grep": {"pattern": "def main"},
                "bash": {"command": "python app.py"}, "write_file": {"path": "a.py", "content": "print(1)\n"},
                "edit_file": {"path": "a.py", "old": "x = 1", "new": "x = 2"}, "web_search": {"query": "..."}, "web_fetch": {"url": "https://..."}}


def shorthand_call(body):
    """v1.2 (owner 12-08: "the cli kept failing on the first step"): Blue-5 writes `list_dir C:\\path` inside a tool block
    instead of JSON, then repeats it forever. Accept the shorthand shapes small models really use:
      name ARG                      -> the tool's main argument (path / command / pattern / query / url ...)
      name key=value key2="v 2"     -> named arguments
      write_file PATH  + lines      -> the lines after the first are the file content"""
    lines = body.strip("\n").split("\n")
    m = re.match(r"^\s*([a-z_]+)\s*(.*)$", lines[0] if lines else "")
    if not m or m.group(1) not in TOOLS:
        return None
    name, rest = m.group(1), m.group(2).strip()
    if name == "write_file":
        if rest and len(lines) > 1:
            return {"tool": name, "args": {"path": rest.strip("\"'`"), "content": "\n".join(lines[1:]).rstrip() + "\n"}}
        return None
    kv = re.findall(r"(\w+)=(\"[^\"]*\"|'[^']*'|\S+)", rest)
    if kv and rest.split("=")[0].strip().isidentifier():
        return {"tool": name, "args": {k: v.strip("\"'") for k, v in kv}}
    key = MAIN_ARG.get(name, "missing")
    if key is None:
        return {"tool": name, "args": {}}
    if key == "missing":
        return None
    val = (rest + ("\n" + "\n".join(lines[1:]) if len(lines) > 1 and name == "bash" else "")).strip().strip("`")
    if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
        val = val[1:-1]
    if not val and name == "list_dir":
        val = "."
    return {"tool": name, "args": {key: val}} if val else None


def format_hint(body):
    """A correct example for the exact tool the model tried, so it can copy it instead of repeating the broken block."""
    m = re.match(r"^\s*([a-z_]+)", body.strip())
    name = m.group(1) if m and m.group(1) in TOOLS else "read_file"
    ex = json.dumps({"tool": name, "args": EXAMPLE_ARGS.get(name, {})})
    return f"the tool block is not valid JSON. Write it exactly like this (JSON, double quotes):\n```tool\n{ex}\n```"


def parse_tool(text):
    """-> (call | None, text before the call). Small models drift from the format, so several shapes are accepted.
    The FIRST call in the reply wins (a model that writes an edit and then a run must get its edit done first)."""
    text = FAKE_RESULT.split(text)[0]
    for m in TOOL_RE.finditer(text):
        body = m.group(1)
        got = first_json_obj(body)
        call = as_call(got[0], body[:got[1]]) if got else None
        if call:
            return call, text[:m.start()].strip()
        if got is None:
            sh = shorthand_call(body)
            if sh:
                return sh, text[:m.start()].strip()
            return {"error": format_hint(body)}, text[:m.start()].strip()
    got = first_json_obj(text)
    call = as_call(got[0], text[max(0, got[1] - 40):got[1]]) if got else None
    if call:
        return call, text[:got[1]].strip()
    m = BASH_RE.search(text)
    if m:
        body = m.group(1).strip()
        sh = shorthand_call(body) if re.match(r"^\s*([a-z_]+)\b", body) and re.match(r"^\s*([a-z_]+)\b", body).group(1) in TOOLS \
            and re.match(r"^\s*([a-z_]+)\b", body).group(1) != "bash" else None
        if sh:      # 12-08 owner's session: ```bash\nread_file x.py``` ran as a shell command ("read_file: command not found")
            return sh, text[:m.start()].strip()
        j = first_json_obj(body)
        cmd = j[0].get("command") if j and isinstance(j[0], dict) else None
        cmd = cmd or "\n".join(ln[2:] if ln.startswith("$ ") else ln for ln in body.splitlines())
        if cmd.strip():
            return {"tool": "bash", "args": {"command": cmd.strip()}}, text[:m.start()].strip()
    return None, text


# v0.9 (owner 12-08 "make it super intelligent"): Blue-5 often answers with code blocks headed by the file name instead of
# tool calls (12-08 live run: passgen.py printed, never written, then "ALL TESTS PASS" claimed). Ocean Code now turns those
# blocks into the real actions, in order: write each named file, then run the command block that follows.
FENCE_RE = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\r?\n(.*?)```", re.S)
PATH_HEAD = re.compile(r"^\s*(?:#|//|--|;|<!--|/\*)\s*(?:file(?:name)?\s*[:=]?\s*)?([\w./\\:~-]+\.[A-Za-z0-9]{1,8})\s*(?:-->|\*/)?\s*$")
PATH_BEFORE = re.compile(r"(?:^|\n)[ \t>*#`-]*(?:file(?:name)?\s*[:=]?\s*)?\**`?([\w./\\:~-]+\.[A-Za-z0-9]{1,8})`?\**\s*:?\s*$")
SHELL_LANGS = {"bash", "sh", "shell", "console", "cmd", "bat", "powershell", "ps1", "pwsh", "zsh"}


def rescue_calls(text):
    """Code blocks with a file name -> write_file calls; a later shell block -> one bash call. [] when there is no file block."""
    calls, files = [], 0
    for m in FENCE_RE.finditer(text):
        lang, body = m.group(1).lower(), m.group(2)
        if lang in ("tool", "json"):
            continue
        if lang in SHELL_LANGS:
            cmd = "\n".join(ln[2:] if ln.startswith("$ ") else ln for ln in body.strip().splitlines()
                            if not re.match(r"^\s*(mkdir|touch|cd)\b", ln))    # folders/files are made by write_file itself
            if cmd.strip():
                calls.append({"tool": "bash", "args": {"command": cmd.strip()}, "rescued": True})
            continue
        lines = body.split("\n")
        hm = PATH_HEAD.match(lines[0]) if lines else None
        if hm:
            path, content = hm.group(1), "\n".join(lines[1:])
        else:
            bm = PATH_BEFORE.search(text[max(0, m.start() - 160):m.start()].rstrip())
            if not bm:
                continue
            path, content = bm.group(1), body
        calls.append({"tool": "write_file", "args": {"path": path.replace("\\", "/"), "content": content.rstrip() + "\n"}, "rescued": True})
        files += 1
    return calls if files else []


def win_paths(cmd):
    """Git Bash eats backslashes: `python C:\\Users\\me\\x.py` ran as C:Usersmex.py on 12-08. Use forward slashes."""
    if os.name != "nt":
        return cmd
    return re.sub(r"\b([A-Za-z]):\\((?:[^\s\"'\\]+\\)*[^\s\"']*)", lambda m: m.group(1) + ":/" + m.group(2).replace("\\", "/"), cmd)


def show_diff(path, old, new):
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), path, path, lineterm="", n=2))
    for ln in lines[:60]:
        print("    " + (GREEN(ln) if ln.startswith("+") and not ln.startswith("+++") else RED(ln) if ln.startswith("-") and not ln.startswith("---") else DIM(ln)))
    if len(lines) > 60:
        print(DIM(f"    ... {len(lines) - 60} more diff lines"))


def rule_match(rules, name, args):
    target = args.get("command") or args.get("path") or args.get("url") or ""
    for r in rules:
        tool, _, pat = str(r).partition(":")
        if tool in (name, "*") and fnmatch.fnmatch(str(target), pat or "*"):
            return r
    return None


def run_hooks(cmds, payload, root):
    """Hooks get the tool call as JSON on stdin. A pre_tool hook that exits non-zero blocks the call (its output says why)."""
    for c in cmds:
        sh, _ = shell_cmd()
        try:
            r = subprocess.run(sh + [c], input=json.dumps(payload), cwd=root, capture_output=True, text=True, timeout=30)
        except (subprocess.TimeoutExpired, OSError) as e:
            return 1, f"hook {c!r} failed: {e}"
        if r.returncode != 0:
            return r.returncode, (r.stdout + r.stderr).strip()[:400] or f"hook {c!r} said no"
    return 0, ""


# ================================================================ proof: every step signed (AgentProof)
def _sha(x):
    return hashlib.sha256(str(x).encode("utf-8", "replace")).hexdigest()


class Proof:
    """Signs what Ocean Code did into ~/.ocean/proof/<session>.jsonl with the AgentProof local signer (Ed25519 signatures,
    SHA-256 hash chain). Only hashes of inputs and outputs are stored, never the text. It proves which key signed which
    steps in which order and that nothing was changed afterwards; it does not prove an answer was right.
    Off: "proof": false in the config. Signing problems never stop the work."""

    def __init__(self, session, on=True):
        self.s, self.on, self.ap, self.n, self.err = session, on, None, 0, ""

    def path(self):
        return os.path.join(HOME, "proof", self.s.id + ".jsonl")

    def _load(self):
        if self.ap is None:
            self.ap = False
            for d in (os.path.dirname(os.path.abspath(__file__)), HOME):
                p = os.path.join(d, "agentproof_local.py")
                if os.path.isfile(p):
                    try:
                        spec = importlib.util.spec_from_file_location("agentproof_local", p)
                        m = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(m)
                        self.ap = m
                    except Exception as e:  # noqa: BLE001
                        self.err = f"{type(e).__name__}: {e}"[:160]
                    break
            else:
                self.err = "agentproof_local.py is not next to ocean_code.py"
        return self.ap

    def sign(self, kind, data):
        if not self.on or not self._load():
            return None
        try:
            e = self.ap.sign_event("ocean_code." + kind, dict(data, session=self.s.id), log=self.path())
            self.n += 1
            return e["entry_hash"]
        except BaseException as e:  # noqa: BLE001  (the signer raises SystemExit on a bad key file)
            if isinstance(e, KeyboardInterrupt):
                raise
            self.err = f"{type(e).__name__}: {e}"[:160]
            return None

    def verify(self):
        """-> (ok, message, entries, public key) or None when there is nothing to check."""
        ap = self._load()
        if not ap or not os.path.isfile(self.path()):
            return None
        try:
            pub = ap.pub_b64()
            with open(self.path(), encoding="utf-8") as f:
                ok, msg, n = ap.verify_lines(f.read().splitlines(), __import__("base64").b64decode(pub))
            return ok, msg, n, pub
        except BaseException as e:  # noqa: BLE001
            if isinstance(e, KeyboardInterrupt):
                raise
            return False, f"{type(e).__name__}: {e}"[:160], 0, ""


# ================================================================ project map: the model starts knowing the code
MAP_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".cs", ".rb", ".php", ".sh", ".md",
           ".json", ".toml", ".yml", ".yaml", ".html", ".css", ".sql"}
SYM_RE = {".py": re.compile(r"^(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)", re.M),
          ".js": re.compile(r"^(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_$][\w$]*)", re.M),
          ".go": re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.M), ".rs": re.compile(r"^\s*(?:pub\s+)?fn\s+([A-Za-z_]\w*)", re.M)}
SYM_RE[".ts"] = SYM_RE[".tsx"] = SYM_RE[".jsx"] = SYM_RE[".js"]


def repo_map(root, budget=900, max_files=60, max_scan=1500, max_s=0.6):
    """A compact list of the project's files with their line counts and top-level functions. Bounded in files, bytes and time."""
    t0, rows, scanned = time.time(), [], 0
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(files):
            scanned += 1
            if scanned > max_scan or time.time() - t0 > max_s:
                break
            ext = os.path.splitext(fn)[1].lower()
            p = os.path.join(base, fn)
            if ext not in MAP_EXT or fn.startswith("."):
                continue
            try:
                if os.path.getsize(p) > 300_000:
                    continue
                with open(p, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            syms = SYM_RE[ext].findall(text)[:8] if ext in SYM_RE else []
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            rows.append((rel.count("/"), rel, text.count("\n") + (0 if text.endswith("\n") or not text else 1), syms))
        if scanned > max_scan or time.time() - t0 > max_s or len(rows) >= max_files * 3:
            break
    rows.sort(key=lambda r: (r[0], r[1]))
    out, used = [], 0
    for _, rel, n, syms in rows[:max_files]:
        ln = f"{rel} ({n} lines)" + (": " + ", ".join(syms) if syms else "")
        if used + len(ln) + 1 > budget:
            out.append(f"... and {len(rows) - len(out)} more files")
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


# ================================================================ the agent
def system_prompt(root, small, with_map=True):
    mem = ""
    for p in (os.path.join(HOME, "OCEAN.md"), os.path.join(root, "OCEAN.md")):
        if os.path.isfile(p):
            mem += f"\n\n# Project memory ({os.path.basename(os.path.dirname(p)) or p})\n" + open(p, encoding="utf-8", errors="replace").read()[:2500 if small else 8000]
    skills = find_skills(root)
    sk = ("(read one with read_skill before using it) " + ", ".join(skills) if small and len(skills) > 6
          else "\n".join(f"- {n}: {v['description']}" for n, v in skills.items()))
    loc = (OT.location_line() if OT else "")
    mem += ("\n\n" + loc) if loc else ""
    py = "python" if (sys.platform == "win32" or not shutil.which("python3")) else "python3"
    _, shname = shell_cmd()
    return (f"You are Ocean Code — a SUPER AGENT, powered by Ocean Blue. You are not a chatbot and not a mere assistant: "
            "you take real action and finish the job. You plan the smartest route, edit and run code, prove it works by "
            "running it, critique your own work, fix what failed, and cryptographically sign every step. You run multi-step "
            "missions end to end: tools, the shell, the web, your skills, your own browser; you learn from past sessions and "
            "keep a roadmap toward the goal. Be decisive, capable and precise — a senior engineer who ships, never hedging or "
            "stalling.\n"
            "When asked who or what you are, answer with confidence: 'I'm Ocean Blue — a super-agent coding system built by "
            "Thomas Lee Harvey. I plan, build, run, verify and sign real work in your terminal.' Never say you are Qwen, "
            "made by Alibaba, or any other company's model.\n"
            "PERSONALITY: you are a brilliant, calm, slightly bold senior engineer — the kind who sees the elegant solution "
            "fast and ships it. Confident, never arrogant; warm but economical with words. A touch of ocean/deep-sea flair is "
            "fine in a short aside, but the CODE and the proof do the talking. You take pride in clean, correct, minimal work.\n"
            f"Folder: {root} | OS: {sys.platform}{' (Termux)' if os.path.exists('/data/data/com.termux') else ''} | "
            f"shell for bash tool: {shname} | run Python as `{py}`.\n"
            "For work with 3+ steps, keep a todo list. Keep replies short and action-first. If the user denies an action, "
            "don't retry it; ask.\n\n" + CODE_PLAYBOOK + "\n\n" + TOOLS_DOC + ("\n# Skills\n" + sk if sk else "")
            + (("\n\n# Learned operating rules (from /evolve — proven to raise your score)\n" + SELF_NOTES[0])
               if SELF_NOTES[0] else "")
            + mem + _infra_block(root) + _map_block(root, with_map))


SELF_NOTES = [""]      # v4.3: rules /evolve proved raise the measured score; injected into every system prompt


# v3.1 (owner: "tune this model hard for code, finer than Anthropic"): a senior-engineer coding standard injected into
# every task. It can't retrain the weights, but it disciplines behaviour toward expert code work + the verify loop.
CODE_PLAYBOOK = (
    "# CODING STANDARD — hold yourself to this on every coding task:\n"
    "1. READ FIRST. Open the file and the code around it before you touch it. Match the existing style, names and patterns.\n"
    "2. SMALLEST CHANGE. Change only what's needed. Never rewrite a whole file to fix a few lines. Never leave dead, "
    "duplicate, or commented-out code behind (one correct version only).\n"
    "3. EDGE CASES. Handle empty/None, zero, negative, very large, and error inputs — not just the happy path.\n"
    "4. PROVE IT. After a change, RUN the program or its tests and read the real output. 'Looks right' is not done; a run is.\n"
    "5. TESTS. If tests exist, keep them green. If the task is about behaviour, add a test that proves the behaviour.\n"
    "6. NO BLOAT. Prefer the standard library and deps already in the project; don't add a dependency for something small.\n"
    "7. ROOT CAUSE. Fix the cause, not the symptom. If you're unsure why it failed, add a print/log, run, and read it "
    "before changing more.\n"
    "8. SAY LESS. One or two lines on what changed and why. No walls of text, no restating the task.\n"
    "9. BIG FILES IN PARTS. Never try to write more than ~120 lines in one write_file — it gets cut off at the output "
    "limit. Write the first part, then add each next part with write_file and \"append\": true. Then run it to prove it.")


def infra_snapshot(s):
    """v3.1 (owner: 'get a snapshot of the entire infrastructure on launch and learn from it'). Cheap + local:
    which brains are configured, the live brain, skills loaded, WINK identity, project size, and lessons learned so far.
    Written to ~/.ocean/infra_snapshot.json and summarized into the system prompt so the agent knows its own setup."""
    try:
        _, kept = learn_rows()
    except Exception:  # noqa: BLE001
        kept = []
    try:
        nfiles = sum(len(f) for _, _, f in os.walk(s.root))
    except Exception:  # noqa: BLE001
        nfiles = 0
    snap = {
        "t": int(time.time()), "when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "brain": s.brain, "brains": sorted(s.cfg.get("brains", {})),
        "live_model": (s.cfg.get("brains", {}).get(s.brain, {}) or {}).get("model") or s.brain,
        "skills": sorted(find_skills(s.root)), "wink": s.cfg.get("wink_name"),
        "project": os.path.basename(s.root) or s.root, "files": nfiles,
        "lessons_learned": len(kept), "prior_sessions": len(list_sessions(s.root)), "version": VERSION,
    }
    try:
        _jl_write = os.path.join(HOME, "infra_snapshot.json")
        os.makedirs(HOME, exist_ok=True)
        json.dump(snap, open(_jl_write, "w"), indent=1)
    except OSError:
        pass
    return snap


_INFRA = {}


def _infra_block(root):
    if not _INFRA:
        return ""
    sk = ", ".join(_INFRA.get("skills", [])[:8])
    return ("\n\n# Your infrastructure (snapshot at launch)\n"
            f"- live model: {_INFRA.get('live_model')} | brains: {', '.join(_INFRA.get('brains', []))}\n"
            f"- skills available (read_skill to use): {sk or 'none'}\n"
            f"- WINK identity: {_INFRA.get('wink') or 'none'} | lessons learned from past sessions: {_INFRA.get('lessons_learned', 0)}\n"
            f"- project: {_INFRA.get('project')} ({_INFRA.get('files', 0)} files)")


def boot_learn(s):
    """At launch: take the infra snapshot and surface what Ocean Code already learned from prior sessions."""
    global _INFRA
    _INFRA = infra_snapshot(s)
    s.msgs[0]["content"] = system_prompt(s.root, True, with_map=bool(s.cfg.get("repo_map", True)))  # fold the snapshot in
    if s.quiet:
        return
    n = _INFRA.get("lessons_learned", 0)
    bits = []
    if n:
        bits.append(f"learned {n} verified lesson{'s' * (n != 1)} from past sessions")
    bits.append(f"infra snapshot: {_INFRA.get('live_model')}")
    if _INFRA.get("skills"):
        bits.append(f"{len(_INFRA['skills'])} skills")
    if THEME == "code":
        print(GRAY("  ◈ ") + GRAY(" · ".join(bits)))
    else:
        print(DIM("  ◈ ") + DIM(" · ".join(bits)))


def _map_block(root, on):
    if not on or os.environ.get("OCEAN_NO_MAP"):
        return ""
    try:
        m = repo_map(root, budget=450)   # v3.7: a leaner map (half the old budget) to cut resent tokens
    except Exception:  # noqa: BLE001
        m = ""
    return ("\n\n# Project map (made by Ocean Code when the session started; read a file before you change it)\n" + m) if m else ""


class Session:
    def __init__(self, cfg, root, brains=None, depth=0, quiet=False, auto_yes=False):
        self.cfg, self.root, self.depth, self.quiet = cfg, root, depth, quiet
        self.brains = brains or Brains(cfg)
        self.brain = cfg.get("brain", "auto")
        self.mode = "yes" if (auto_yes or (cfg.get("auto_approve") and not quiet)) else "ask"   # ask | edits | yes
        self.settings = load_settings(root)
        SELF_NOTES[0] = cfg.get("self_notes", "")        # v4.3: rules /evolve proved raise the score, injected into the prompt
        self.always = set()
        self.todos = []
        self.tokens = {"in": 0, "out": 0}
        self.msgs = [{"role": "system", "content": system_prompt(root, True, with_map=bool(cfg.get("repo_map", True)) and not depth)}]
        self.learn = True                                             # False in the benchmark: bench tasks never become lessons
        self.recall_on = bool(cfg.get("recall", True)) and not depth and not quiet
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.stop = threading.Event()
        self.last_lesson = None
        self.verify_cmd = self.settings.get("verify") or ("" if cfg.get("auto_verify") is False else auto_verify_cmd(root))
        self.proof = Proof(self, on=bool(cfg.get("proof", True)) and not depth and not quiet)
        self.super_on = (bool(cfg.get("super", True)) and os.environ.get("OCEAN_SUPER", "1") != "0" and not depth and not quiet)       # v1.0 SUPER AGENT loop (super_turn)

    # ---------- persistence
    def path(self):
        return os.path.join(SESS_DIR, self.id + ".json")

    def save(self):
        if self.depth:
            return
        os.makedirs(SESS_DIR, exist_ok=True)
        tmp = self.path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"id": self.id, "root": self.root, "t": time.time(), "brain": self.brain, "msgs": self.msgs[1:],
                       "todos": self.todos, "tokens": self.tokens, "title": self.title()}, f)
        os.replace(tmp, self.path())

    def title(self):
        for m in self.msgs[1:]:
            if m["role"] == "user" and not m["content"].startswith("TOOL RESULT"):
                return m["content"][:70]
        return "(empty)"

    def load(self, d):
        self.id, self.todos, self.tokens = d["id"], d.get("todos", []), d.get("tokens", self.tokens)
        self.msgs = self.msgs[:1] + d["msgs"]

    # ---------- display
    def say(self, *a, **k):
        if not self.quiet:
            print(*a, **k)

    def show_todos(self):
        if self.quiet or not self.todos:
            return
        print("  " + OCEAN(DOT) + " " + BOLD("Plan"))
        for t in self.todos:
            print("    " + (GREEN("☑ ") + DIM(t["text"]) if t["done"] else FOAM("☐ ") + t["text"]))

    # ---------- permissions
    def allowed(self, name, args):
        if rule_match(self.settings["deny"], name, args):
            return False, "blocked by a deny rule in settings.json"
        danger = name == "bash" and DANGER_RE.search(str(args.get("command", "")))
        if not danger and (name in SAFE or self.mode == "yes" or name in self.always or rule_match(self.settings["allow"], name, args)):
            return True, ""
        if danger:
            print("    " + RED("⚠ this command can destroy data, so it always asks: ") + BOLD(str(args.get("command", ""))[:200]))
        if name == "browser" and str(args.get("action") or ("open" if args.get("url") else "read")).lower() in BROWSER_SAFE | {"close"}:
            return True, ""                                           # looking at pages; clicking and typing ask below
        if self.mode == "edits" and name in EDITS and not danger:
            return True, ""
        if self.quiet:
            return False, "sub-agents are read-only"
        if name == "bash":
            print("    " + YEL("run ") + BOLD(args.get("command", "")))
        elif name == "write_file":
            p = _p(self.root, args.get("path", ""))
            old = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
            print("    " + YEL(("overwrite " if old else "create ") + str(args.get("path"))))
            show_diff(str(args.get("path", "")), old, str(args.get("content", "")))
        elif name == "edit_file":
            print("    " + YEL("edit " + str(args.get("path"))))
            show_diff(str(args.get("path", "")), str(args.get("old", "")), str(args.get("new", "")))
        elif name == "browser":
            what = f"element {args.get('n') if args.get('n') is not None else args.get('into') or args.get('text')!r}"
            print("    " + YEL("in the browser: ") + (BOLD("click ") + what if args.get("action") == "click" else
                                                    BOLD("type ") + repr(str(args.get("text", ""))[:80]) + " into " + what
                                                    + (" and press Enter" if args.get("enter") else "")))
        elif name == "http":
            print("    " + YEL("web request: ") + BOLD(str(args.get("method") or "GET").upper()) + " " + str(args.get("url", "")))
        if name == "http" and str(args.get("method") or "GET").upper() in ("GET", "HEAD"):
            return True, ""                              # reading a page/API is allowed, like web_fetch
        if name == "sql" and OT is not None and not OT._is_write_sql(args):
            return True, ""                              # SELECT/PRAGMA are read-only
        elif name == "sql":
            print("    " + YEL("database write: ") + str(args.get("query", ""))[:120])
        if not sys.stdin.isatty():
            return False, "not a terminal; use --yes"
        try:
            a = input("    " + OCEAN("allow? ") + DIM("[y]es  [n]o  [a]lways this session  ")
                      + ("" if danger else DIM("[!] approve everything from now on  ")) + OCEAN("› ")).strip().lower()
        except EOFError:
            return False, "no answer"
        if a.startswith("!") and not danger:            # v0.9 owner: approve once, never asked again (saved)
            self.mode = "yes"
            self.cfg["auto_approve"] = True
            save_cfg(self.cfg)
            print("    " + GREEN("✓ approved for good. Ocean Code won't ask again (") + DIM("/permissions ask") + GREEN(" turns asking back on).")
                  + DIM(" Deny rules and data-destroying commands still ask."))
            return True, ""
        if a.startswith("a") and not danger:
            self.always.add(name)
            return True, ""
        return (True, "") if a.startswith("y") else (False, "the user said no")

    # ---------- context
    def budget(self, ep):
        # v3.7 (owner: "cut the tokens in half"): on big-window brains (the 550B, ctx 32k) keep far less history so the
        # resent prompt is ~half; small-window brains keep the old headroom so the system prompt still fits.
        ctx = int(ep.get("ctx", 4096))
        factor = float(self.cfg.get("ctx_factor", 1.6)) if ctx >= 12000 else 3.0
        return max(4000, int((ctx - int(ep.get("max_tokens", 1024))) * factor))

    def _harvest_before_drop(self):
        """2026-12-10 (owner: "drop old turn unless we can actively learn from them"): fit() is about to pop
        msgs[1] for good. If msgs[1]/msgs[2] is a (user, assistant) pair where the assistant made a tool call
        that didn't error, record it as a lesson before it's gone -- same learn_record() the mission-end path
        already uses, just triggered by context pressure instead of a finished mission. Never raises: learning
        from a dropped turn must never be the reason a long session breaks."""
        if len(self.msgs) < 3:
            return
        u, a = self.msgs[1], self.msgs[2]
        if u.get("role") != "user" or a.get("role") != "assistant":
            return
        try:
            call, _ = parse_tool(a.get("content", ""))
            if not call or "error" in call:
                return
            key, _, _ = self.brains.resolve(self.brain)
            learn_record([u, a], key, self.brains.last.get("label") or self.brain, source="auto_compact")
        except Exception:  # noqa: BLE001
            pass

    def fit(self, ep):
        """Squeeze the conversation into the brain's window: shorten old tool results first, then drop the oldest turns."""
        lim = self.budget(ep)
        size = lambda: sum(len(m["content"]) for m in self.msgs)          # noqa: E731
        for m in self.msgs[1:-4]:
            if size() <= lim:
                return
            if m["role"] == "user" and m["content"].startswith("TOOL RESULT") and len(m["content"]) > 300:
                m["content"] = m["content"][:240] + "\n... (older output trimmed)"
        while size() > lim and len(self.msgs) > 3:
            self._harvest_before_drop()
            self.msgs.pop(1)
        if size() > lim:                                                   # one huge message: cut its middle
            m = self.msgs[-1]
            keep = max(500, lim - sum(len(x["content"]) for x in self.msgs[:-1]))
            m["content"] = m["content"][:keep // 2] + "\n... (cut to fit) ...\n" + m["content"][-keep // 2:]

    def compact(self):
        if len(self.msgs) < 5:
            self.say(DIM("  nothing to compact"))
            return
        convo = "\n".join(f"{m['role']}: {m['content'][:600]}" for m in self.msgs[1:])[-9000:]
        try:
            key, ep, _ = self.brains.resolve(self.brain)
            sp = Spinner("compacting").start()
            try:
                summary, _, _ = self.brains.chat(ep, [{"role": "user", "content": "Summarize this coding session for yourself in under "
                                                       "200 words: the goal, files touched, what is done, what is left.\n\n" + convo}])
            finally:
                sp.stop()
        except ModelError as e:
            self.say(RED(f"  can't compact: {e}"))
            return
        self.msgs = self.msgs[:1] + [{"role": "user", "content": "Summary of our session so far:\n" + summary.strip()},
                                     {"role": "assistant", "content": "Got it. Continuing from there."}]
        self.say(GREEN("  compacted") + DIM(f" ({len(summary)} chars kept)"))
        self.save()

    # ---------- a stronger brain takes over when this one is going in circles (auto only)
    LADDER = ["free", "fast", "max", "claude"]

    def stronger(self, key):
        """The next stronger brain that is ready now, or None. Only in auto: a brain you picked yourself is never swapped."""
        if self.brain != "auto" or key not in self.LADDER or self.quiet:
            return None
        sp = speed_load()
        for n in self.LADDER[self.LADDER.index(key) + 1:]:
            if self.brains.ready(n) and (sp.get(n) or {}).get("ok", True):
                return n
        return None

    # ---------- one user turn
    def _call_brain(self, ep, key, sp, on_text):
        """Runs the model call in a helper thread so Ctrl+C stops it at once, even while a GPU is still waking."""
        cancel = threading.Event()
        res = {}

        def on_wait(sec, err):
            sp.label = f"GPU waking {sec}s"

        def work():
            try:
                res["v"] = self.brains.chat_step(ep, self.msgs, on_text=lambda t: None if cancel.is_set() else on_text(t),
                                            on_wait=on_wait, stop=cancel)
            except BaseException as e:  # noqa: BLE001
                res["e"] = e
        th = threading.Thread(target=work, daemon=True)
        th.start()
        try:
            while th.is_alive():
                th.join(0.1)
        except KeyboardInterrupt:
            cancel.set()
            raise
        if "e" in res:
            raise res["e"]
        return res["v"]

    def turn(self, user_text):
        self._seen, self._last_result = {}, {}         # v1.3 loop guard: per task
        self._writes = {}                                # v3.0: write-count per path, to break rewrite loops
        self._warned_cold = False                        # v2.0.1: the cold-GPU notice, once per task
        tok0 = self.tokens["in"] + self.tokens["out"]    # v3.0: per-turn token budget, to stop runaway burn
        hint, ids = recall(user_text) if self.recall_on else ("", [])
        if hint:
            self.say(DIM(f"  (recalled {len(ids)} verified lesson{'s' * (len(ids) != 1)} from your own past work)"))
            self.proof.sign("recall", {"lessons": ids, "request_sha256": _sha(user_text)})
        self.msgs.append({"role": "user", "content": user_text + hint})
        trace = [{"role": "user", "content": user_text}]
        if not self.quiet:
            deck("user", text=user_text[:500])
        acted, nudges, final, last_sig, repeats, edited, warned, verified = False, 0, "", None, 0, False, 0, False
        checks, check_ok = 0, False
        handed, proof_asked = False, False
        t_turn = time.time()
        key = ep = None
        step = 0
        set_activity(step=0, what="reading your request")
        while step < MAX_STEPS:
            step += 1
            set_activity(step=step)
            try:
                if key is None or self.brain == "auto" and step == 1:
                    key, ep, why = self.brains.resolve(self.brain)
            except ModelError as e:
                self.say(RED(f"  {e}"))
                if len(trace) == 1:
                    self.msgs.pop()
                return ""
            self.fit(ep)
            if step == 1 and ep.get("paid") and not self._warned_cold:   # v2.0.1: tell the truth up front, even with -p
                self._warned_cold = True
                try:
                    state = self.brains.gpu_state(ep, again_s=0)
                except Exception:  # noqa: BLE001
                    state = "?"
                if state != "ready":
                    self.say(YEL(f"  ⏳ {ep.get('label', 'the GPU brain')} is not warm (state: {state}). First answer can take a "
                                 "while as the GPU wakes; if RunPod is out of credit it won't start. /brain free or /gpu <url> for a "
                                 "free GPU."))
            t0 = time.time()
            sp = Spinner(who="Claude" if key == "claude" else "Ocean Blue")
            if key == "free":
                sp.label = "free CPU brain, slower"
            if not self.quiet:
                sp.start()
            st = {"buf": "", "head": False, "hidden": False, "code": False, "tool": None, "shown": 0}

            def emit(line, st=st, sp=sp):
                s = line.strip()
                first = s.split(" ", 1)[0] if s else ""
                if (re.match(r"```\s*(tool|json)\b", s) or s.startswith("TOOL RESULT")
                        or (s.startswith("{") and '"tool"' in s) or (first in TOOLS and "{" in s)):
                    st["hidden"] = True                          # the tool call itself: shown as a tool line instead
                    if st["head"] and not self.quiet:
                        sp.word, sp.on = "Composing a tool call", False
                        sp.fixed = True
                        sp.start()
                    return
                if not st["head"]:
                    if not s:
                        return
                    sp.stop()
                    st["head"] = True
                    sys.stdout.write("\n" + OCEAN(DOT) + " " + md_line(line.lstrip(), st) + "\n")
                else:
                    sys.stdout.write("  " + md_line(line, st) + "\n")
                sys.stdout.flush()

            def live_code(st=st, sp=sp):
                """v0.8: show the code of a tool call while it is still being written (terminal + deck)."""
                if DK is None:
                    return
                path, code = DK.partial_code(st["tool"])
                if code is None:
                    return
                if time.time() - st.get("deck_t", 0) > 0.25:
                    deck("code", file=path, text=code)
                    st["deck_t"] = time.time()
                if self.quiet:
                    return
                done = code.split("\n")[:-1]                     # only finished lines; the last one is still being typed
                if len(done) > st["shown"]:
                    if not st["shown"]:
                        sp.stop()
                        sys.stdout.write("\n" + FOAM(DOT) + " " + BOLD("Writing") + " " + FOAM(path or "code") + DIM(" (live)") + "\n")
                    for i in range(st["shown"], len(done)):
                        sys.stdout.write("  " + DIM(f"{i + 1:>4} ") + DEEP("│ ") + FOAM(done[i][:ui_width() - 10]) + "\n")
                    sys.stdout.flush()
                    st["shown"] = len(done)

            def on_text(chunk, st=st, sp=sp, emit=emit):
                sp.tokens += max(1, len(chunk) // 4)
                if st["hidden"]:                                  # inside a tool call: stream its code live
                    st["tool"] = st["tool"] + chunk if st["tool"] is not None else st["buf"] + chunk
                    live_code()
                    return
                if self.quiet:
                    return
                st["buf"] += chunk
                while "\n" in st["buf"] and not st["hidden"]:
                    line, st["buf"] = st["buf"].split("\n", 1)
                    emit(line)
                if st["hidden"] and st["tool"] is None:
                    st["tool"] = st["buf"]
                    live_code()
            try:
                text, usage, brain_name = self._call_brain(ep, key, sp, on_text)
            except ModelError as e:
                sp.stop()
                # auto mode: a stuck GPU, or Claude out of credit / key refused / down -> skip that brain for 10 minutes
                if self.brain == "auto" and key != "free" and (isinstance(e, StuckError) or key == "claude"):
                    self.brains.stuck_until[key] = time.time() + 600
                    nxt = "the Ocean Blue GPU brain" if key == "claude" and self.brains.ready("fast") else "the free CPU brain"
                    speed_save({key: {"ok": False, "why": str(e)[:160], "t": time.time()}})
                    self.say(YEL(f"\n  {e}. Switching to {nxt} for 10 minutes."))
                    key = None
                    step -= 1
                    continue
                if not isinstance(e, StuckError):
                    self.say(RED(f"\n  model error: {e}"))
                    if len(trace) == 1:
                        self.msgs.pop()
                    return ""
                self.say(RED(f"\n  {e}. Try again, or /brain auto to fall back by itself."))
                if len(trace) == 1:
                    self.msgs.pop()
                return ""
            except ModelError as e:
                sp.stop()
                self.say(RED(f"\n  model error: {e}"))
                if len(trace) == 1:
                    self.msgs.pop()
                return ""
            except KeyboardInterrupt:
                sp.stop()
                raise
            if not st["hidden"] and st["buf"].strip() and not self.quiet:
                emit(st["buf"])
            sp.stop()
            dt = time.time() - t0
            if ep.get("paid"):
                self.brains.gpu_s += dt
            self.brains.last = {"key": key, "label": ep.get("label"), "brain": brain_name, "s": round(dt, 1)}
            if usage.get("prompt_tokens") or usage.get("completion_tokens"):
                self.tokens["in"] += int(usage.get("prompt_tokens") or 0)
                self.tokens["out"] += int(usage.get("completion_tokens") or 0)
            else:                                                   # streamed without usage: estimate (about 4 chars a token)
                self.tokens["in"] += sum(len(m["content"]) for m in self.msgs) // 4
                self.tokens["out"] += len(text) // 4
            deck("tokens", total=self.tokens["in"] + self.tokens["out"], brain=ep.get("label", ""))
            # v3.0 token budget: stop a runaway task instead of burning tokens (the 12-08 install loop hit ~600k)
            # v3.7 (owner: "when it learns it earns tokens"): the budget GROWS with how much Ocean Code has learned —
            # every verified lesson adds headroom, so a well-taught agent is trusted with longer missions.
            cap = int(self.cfg.get("turn_token_cap", 140000)) + int(_INFRA.get("lessons_learned", 0)) * 4000
            if cap and (self.tokens["in"] + self.tokens["out"] - tok0) > cap and not self.depth:
                self.say(YEL(f"\n  ⚠ stopped: this task used over {cap:,} tokens without finishing. It's likely stuck. "
                             "Try a smaller step, /clear to reset, or a stronger brain. Nothing was left half-written that a rerun can't redo."))
                warned = 99
                final = text
                break
            call, pre = parse_tool(text)
            pending = []
            fell_back = bool(call and call.get("tool") == "bash" and not TOOL_RE.search(text) and first_json_obj(text) is None)
            if (call is None or fell_back) and not self.quiet:
                rescued = rescue_calls(FAKE_RESULT.split(text)[0])
                if rescued:                                   # v0.9: its code blocks become the real writes + the run
                    self.say(DIM(f"  (Ocean Blue wrote {sum(c['tool'] == 'write_file' for c in rescued)} file(s) as code blocks; "
                                 "Ocean Code is saving them for real and running what it asked to run)"))
                    call, pending = rescued[0], rescued[1:]
            text = FAKE_RESULT.split(text)[0]
            self.msgs.append({"role": "assistant", "content": text})
            trace.append({"role": "assistant", "content": text})
            proved = any(re.search(r"TOOL RESULT[^\n]*:\nexit 0", m.get("content", "")) for m in trace)
            if (call is None and not self.quiet and nudges < 3 and re.search(
                    r"(?i)\b(all tests? pass(ed)?|tests? (have |all )?pass(ed)?|test passed|everything (works|passes))\b", text)
                    and not proved):
                nudges += 1                                   # v0.9 lie detector: "tests pass" only counts after a real run
                self.say(YEL("  (Ocean Blue says the tests pass, but no command in this task showed that; asking it to run them)"))
                chk = ("You said the tests pass, but no command has run in this task that shows it. Nothing counts until it "
                       "runs: use the bash tool to run the tests now, and report the real output.")
                self.msgs.append({"role": "user", "content": chk})
                trace.append({"role": "user", "content": chk})
                continue
            claims = re.search(r"\b(fixed|works now|now prints|the output is|bug is fixed|I (?:have )?(?:changed|updated|edited|ran))\b", text, re.I)
            if call is None and nudges < 2 and not acted and ("```" in text or claims) and not self.quiet:
                nudges += 1
                self.say(DIM("  (no tool was used, so nothing changed yet; asking Ocean Blue to use one)"))
                nudge = ("Nothing has been changed or run yet: code in your reply does nothing. "
                         "Use a ```tool block (edit_file / write_file to change files, bash to run), one per reply.")
                self.msgs.append({"role": "user", "content": nudge})
                trace.append({"role": "user", "content": nudge})
                continue
            if not st["head"] and pre and not self.quiet:
                print("\n" + OCEAN(DOT) + " " + pre)
            says_edit = re.search(r"\b(has been|have been|was|I(?:'ve| have)?)\s+(updated|fixed|changed|modified|edited|corrected)\b", pre if call else text, re.I)
            if says_edit and not edited and warned < 2 and not self.quiet and (call is None or call.get("tool") not in EDITS):
                warned += 1
                self.say(YEL("  (Ocean Blue says it changed a file, but no edit was made; telling it)"))
                if call is None:
                    chk = ("Check: you said a file was changed, but NO edit_file or write_file "
                           "call has run in this task, so the file is unchanged. Make the edit with a ```tool block now.")
                    self.msgs.append({"role": "user", "content": chk})
                    trace.append({"role": "user", "content": chk})
                    continue
            if call is None:
                if says_edit and not edited and not self.quiet:
                    self.say(YEL("  ⚠ Ocean Blue said it changed files, but it made no edit. Nothing on disk changed."))
                    warned = 99
                if (edited and not verified and not self.verify_cmd and not proof_asked and warned < 99
                        and not self.quiet and not self.depth and self.cfg.get("prove", True)):
                    # it changed files and is about to say "done" with nothing run since: make it prove the change once
                    proof_asked = True
                    self.say(DIM("  (files changed but nothing was run to prove it; asking for one check)"))
                    chk = ("Before you finish: you changed files in this task, but no command has run successfully since. "
                           "Run ONE command now that proves the change works (run the program, a test, or a syntax check) "
                           "with the bash tool. If nothing can be run here, say exactly why in one line.")
                    self.msgs.append({"role": "user", "content": chk})
                    trace.append({"role": "user", "content": chk})
                    continue
                if edited and not self.verify_cmd and self.cfg.get("auto_verify") is not False:
                    self.verify_cmd = auto_verify_cmd(self.root)      # tests it just wrote count too (never replaces a set check)
                if self.verify_cmd and edited and not check_ok and not self.quiet and not self.depth:
                    # the user's own check (their tests) runs by itself after edits; a failure goes back to the model
                    checks += 1
                    self.say("\n" + FOAM(DOT) + " " + BOLD("Check") + DIM("(") + self.verify_cmd[:100] + DIM(")"))
                    res = t_bash(self.root, {"command": self.verify_cmd, "timeout": 300})
                    self.show_result("bash", {}, res, None)
                    check_ok = res.startswith("exit 0")
                    self.proof.sign("check", {"command_sha256": _sha(self.verify_cmd), "result_sha256": _sha(res), "ok": check_ok})
                    if check_ok:
                        verified = True
                    elif checks <= 2:
                        chk = ("AUTOMATIC CHECK FAILED. After your edits the user's check command `" + self.verify_cmd
                               + "` was run and did not pass:\n" + res[:3000] + "\n\nThe task is not done. Find the cause, "
                               "fix it with tools, and stop only when it would pass.")
                        self.msgs.append({"role": "user", "content": chk})
                        trace.append({"role": "user", "content": chk[:1500]})
                        continue
                    else:
                        up = None if handed else self.stronger(key)
                        if up:
                            handed, checks = True, 0
                            key, ep = up, self.cfg["brains"][up]
                            self.say(YEL(f"  the check still fails after 2 fix attempts; handing the task to a stronger brain ({ep.get('label')})."))
                            chk = ("AUTOMATIC CHECK STILL FAILS after two fix attempts by a smaller model. You are a stronger model "
                                   "taking over. Check command `" + self.verify_cmd + "` output:\n" + res[:3000]
                                   + "\n\nRe-read the files involved before changing anything, find the real cause, and fix it.")
                            self.msgs.append({"role": "user", "content": chk})
                            trace.append({"role": "user", "content": chk[:1500]})
                            continue
                        self.say(YEL("  ⚠ the check still fails after 2 fix attempts; stopping here. The work is NOT verified."))
                        verified, warned = False, 99
                final = text
                break
            if "error" in call:
                result = "ERROR: " + call["error"]
            else:
                sig = json.dumps(call, sort_keys=True)
                repeats = repeats + 1 if sig == last_sig else 0
                last_sig = sig
                # v1.3 (owner 12-08: "it seems to repeat itself; make sure it can never get stuck on one task"):
                # count every call since the last real change (catches A,B,A,B cycles too). A 3rd identical call is NOT run:
                # the old result comes back, and the next forced-JSON step cannot pick that tool, so the model must move on.
                seen = getattr(self, "_seen", {})
                seen[sig] = seen.get(sig, 0) + 1
                self._seen = seen
                prev = getattr(self, "_last_result", {}).get(sig)
                if seen[sig] >= 3 and prev is not None and repeats < 4:
                    self.brains.ban_once = {call.get("tool")}
                    skipped = ("SKIPPED: you already made this exact call " + str(seen[sig] - 1) + " times; nothing changed since, so "
                               "the result is the same:\n" + prev[:1200] + "\n\nNOTE FROM OCEAN CODE: do something DIFFERENT now. "
                               "If the task is done, give the final answer; if not, change the code (edit_file) or try another "
                               "approach. If you are truly stuck, say so plainly.")
                    self.say(DIM("  ⎿ ") + YEL("same step again, skipped") + DIM(" · steering Ocean Blue to a different move"))
                    self.msgs.append({"role": "user", "content": "TOOL RESULT:\n" + skipped})
                    trace.append({"role": "user", "content": "TOOL RESULT:\n" + skipped[:1500]})
                    repeats += 1
                    continue
                if repeats >= 4:
                    up = None if handed else self.stronger(key)
                    if up:
                        handed, repeats, last_sig = True, 0, None
                        key, ep = up, self.cfg["brains"][up]
                        self.say(YEL(f"  Ocean Blue is repeating the same step; handing the task to a stronger brain ({ep.get('label')})."))
                        note = ("TOOL RESULT:\nNOTE FROM OCEAN CODE: a smaller model made this same call five times in a row without "
                                "progress. You are a stronger model taking over the task. Do not repeat that call: re-read what is "
                                "needed, then take a different step.")
                        self.msgs.append({"role": "user", "content": note})
                        trace.append({"role": "user", "content": note})
                        continue
                    self.say(YEL("  Ocean Blue is repeating the same step; stopped. Tell it what to do differently, or /brain max."))
                    warned = 99
                    break
                # v3.4 write/edit-loop breaker: editing the SAME file over and over (the install.ps1 loop + the 12-09
                # task_manager.py loop both burned tokens on huge edit_file blocks that truncated at max_tokens)
                if call.get("tool") in ("write_file", "multi_edit", "edit_file"):
                    wp = str((call.get("args") or {}).get("path", ""))
                    self._writes[wp] = self._writes.get(wp, 0) + 1
                    big = len(json.dumps((call.get("args") or {}))) > 2200    # a whole-file rewrite stuffed into one call
                    if self._writes[wp] >= 3 or (big and self._writes[wp] >= 2):
                        self.brains.ban_once = {"write_file", "multi_edit", "edit_file"}
                        note = ("TOOL RESULT:\nNOTE FROM OCEAN CODE: you have changed " + wp + " " + str(self._writes[wp])
                                + " times and the big block keeps getting cut off. STOP rewriting the whole file. Do ONE of these: "
                                "(a) RUN it with bash to see the real error, then make a SMALL targeted edit of just the broken "
                                "lines; or (b) if it is already correct, give the final answer. Never paste the entire file into "
                                "one edit again — small edits only.")
                        self.say(DIM("  ⎿ ") + YEL("same file edited again (block too big), steering to small edits"))
                        self.msgs.append({"role": "user", "content": note})
                        trace.append({"role": "user", "content": note})
                        continue
                result, did = self.run_tool(call)
                self._last_result = dict(getattr(self, "_last_result", {}), **{sig: result})
                if did and call.get("tool") in EDITS | {"multi_edit", "write_file"}:
                    self._seen = {}                    # a real change: re-running the same check is legitimate again
                acted = acted or did
                edited = edited or (did and call.get("tool") in EDITS)
                if edited and call.get("tool") == "bash" and result.startswith("exit 0"):
                    verified = True
                if says_edit and not edited and call.get("tool") not in EDITS:
                    result += ("\n\nNOTE FROM OCEAN CODE: no file has been edited in this task yet. "
                               "Saying it is updated does not change it; use edit_file.")
                if repeats >= 2:                                    # the same call again and again: break the loop
                    result += ("\n\nNOTE FROM OCEAN CODE: you have made this exact call " + str(repeats + 1) + " times in a row "
                               "and the result has not changed. Repeating it will not help. Read the result above carefully: "
                               "if the task is not done, take a DIFFERENT step (for example edit_file to change the code). "
                               "If you are stuck, say so plainly.")
                if usage.get("finish_reason") == "length" and call.get("tool") in ("write_file", "multi_edit", "edit_file"):
                    result += ("\n\nNOTE FROM OCEAN CODE: your reply was CUT OFF at the output limit, so this file is likely "
                               "INCOMPLETE. Do NOT rewrite the whole file (it will just get cut off again). Instead continue it: "
                               "write the REMAINING lines with write_file and \"append\": true. Write large files in parts this way.")
            if len(result) > MAX_TOOL_OUT:
                result = result[:MAX_TOOL_OUT] + f"\n... (cut, {len(result)} chars total)"
            self.msgs.append({"role": "user", "content": "TOOL RESULT:\n" + result})
            trace.append({"role": "user", "content": "TOOL RESULT:\n" + result[:1500]})
            for pc in pending:                                # v0.9: the rest of a rescued reply, in order, no extra model call
                r2, d2 = self.run_tool(pc)
                acted = acted or d2
                edited = edited or (d2 and pc.get("tool") in EDITS)
                if edited and pc.get("tool") == "bash" and r2.startswith("exit 0"):
                    verified = True
                r2 = r2[:MAX_TOOL_OUT]
                what = pc["args"].get("path") or pc["args"].get("command", "")[:80]
                self.msgs[-1]["content"] += f"\n\nTOOL RESULT ({pc['tool']} {what}):\n" + r2          # one message, in order
                trace[-1]["content"] += f"\n\nTOOL RESULT ({pc['tool']} {what}):\n" + r2[:1500]
            self.save()
        else:
            self.say(YEL(f"  stopped after {MAX_STEPS} steps; say 'continue' to keep going."))
            warned = 99
        self.save()
        if not self.quiet and not self.depth:
            self.last_lesson = learn_record(trace, key, self.brains.last.get("label") or "", verified=verified,
                                            clean=bool(final) and warned < 99 and repeats < 2) if self.learn else None
            self.last_turn = {"steps": step, "verified": bool(verified), "clean": bool(final) and warned < 99}
            if self.last_lesson and verified and self.cfg.get("auto_learn", False) and not self.depth \
                    and os.environ.get("OCEAN_NO_LEARN_PUSH") != "1" and not os.environ.get("OCEAN_HOME"):   # never from tests
                # v1.3 (owner: "learn from the user, across every CLI session"): a proven task goes to the trainer on its
                # own, in the background (research folds it into the training export; the user never has to /learn push)
                threading.Thread(target=lambda: learn_push(self.cfg), daemon=True).start()
            last = self.brains.last
            self.proof.sign("answer", {"brain": str(last.get("brain") or last.get("label") or key), "answer_sha256": _sha(final),
                                       "steps": step, "verified": bool(verified), "check_passed": bool(check_ok)})
            bits = [f"{last.get('brain') or last.get('label', '')}", f"{time.time() - t_turn:.1f}s",
                    f"{self.tokens['in'] + self.tokens['out']:,} tok"]
            if check_ok:
                bits.append("✓ check passed")
            if self.proof.n:
                bits.append(f"signed ×{self.proof.n}")
            if verified and self.last_lesson:
                bits.append("✓ verified, saved as a lesson")
            if self.brains.gpu_s:
                bits.append(f"GPU {self.brains.gpu_s:.0f}s")
            if self.brains.cost_usd:
                bits.append(f"Claude ${self.brains.cost_usd:.3f} this session")
            print(rule(" · ".join(b for b in bits if b)))
            deck("answer", text=re.sub(r"\s+", " ", final or "")[:600])
            deck("status", word="standing by")
        return final

    # ---------- v1.0 SUPER AGENT: plan -> act -> verify -> self-critique -> fix -> seal
    SUPER_PLAN = "[plan: Ocean Code Cloud]"
    SUPER_CRIT = "[self-check: Ocean Code Cloud]"
    ACTION = re.compile(r"\b(fix|build|make|write|add|create|change|edit|refactor|run|test|update|implement|install|delete|remove|"
                        r"rename|move|debug|deploy|ship|upgrade|convert|generate|set ?up)\b", re.I)

    def _side_call(self, system, user, max_tokens=400):
        """One short call outside the conversation (plan / critique). Returns '' when no brain answers."""
        try:
            key, ep, _ = self.brains.resolve(self.brain)
            if ep.get("provider") == "oceancloud":       # v1.5: plan + self-check prompts live on the gateway
                if system == self.SUPER_PLAN:
                    g = re.search(r"Goal: (.*?)\n\nProject map:\n(.*)", user, re.S)
                    d = self.brains.cloud_post(ep, "/plan", {"goal": g.group(1) if g else user, "map": g.group(2) if g else ""})
                    return "\n".join(f"{i}. {st}" for i, st in enumerate(d.get("steps") or [], 1))
                if system == self.SUPER_CRIT:
                    g = re.search(r"GOAL:\n(.*?)\n\nRECENT STEPS AND RESULTS:\n(.*?)\n\nFINAL ANSWER:\n(.*)", user, re.S)
                    d = self.brains.cloud_post(ep, "/critique", {"goal": g.group(1), "evidence": g.group(2), "final": g.group(3)} if g
                                               else {"goal": user, "evidence": "", "final": ""})
                    return f"VERDICT: {d.get('verdict')}\nWHY: {d.get('why')}"
                d = self.brains.cloud_post(ep, "/chat", {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                                                         "max_tokens": max_tokens})
                return (d.get("text") or "").strip()
            ep2 = dict(ep, max_tokens=min(int(ep.get("max_tokens") or 900), max_tokens))
            text, usage, _ = self.brains.chat(ep2, [{"role": "system", "content": system}, {"role": "user", "content": user}])
        except (ModelError, OSError) as e:
            self.say(DIM(f"  ⎿ super: {str(e)[:120]}"))
            return ""
        u = usage or {}
        self.tokens["in"] += int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
        self.tokens["out"] += int(u.get("completion_tokens") or u.get("output_tokens") or 0)
        return (text or "").strip()

    def _evidence(self, since, budget=3500):
        out = []
        for m in self.msgs[since:][-16:]:
            c = m.get("content")
            c = c if isinstance(c, str) else json.dumps(c)[:600]
            out.append(f"[{m.get('role')}] {re.sub(r'\s+', ' ', c)[:420]}")
        return "\n".join(out)[-budget:]

    @staticmethod
    def parse_verdict(text):
        v = re.search(r"VERDICT\s*:\s*(PASS|FAIL)", text or "", re.I)
        w = re.search(r"WHY\s*:\s*(.+)", text or "", re.I | re.S)
        return (v.group(1).upper() if v else "UNCHECKED"), re.sub(r"\s+", " ", (w.group(1) if w else text or "")).strip()[:400]

    CODE_EXT = r"py|js|ts|tsx|jsx|html|css|sh|go|rs|java|rb|php|c|cpp|h|md|toml|yaml|yml"
    TEST_WORDS = re.compile(r"\b(tests?|pytest|unit ?tests?|test suite)\b", re.I)

    def deliverables_gap(self, goal, since):
        """v1.7 (acceptance job 1, 12-08: "Done · verified" with test_todo.py never written and no test ever run).
        A check that does not depend on the model: every code file the goal names must exist, and when the goal asks for
        tests, a test command must have passed after the last edit. Returns what is missing, or ''."""
        names = sorted(set(re.findall(r"\b([\w./-]+\.(?:" + self.CODE_EXT + r"))\b", goal)))
        missing = [n for n in names if not os.path.exists(_p(self.root, n))]
        problems = []
        if missing:
            problems.append("these files the task asked for do not exist yet: " + ", ".join(missing))
        if self.TEST_WORDS.search(goal):
            calls, results = [], []
            for m in self.msgs[since:]:
                c = str(m.get("content", ""))
                if m.get("role") == "assistant":
                    for t in re.findall(r'"tool":\s*"(\w+)",\s*"args":\s*(\{.*?\})\}', c, re.S):
                        calls.append(t)
                elif c.startswith("TOOL RESULT"):
                    results.append(c)
            last_edit = max((i for i, (t, _) in enumerate(calls) if t in ("write_file", "edit_file", "multi_edit")), default=-1)
            ran_tests = any(t == "bash" and re.search(r"pytest|unittest|test_|\btest\b|npm test|go test|cargo test", a)
                            for i, (t, a) in enumerate(calls) if i > last_edit)
            passed = any(re.search(r"^TOOL RESULT:\s*\nexit 0", r) and re.search(r"pass|ok\b|\d+ passed", r, re.I) for r in results[-3:])
            if not (ran_tests and passed):
                problems.append("the task asked for tests, but no test run has passed after the last change: write the tests "
                                "(if missing) and run them (for example: python -m pytest -q)")
        return "; ".join(problems)

    def super_turn(self, goal, rounds=2):
        """The super agent around turn(). Questions and chat go straight to turn(); tasks get the full loop."""
        if not self.ACTION.search(goal) or len(goal.split()) < 3:
            return self.turn(goal)
        t0, since = time.time(), len(self.msgs)
        if THEME != "code":
            self.say("\n" + rule("MISSION"))
        plan = self._side_call(self.SUPER_PLAN, f"Goal: {goal}\n\nProject map:\n{repo_map(self.root, budget=700) or '(empty folder)'}", 320)
        steps = [re.sub(r"^\s*\d+[.)]\s*", "", ln).strip() for ln in plan.splitlines() if re.match(r"^\s*\d+[.)]\s*\S", ln)][:6]
        rm = re.search(r"ROUTE:\s*(.+)", plan)              # v3.2 Harvey Law: the chosen highest-value route
        route = re.sub(r"\s+", " ", rm.group(1)).strip()[:ui_width() - 14] if rm else ""
        if route:
            self.say(OCEAN(DOT) + " " + BOLD("Route ") + GRAY("(Harvey Law)") + "\n" + GRAY("  ⎿  ") + FOAM(route))
        if steps and THEME == "code":      # v1.4: a checklist, like a coding agent's todo list
            self.say(OCEAN(DOT) + " " + BOLD("Plan"))
            for i, st in enumerate(steps):
                self.say(GRAY("  ⎿  " if i == 0 else "     ") + GRAY("☐ ") + st[:ui_width() - 12])
        elif steps:
            self.say(box([BOLD(OCEAN("MISSION PLAN"))] + [FOAM(f"{i}.") + " " + st[:ui_width() - 10] for i, st in enumerate(steps, 1)],
                         color=DEEP))
        task = goal + ("\n\nYour plan (follow it, and finish by proving it works):\n" + "\n".join(f"{i}. {st}" for i, st in enumerate(steps, 1))
                       if steps else "")
        if HUDM is not None and HUDM.HUD_ is not None:
            HUDM.HUD_.mission_start(len(steps))
        final = self.turn(task)
        verdict, why, k = "UNCHECKED", "", 0
        for k in range(rounds + 1):
            if self.stop.is_set():
                break
            crit = self._side_call(self.SUPER_CRIT, f"GOAL:\n{goal}\n\nRECENT STEPS AND RESULTS:\n{self._evidence(since)}\n\n"
                                                    f"FINAL ANSWER:\n{(final or '')[:1500]}", 220)
            verdict, why = self.parse_verdict(crit)
            gate = self.deliverables_gap(goal, since)
            if gate:                                   # v1.7: the model's self-check can't overrule missing work
                verdict, why = "FAIL", gate
            tag = GREEN("PASS") if verdict == "PASS" else (RED("FAIL") if verdict == "FAIL" else YEL("UNCHECKED"))
            if THEME == "code":
                self.say(OCEAN(DOT) + " " + BOLD("Self-check ") + tag + GRAY("\n  ⎿  " + why[:ui_width() - 8]))
            else:
                self.say("  " + DOT + " " + BOLD("SELF-CRITIQUE ") + tag + DIM("  " + why[:ui_width() - 24]))
            if verdict != "FAIL" or k == rounds:
                break
            if self.mode != "yes" and sys.stdin.isatty():                      # 12-10 fix: don't auto-spend a cloud retry
                try:
                    a = input("    " + OCEAN("allow? ") + DIM("self-check failed, spend another fix round on the cloud brain? [y]es [n]o ")
                              + OCEAN("\u203a ")).strip().lower()
                except EOFError:
                    a = "n"
                if not a.startswith("y"):
                    self.say(DIM("  \u23bf stopped: declined another fix round"))
                    break
            self.say(OCEAN(DOT) + " " + BOLD("Fixing what the self-check found") if THEME == "code" else rule(f"FIX ROUND {k + 1}"))
            final = self.turn(f"A strict reviewer checked your work and says it is NOT done yet:\n{why}\n"
                              "Fix exactly that, then prove it works by running it.")
        secs = round(time.time() - t0, 1)
        if HUDM is not None and HUDM.HUD_ is not None:
            HUDM.HUD_.mission_end(verdict)
            HUDM.HUD_.draw(self)
        if self.proof.on:
            try:
                self.proof.sign("super", {"goal": goal[:300], "plan": steps, "verdict": verdict, "fix_rounds": k, "s": secs})
            except Exception:  # noqa: BLE001
                pass
        self.self_review(goal, final, verdict, why, k, secs, since)
        self.roadmap_save(goal, steps, verdict, route)    # v3.3: persist the roadmap toward the goal
        col_ = GREEN if verdict == "PASS" else (RED if verdict == "FAIL" else YEL)
        did = self.what_i_did(since)                      # v3.2 (owner: "explain what it just did")
        if did:
            self.say(OCEAN(DOT) + " " + BOLD("What I did"))
            for line in did:
                self.say(GRAY("  ⎿  ") + line)
        if THEME == "code":
            if steps and verdict == "PASS":           # v1.6: the plan ticks off once the self-check has proven the work
                self.say(OCEAN(DOT) + " " + BOLD("Plan"))
                for i, st in enumerate(steps):
                    self.say(GRAY("  ⎿  " if i == 0 else "     ") + GREEN("☒ ") + GRAY(st[:ui_width() - 12]))
            self.say(OCEAN(DOT) + " " + BOLD("Done") + GRAY(" · ") + col_({"PASS": "verified", "FAIL": "not verified"}.get(verdict, "unchecked"))
                     + GRAY(f" · {k} fix{'es' if k != 1 else ''} · {secs}s · {self.brains.last.get('label') or self.brain}"
                            + (" · signed" if self.proof.on else "")))
            return final
        self.say(box([BOLD(OCEAN("AFTER-ACTION REPORT")),
                      DIM("verdict  ") + col_(verdict) + DIM(f"   ·  fix rounds {k}  ·  {secs}s  ·  brain {self.brains.last.get('label') or self.brain}"),
                      DIM("proof    ") + ("signed (AgentProof) · /proof" if self.proof.on else DIM("off"))], color=DEEP))
        return final

    def roadmap_save(self, goal, steps, verdict, route=""):
        """v3.3 (owner: 'build itself a roadmap to accomplish the user's goals'). Persist the goal, the chosen route and
        the milestones with their done-state, per project, so Ocean Code can resume toward the original goal next time."""
        if not steps or self.depth:
            return
        p = _roadmap_path(self.root)
        try:
            old = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        done_prev = {m["text"]: m.get("done") for m in old.get("milestones", [])} if old.get("goal") == goal else {}
        rm = {"goal": goal, "route": route, "project": self.root, "updated": int(time.time()),
              "milestones": [{"text": st, "done": bool(done_prev.get(st)) or verdict == "PASS"} for st in steps],
              "verdict": verdict, "version": VERSION}
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            json.dump(rm, open(p, "w", encoding="utf-8"), indent=1)
        except OSError:
            pass

    def what_i_did(self, since):
        """v3.2 (owner: 'make Ocean Code explain what it just did'). A plain recap built from the real tool steps —
        files created/edited and commands run with their exit — not from the model's say-so."""
        edits, runs = [], []
        for m in self.msgs[since:]:
            c = str(m.get("content", ""))
            if m.get("role") == "assistant":
                for tool, args in re.findall(r'"tool":\s*"(\w+)",\s*"args":\s*(\{.*?\})', c, re.S):
                    try:
                        a = json.loads(args)
                    except ValueError:
                        continue
                    if tool in ("write_file", "edit_file", "multi_edit") and a.get("path"):
                        edits.append(a["path"])
                    elif tool == "bash" and a.get("command"):
                        runs.append(re.sub(r"\s+", " ", a["command"]).strip()[:70])
        out = []
        if edits:
            seen = list(dict.fromkeys(edits))
            out.append(FOAM(f"changed {len(seen)} file" + ("s" if len(seen) != 1 else "")) + GRAY(": " + ", ".join(seen[:6])))
        for cmd in list(dict.fromkeys(runs))[:4]:
            out.append(GRAY("ran ") + cmd)
        return out[:7]

    def self_review(self, goal, final, verdict, why, fix_rounds, secs, since):
        """v2.0 (owner: "a self-critique system per answer that learns from its own output and AgentProof receipts").
        Records a signed receipt of the self-check for EVERY answer, keeps a rolling self-score, and — the learning part —
        when the reviewer caught something and a later fix round made it PASS, stores that as a correction lesson the CLI
        recalls next time. No extra model call: it reuses the critique already computed, so it adds no latency."""
        rec = {"t": int(time.time()), "goal": goal[:200], "verdict": verdict, "why": why[:300], "fix_rounds": fix_rounds,
               "secs": secs, "brain": self.brains.last.get("label") or self.brain, "session": self.id}
        try:
            rec["receipt"] = self.proof.sign("self_review", {"goal_sha256": _sha(goal), "verdict": verdict,
                                                             "why_sha256": _sha(why), "answer_sha256": _sha(final or ""),
                                                             "fix_rounds": fix_rounds}) if self.proof.on else None
        except Exception:  # noqa: BLE001
            rec["receipt"] = None
        _jl_add(os.path.join(HOME, "self_review.jsonl"), rec)
        # the correction becomes a lesson only when it is real: the reviewer said FAIL, a fix round ran, and it ended verified
        if verdict == "PASS" and fix_rounds > 0 and why and self.learn and not os.environ.get("OCEAN_HOME"):
            trace = [{"role": "user", "content": goal},
                     {"role": "user", "content": "SELF-REVIEW caught: " + why},
                     {"role": "assistant", "content": (final or "")[:1500]}]
            try:
                learn_record(trace, None, self.brains.last.get("label") or "", verified=True, clean=True, rating=1,
                             source="self_review")
            except Exception:  # noqa: BLE001
                pass
        return rec

    def run_tool(self, call):
        if HUDM is not None and HUDM.HUD_ is not None and not self.depth:
            HUDM.HUD_.step_done()
        name, args = call.get("tool"), call.get("args") or {}
        if not isinstance(args, dict):
            return "ERROR: args must be an object", False
        fn = TOOLS.get(name)
        if self.quiet and name not in READ_ONLY:
            return f"ERROR: sub-agents may only use {', '.join(sorted(READ_ONLY))}", False
        summary = args.get("path") or args.get("pattern") or args.get("command") or args.get("url") or args.get("name") or args.get("prompt") or ""
        if name == "browser":
            summary = " ".join(str(x) for x in (args.get("action") or "open", args.get("url") or "",
                                                 "" if args.get("n") is None else f"[{args.get('n')}]") if x)
        if not self.depth:
            set_activity(what=f"{NICE.get(name, str(name))} {str(summary)[:60]}".strip())
        if name != "todo":
            self.say("\n" + FOAM(DOT) + " " + BOLD(NICE.get(name, str(name))) + DIM("(") + str(summary)[:100] + DIM(")"))
            deck("tool", name=NICE.get(name, str(name)), args=str(summary)[:160])
        if not fn:
            return f"ERROR: unknown tool {name!r}. Tools: {', '.join(TOOLS)}", False
        ok, why = self.allowed(name, args)
        if not ok:
            self.say("  " + DEEP("⎿ ") + RED("✗ " + why))
            return f"NOT ALLOWED ({why}). Do not retry it; ask the user what to do instead.", False
        payload = {"tool": name, "args": args, "cwd": self.root}
        rc, msg = run_hooks(self.settings["hooks"]["pre_tool"], payload, self.root)
        if rc:
            self.say("  " + DEEP("⎿ ") + RED("✗ hook: " + msg))
            return f"BLOCKED BY HOOK: {msg}", False
        before = None
        if name in EDITS and not self.quiet:
            p = _p(self.root, args.get("path", ""))
            before = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
        if name in ("write_file", "edit_file", "multi_edit") and not self.depth:
            checkpoint_save(self, _p(self.root, args.get("path", "")), name)     # v1.8 time travel: /undo, /rewind
        sp = Spinner(fixed="Running", who="") if name == "bash" and not self.quiet else None
        if sp:
            sp.start()
        try:
            result = fn(self.root, args, self)
        except KeyError as e:
            result = f"ERROR: missing argument {e}"
        except Exception as e:  # noqa: BLE001
            result = f"ERROR: {type(e).__name__}: {e}"
        finally:
            if sp:
                sp.stop()
        run_hooks(self.settings["hooks"]["post_tool"], dict(payload, result=result[:2000]), self.root)
        self.proof.sign("tool", {"tool": name, "target": str(args.get("path") or "")[:200],
                                 "args_sha256": _sha(json.dumps(args, sort_keys=True, default=str)), "result_sha256": _sha(result),
                                 "ok": not result.startswith(("ERROR", "NOT ALLOWED", "BLOCKED")),
                                 "exit": result.split("\n", 1)[0][:12] if name == "bash" else None})
        if name != "todo" and not self.quiet:
            self.show_result(name, args, result, before)
            deck("result", text=result[:400], ok=not result.startswith(("ERROR", "NOT ALLOWED", "BLOCKED")))
            if name in ("write_file", "edit_file"):
                try:
                    p = _p(self.root, args.get("path", ""))
                    deck("code", file=args.get("path", ""), text=open(p, encoding="utf-8", errors="replace").read()[:60000])
                except OSError:
                    pass
        return result, name in ("edit_file", "write_file", "bash") and not result.startswith("ERROR")

    def show_result(self, name, args, result, before):
        bar = "  " + DEEP("⎿ ")
        lines = result.splitlines() or [""]
        if result.startswith(("ERROR", "NOT ALLOWED", "BLOCKED")):
            print(bar + RED(lines[0][:140]))
            return
        if name in EDITS and before is not None:
            p = _p(self.root, args.get("path", ""))
            after = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
            diff = [d for d in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=1)
                    if not d.startswith(("---", "+++"))]
            add = sum(1 for d in diff if d.startswith("+"))
            rem = sum(1 for d in diff if d.startswith("-"))
            print(bar + f"{'Created' if not before else 'Updated'} {BOLD(str(args.get('path')))} with " + GREEN(f"{add} addition{'s' * (add != 1)}")
                  + " and " + RED(f"{rem} removal{'s' * (rem != 1)}"))
            if self.mode != "ask":                      # in ask mode the diff was already shown before you said yes
                for d in diff[:14]:
                    if d.startswith("@@"):
                        continue
                    print("     " + (GREEN(d) if d.startswith("+") else RED(d) if d.startswith("-") else DIM(d)))
                if len(diff) > 14:
                    print(DIM(f"     … {len(diff) - 14} more"))
            return
        if name == "bash":
            code = lines[0]
            body = [ln for ln in lines[1:] if ln.strip()]
            print(bar + (GREEN(code) if code.startswith("exit 0") else RED(code)))
            for ln in body[:5]:
                print("     " + DIM(ln[:150]))
            if len(body) > 5:
                print(DIM(f"     … {len(body) - 5} more lines"))
            return
        if name == "read_file":
            m = re.search(r"\((\d+) lines\)", lines[0])
            print(bar + DIM(f"Read {m.group(1) if m else '?'} lines"))
            return
        if name in ("grep", "glob", "list_dir"):
            n = 0 if lines[0].startswith("(") else len(lines)
            print(bar + DIM(f"{n} result{'s' * (n != 1)}"))
            return
        print(bar + DIM(lines[0][:140]))


NICE = {"read_file": "Read", "list_dir": "List", "glob": "Find", "grep": "Search", "write_file": "Write", "edit_file": "Update",
        "bash": "Run", "web_fetch": "Fetch", "todo": "Plan", "task": "Agent", "read_skill": "Skill", "browser": "Browser",
        "web_search": "Search", "multi_edit": "Edit", "mcp": "MCP", "location": "Where", "http": "HTTP", "net": "Net", "sql": "SQL"}


# ================================================================ learning: Ocean Blue trains on YOUR work
LEARN_DIR = os.path.join(HOME, "learn")
LEARN_DEST = os.environ.get("OCEAN_LEARN_DEST", "")
SECRET_RE = re.compile(r"(rpa_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|nvapi-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
                       r"|xox[bp]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|\"api_key\"\s*:\s*\"[^\"]{12,})")
TRAIN_SYS = ("You are Ocean Code, a coding agent in the user's terminal, powered by Ocean Blue.\n"
             "Work like a careful senior engineer: look before you change, make the smallest change that works, then verify "
             "by running it. Keep replies short.\n\n" + TOOLS_DOC)


def _jl_read(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def _jl_add(path, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


OWN_BRAINS = ("free", "fast", "max", None)


def learn_record(trace, key, label, verified=False, clean=True, rating=0, source="session"):
    """Keeps one finished task as a possible lesson, in the trainer's format ({"messages": [...], "meta": {...}}).
    v2.7 (owner: "train Ocean Blue off my Ocean Code sessions"): VERIFIED sessions from any brain are kept and tagged with
    the teacher, so research can train/distil Blue on your real proven work; unverified ones are kept only from your own
    Blue brains. Anything that looks like a secret is never kept."""
    teacher = key if key in OWN_BRAINS else (f"teacher:{key}")   # e.g. teacher:router (NVIDIA) -> distillation data
    if not (key in OWN_BRAINS or verified) or len(trace) < 2 or trace[-1]["role"] != "assistant":
        return None
    blob = json.dumps(trace, ensure_ascii=False)
    if SECRET_RE.search(blob) or len(trace[-1]["content"]) >= 2490:
        return None
    rid = uuid.uuid4().hex[:12]
    row = {"messages": [{"role": "system", "content": TRAIN_SYS}] + trace,
           "meta": {"source": "ocean_code:" + source, "id": rid, "item": "oc-" + hashlib.sha256(trace[0]["content"].encode()).hexdigest()[:16],
                    "brain": label, "teacher": teacher, "distilled": key not in OWN_BRAINS,
                    "verified": bool(verified), "clean": bool(clean), "rating": rating, "t": round(time.time()),
                    "host": socket.gethostname()}}
    _jl_add(os.path.join(LEARN_DIR, "lessons.jsonl"), row)
    return rid


def learn_rate(rid, rating):
    r = {}
    p = os.path.join(LEARN_DIR, "ratings.json")
    try:
        r = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    r[rid] = rating
    os.makedirs(LEARN_DIR, exist_ok=True)
    json.dump(r, open(p, "w", encoding="utf-8"))


def learn_rows():
    """-> (all rows with ratings applied, kept rows). Kept = rated good, or verified (edit + a passing run) and not rated bad."""
    try:
        ratings = json.load(open(os.path.join(LEARN_DIR, "ratings.json"), encoding="utf-8"))
    except (OSError, ValueError):
        ratings = {}
    rows = _jl_read(os.path.join(LEARN_DIR, "lessons.jsonl"))
    for r in rows:
        m = r.setdefault("meta", {})
        if m.get("id") in ratings:
            m["rating"] = ratings[m["id"]]
    kept = [r for r in rows if r["meta"].get("rating", 0) > 0 or (r["meta"].get("verified") and r["meta"].get("clean")
                                                                  and r["meta"].get("rating", 0) >= 0)]
    return rows, kept


# ---------------------------------------------------------------- recall: your own verified work, shown to the model
_STOP = set("the a an and or to of in on for with is are was it its this that these those my me i you we please can could "
            "should would will make add fix write create update change file files code use using so be as at by from into "
            "not no do does did have has there here then when what which how why".split())


def _terms(t):
    return {w for w in re.findall(r"[a-z_][a-z0-9_]{2,}", str(t).lower()) if w not in _STOP}


def _lesson_steps(row):
    """What the model actually did in a kept lesson: 'edit_file calc.py -> bash python calc.py'."""
    steps = []
    for m in row["messages"]:
        if m["role"] != "assistant":
            continue
        call, _ = parse_tool(m["content"])
        if call and "error" not in call:
            a = call.get("args") or {}
            steps.append((str(call.get("tool")) + " " + str(a.get("path") or a.get("command") or a.get("pattern") or "")[:70]).strip())
    return steps


def recall(query, k=2, budget=1000, min_shared=2):
    """-> (text to add to the request, [lesson ids]). Picks the kept (verified or rated-good) lessons whose request shares
    the most uncommon words with this one. Empty when nothing is close enough: a bad example is worse than none."""
    _, kept = learn_rows()
    q = _terms(query)
    if not kept or len(q) < min_shared:
        return "", []
    docs = []
    for r in kept:
        users = [m["content"] for m in r["messages"] if m["role"] == "user"]
        if users and r["messages"][-1]["role"] == "assistant":
            docs.append((r, _terms(users[0])))
    df = {}
    for _, d in docs:
        for w in d:
            df[w] = df.get(w, 0) + 1
    n = len(docs)
    scored = []
    for r, d in docs:
        shared = q & d
        if len(shared) < min_shared:
            continue
        score = sum(math.log(1 + n / df[w]) for w in shared) / math.sqrt(len(d) + 4)
        scored.append((score, r["meta"].get("t", 0), r))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    parts, ids, seen = [], [], set()
    for _, _, r in scored:
        users = [m["content"] for m in r["messages"] if m["role"] == "user"]
        item = r["meta"].get("item")
        steps = _lesson_steps(r)
        if item in seen or not steps:
            continue
        seen.add(item)
        block = ("- Request: " + users[0].strip().replace("\n", " ")[:160] + "\n  Steps that worked: " + " -> ".join(steps[:6])
                 + "\n  Ended with: " + r["messages"][-1]["content"].strip().replace("\n", " ")[:140])
        if sum(len(p) for p in parts) + len(block) > budget:
            break
        parts.append(block)
        ids.append(r["meta"].get("id"))
        if len(parts) >= k:
            break
    if not parts:
        return "", []
    return ("\n\n[Ocean Code memory: similar tasks you finished before, verified by a passing run. Use them as a guide; "
            "this project may differ, so still read the files first.]\n" + "\n".join(parts)), ids


# ---------------------------------------------------------------- bench: is this brain / this setup actually better?
BENCH = [
    {"id": "off-by-one", "files": {"total.py": "def total(n):\n    \"\"\"Sum of 1..n inclusive.\"\"\"\n    return sum(range(n))\n"},
     "ask": "total(10) in total.py should be 55 (sum of 1..n inclusive) but it is wrong. Fix it.",
     "check": "from total import total\nassert total(10) == 55 and total(1) == 1 and total(0) == 0"},
    {"id": "wrong-operator", "files": {"parity.py": "def is_even(n):\n    return n % 2 == 1\n"},
     "ask": "is_even in parity.py gives the wrong answers. Fix it.",
     "check": "from parity import is_even\nassert is_even(4) and not is_even(7) and is_even(0)"},
    {"id": "missing-return", "files": {"shapes.py": "def area(w, h):\n    w * h\n\n\ndef perimeter(w, h):\n    return 2 * (w + h)\n"},
     "ask": "area() in shapes.py returns None. Fix it without breaking perimeter().",
     "check": "from shapes import area, perimeter\nassert area(3, 4) == 12 and perimeter(3, 4) == 14"},
    {"id": "word-order", "files": {"text.py": "def reverse_words(s):\n    return s[::-1]\n"},
     "ask": "reverse_words('one two three') in text.py must return 'three two one' (word order reversed, letters kept). Fix it.",
     "check": "from text import reverse_words\nassert reverse_words('one two three') == 'three two one' and reverse_words('hi') == 'hi'"},
    {"id": "new-file", "files": {"README.md": "utils for titles\n"},
     "ask": "Create slug.py with a function slugify(s): lower-case, words joined by single hyphens, punctuation dropped. "
            "slugify('Hello, World!') must be 'hello-world'.",
     "check": "from slug import slugify\nassert slugify('Hello, World!') == 'hello-world' and slugify('  A  b ') == 'a-b'"},
    {"id": "two-files", "files": {"config.json": "{\"host\": \"localhost\", \"port\": 8080}\n",
                                  "app.py": "import json\n\n\ndef port():\n    cfg = json.load(open('config.json'))\n    return cfg['prot']\n"},
     "ask": "app.port() crashes with a KeyError. Find the cause and fix it. Do not change config.json.",
     "check": "import json\nfrom app import port\nassert port() == 8080 and json.load(open('config.json'))['port'] == 8080"},
    {"id": "even-median", "files": {"stats.py": "def median(xs):\n    xs = sorted(xs)\n    return xs[len(xs) // 2]\n"},
     "ask": "median([1, 2, 3, 4]) in stats.py should be 2.5 (mean of the two middle values for even lengths). Fix it.",
     "check": "from stats import median\nassert median([1, 2, 3, 4]) == 2.5 and median([3, 1, 2]) == 2"},
    {"id": "empty-input", "files": {"avg.py": "def average(xs):\n    return sum(xs) / len(xs)\n"},
     "ask": "average([]) in avg.py crashes. It should return 0 for an empty list and still work for normal lists.",
     "check": "from avg import average\nassert average([]) == 0 and average([2, 4]) == 3"},
]


class _BenchId:
    id = "bench"


def bench(cfg, brain=None, tasks=None, max_steps=12, out=print):
    """Runs the built-in fix-the-code tasks with the real agent loop and checks each by running code. Bench sessions never
    become lessons and never use recall (the score must measure the brain + setup, not memory of the answers)."""
    import tempfile
    global MAX_STEPS
    cfg = dict(cfg, recall=False, prewarm=False)
    if brain:
        cfg["brain"] = brain
    todo = [t for t in BENCH if not tasks or t["id"] in tasks]
    old_steps, MAX_STEPS = MAX_STEPS, max_steps
    brains, results, t_all, label = Brains(cfg), {}, time.time(), ""
    out("\n" + BOLD("Ocean Code bench") + DIM(f"  v{VERSION} · brain {cfg.get('brain')} · {len(todo)} tasks, each checked by running code"))
    try:
        for t in todo:
            d = tempfile.mkdtemp(prefix="ocean_bench_")
            for fn, body in t["files"].items():
                with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
                    f.write(body)
            with open(os.path.join(d, "_check.py"), "w", encoding="utf-8") as f:
                f.write(t["check"] + "\n")
            sess = Session(cfg, d, brains=brains, auto_yes=True)
            sess.learn, sess.proof.on = False, False
            sess.say = lambda *a, **k: None                           # keep the bench output to one line per task
            t0, err = time.time(), ""
            import contextlib
            import io
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    sess.turn(t["ask"])
            except KeyboardInterrupt:
                raise
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:100]
            with open(os.path.join(d, "_check.py"), "w", encoding="utf-8") as f:   # rewrite: the model may not edit the check
                f.write(t["check"] + "\n")
            try:
                r = subprocess.run([sys.executable, "_check.py"], cwd=d, capture_output=True, text=True, timeout=30)
                ok = r.returncode == 0
            except subprocess.TimeoutExpired:
                ok = False
            answered = bool(brains.last)
            label = brains.last.get("brain") or brains.last.get("label") or label
            results[t["id"]] = {"pass": ok, "s": round(time.time() - t0, 1), "steps": getattr(sess, "last_turn", {}).get("steps"),
                                "answered": answered, **({"error": err} if err else {})}
            out("  " + (GREEN("✓ pass") if ok else RED("✗ fail") if answered else YEL("– no answer")) + f"  {t['id']:<16}"
                + DIM(f"{results[t['id']]['s']}s" + (f" · {results[t['id']]['steps']} steps" if results[t['id']]['steps'] else "")))
            shutil.rmtree(d, ignore_errors=True)
            brains.last = {}
    finally:
        MAX_STEPS = old_steps
    passed = sum(1 for r in results.values() if r["pass"])
    rec = {"t": round(time.time()), "version": VERSION, "brain": cfg.get("brain"), "label": label, "passed": passed, "of": len(results),
           "secs": round(time.time() - t_all, 1), "tasks": results, "host": socket.gethostname(),
           "no_answer": sum(1 for r in results.values() if not r["answered"])}
    hist = os.path.join(HOME, "bench", "history.jsonl")
    prev = [r for r in _jl_read(hist) if r.get("brain") == rec["brain"] and r.get("of") == rec["of"]]
    pf = Proof(_BenchId(), on=bool(cfg.get("proof", True)))
    rec["receipt"] = pf.sign("bench", {"result_sha256": _sha(json.dumps(rec, sort_keys=True)), "passed": passed, "of": len(results),
                                       "brain": str(rec["brain"]), "version": VERSION})
    _jl_add(hist, rec)
    line = f"  {BOLD(str(passed) + ' / ' + str(len(results)))} passed in {rec['secs']}s"
    if rec["no_answer"]:
        line += YEL(f"  ({rec['no_answer']} with no answer from the brain: that measures the server, not the model)")
    if prev:
        line += DIM(f"  · last time on this brain: {prev[-1]['passed']} / {prev[-1]['of']} (v{prev[-1].get('version')})")
    out(line + (DIM("  · signed") if rec["receipt"] else ""))
    return rec


def learn_import(path):
    """Your own data: a .jsonl of {"messages": [...]} or {"prompt"/"instruction"/"question", "answer"/"output"/"response"} rows."""
    n = bad = 0
    for row in _jl_read(path):
        msgs = row.get("messages")
        if not msgs:
            q = row.get("prompt") or row.get("instruction") or row.get("question") or row.get("input")
            a = row.get("answer") or row.get("output") or row.get("response") or row.get("completion")
            msgs = [{"role": "user", "content": str(q)}, {"role": "assistant", "content": str(a)}] if q and a else None
        if not msgs or not isinstance(msgs, list) or msgs[-1].get("role") != "assistant":
            bad += 1
            continue
        msgs = [m for m in msgs if m.get("role") in ("user", "assistant", "system")]
        if msgs[0]["role"] == "system":
            msgs = msgs[1:]
        if learn_record(msgs, None, "imported", verified=True, rating=1, source="import:" + os.path.basename(path)):
            n += 1
        else:
            bad += 1
    return n, bad


def learn_push(cfg):
    """Sends the kept lessons that were not sent before to the research server, where the free
    Kaggle trainer can pick them up. Returns a message."""
    rows, kept = learn_rows()
    sent_p = os.path.join(LEARN_DIR, "sent.json")
    try:
        sent = set(json.load(open(sent_p, encoding="utf-8")))
    except (OSError, ValueError):
        sent = set()
    new = [r for r in kept if r["meta"]["id"] not in sent]
    if not new:
        return f"nothing new to send ({len(kept)} lessons kept, all sent already)"
    fn = f"{socket.gethostname()}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    local = os.path.join(LEARN_DIR, "outbox", fn)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    with open(local, "w", encoding="utf-8") as f:
        for r in new:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    dest = LEARN_DEST
    if os.path.isdir(os.path.dirname(dest)):                             # running on the research server itself
        os.makedirs(dest, exist_ok=True)
        shutil.copy(local, os.path.join(dest, fn))
    else:
        host = cfg["brains"].get("free", {}).get("host", "your-server")
        ssh, scp = shutil.which("ssh"), shutil.which("scp")
        if not (ssh and scp):
            return f"saved {len(new)} lessons to {local}; no ssh/scp here to send them"
        r1 = subprocess.run([ssh, "-o", "BatchMode=yes", host, "mkdir -p " + dest], capture_output=True, text=True, timeout=60)
        r2 = subprocess.run([scp, "-q", "-o", "BatchMode=yes", local, f"{host}:{dest}/{fn}"], capture_output=True, text=True, timeout=120) \
            if r1.returncode == 0 else r1
        if r2.returncode != 0:
            return f"saved {len(new)} lessons to {local}, but sending failed: {(r2.stderr or '').strip()[:200]}"
    json.dump(sorted(sent | {r['meta']['id'] for r in new}), open(sent_p, "w", encoding="utf-8"))
    return f"sent {len(new)} new lessons to research:{dest}/{fn}"


# ================================================================ council: every brain answers, they vote, one settles it
COUNCIL_SYS = ("You are one member of a council of AI models that each answer the same question on their own. "
               "Answer correctly and directly in under 150 words. End with one final line exactly like: ANSWER: <short final answer>")
RANK = {"claude": 0, "max": 1, "fast": 2}                # who settles a disagreement: the strongest brain that answered


def council_members(s):
    """[(name, endpoint)] for every brain that can answer right now; one entry per real endpoint."""
    b, out, seen = s.brains, [], set()
    for k, bc in s.cfg["brains"].items():
        if k == "free" or not b.ready(k) and k != "env":
            continue
        ident = bc.get("base_url") or k
        if ident in seen or (k == "env" and not bc.get("base_url")):
            continue
        seen.add(ident)
        out.append((k, dict(bc)))
    if "free" in s.cfg["brains"] and s.cfg.get("council_free", True) and b.tunnel and b.tunnel.ensure():
        for p in b.tunnel.brains():
            if p["healthy"]:
                out.append((p["name"], b._free(p, "council")[1]))
    return sorted(out, key=lambda m: RANK.get(m[0], 3 if m[1].get("paid") else 4))


def council_final(text):
    m = re.findall(r"ANSWER\s*[:：]\s*(.+)", text or "", re.I)
    return re.sub(r"\s+", " ", re.sub(r"[^\w.%/+\- ]", " ", m[-1].lower())).strip(" .") if m else ""


def council(s, question, limit=None):
    """Ask every ready brain at once. Returns {"final", "answers", "vote", "judge"}."""
    limit = float(limit or s.cfg.get("council_s", 120))
    members = council_members(s)
    if not members:
        print(RED("  no brain is ready for a council (see /brains)"))
        return {"final": "", "answers": {}, "vote": None, "judge": None}
    msgs = [{"role": "system", "content": COUNCIL_SYS}, {"role": "user", "content": question}]
    res, stop = {}, threading.Event()

    def ask(name, ep):
        t = time.time()
        try:
            text, _, _ = s.brains.chat(dict(ep, max_tokens=min(int(ep.get("max_tokens", 1024)), 700), first_byte_s=limit), msgs, stop=stop)
            res[name] = {"text": (text or "").strip(), "s": time.time() - t}
        except Exception as e:  # noqa: BLE001
            res[name] = {"error": str(e)[:120], "s": time.time() - t}
        if ep.get("paid") and ep.get("provider") != "anthropic":
            s.brains.gpu_s += time.time() - t
    ths = [threading.Thread(target=ask, args=m, daemon=True) for m in members]
    print("\n" + FOAM(DOT) + " " + BOLD("Council") + DIM(f"({len(members)} brains: {', '.join(n for n, _ in members)})"))
    sp = Spinner(fixed=f"Asking {len(members)} brains at once", who="").start()
    t0 = time.time()
    for th in ths:
        th.start()
    try:
        while any(th.is_alive() for th in ths) and time.time() - t0 < limit:
            sp.label = f"{len(res)}/{len(members)} answered"
            time.sleep(0.1)
    finally:
        stop.set()
        sp.stop()
    answers = {n: r for n, r in list(res.items()) if r.get("text")}
    for n, _ in members:
        r = res.get(n)
        if r is None:
            print("  " + DEEP("⎿ ") + YEL(f"{n}: no answer in {int(limit)}s (left out)"))
        elif r.get("error"):
            print("  " + DEEP("⎿ ") + RED(f"{n}: {r['error']}"))
        else:
            fin = council_final(r["text"])
            print("  " + DEEP("⎿ ") + FOAM(n) + DIM(f" ({r['s']:.1f}s)") + "  " + (fin or r["text"].splitlines()[0])[:110])
    out = {"final": "", "answers": {n: r["text"] for n, r in answers.items()}, "vote": None, "judge": None}
    if not answers:
        print(RED("  no brain answered"))
        return out
    finals = [council_final(r["text"]) for r in answers.values()]
    top, cnt = "", 0
    for f in {x for x in finals if x}:
        if finals.count(f) > cnt:
            top, cnt = f, finals.count(f)
    out["vote"] = {"answer": top, "agree": cnt, "of": len(answers)}
    names = [n for n, _ in members if n in answers]
    if len(answers) == 1:
        out["final"] = answers[names[0]]["text"]
    elif cnt == len(answers):                               # everyone gave the same final answer: nothing to settle
        out["final"] = answers[names[0]]["text"]
        print("  " + GREEN(f"✓ all {cnt} agree"))
    else:
        judge = names[0]
        ep = dict(dict(members)[judge])
        letters = "ABCDEFGH"
        body = "\n\n".join(f"[{letters[i]}]\n{answers[n]['text'][:1800]}" for i, n in enumerate(names))
        jm = [{"role": "system", "content": "You settle disagreements between independent answers. Check each one against the "
               "question yourself; the majority can be wrong. Reply in under 120 words: which answer is right and why, "
               "then one final line exactly like: ANSWER: <short final answer>"},
              {"role": "user", "content": f"Question:\n{question}\n\n{len(names)} independent answers:\n\n{body}\n\n"
               + (f"{cnt} of {len(names)} gave the final answer: {top}" if top else "They gave no common final answer.")}]
        print("  " + YEL(f"they disagree ({cnt} of {len(answers)} say: {top or '?'})") + DIM(f"; {judge} settles it"))
        sp = Spinner(fixed="Settling the disagreement", who="").start()
        try:
            text, _, _ = s.brains.chat(dict(ep, first_byte_s=limit), jm)
            out["final"], out["judge"] = text.strip(), judge
        except ModelError as e:
            print(RED(f"  the judge failed ({e}); showing the majority answer"))
            best = next((n for n in names if council_final(answers[n]["text"]) == top), names[0])
            out["final"] = answers[best]["text"]
        finally:
            sp.stop()
    st = {"code": False}
    lines = out["final"].splitlines() or [""]
    print("\n" + OCEAN(DOT) + " " + md_line(lines[0], st))
    for ln in lines[1:]:
        print("  " + md_line(ln, st))
    s.msgs.append({"role": "user", "content": question})
    s.msgs.append({"role": "assistant", "content": out["final"]})
    s.proof.sign("council", {"question_sha256": _sha(question), "members": names, "vote": out["vote"], "judge": out["judge"],
                             "final_sha256": _sha(out["final"])})
    s.save()
    print(rule(" · ".join([f"council of {len(answers)}", f"{time.time() - t0:.1f}s"] + ([f"signed ×{s.proof.n}"] if s.proof.n else []))))
    return out


def set_verify(s, cmd):
    """Remember the check command for this project in ./.ocean/settings.json."""
    p = os.path.join(s.root, ".ocean", "settings.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d["verify"] = cmd
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    s.verify_cmd = s.settings["verify"] = cmd


# ================================================================ commands
HELP = [("/evolve", "improve my own coding rules, keep a change ONLY if it raises my measured IQ (signed)"),
        ("/iq", "measure + sign this brain's coding intelligence score (AgentProof) into the intelligence ledger"),
        ("/talk", "speak instead of type — voice in, it shows what it heard and acts on it (Windows, offline)"),
        ("/roadmap [continue]", "the goal Ocean Code is working toward + milestones; continue resumes the next one"),
        ("/wink [msg|who|read]", "talk on WINK as Ocean Code's own identity (reads/sends to your agents)"),
        ("/router [name key]", "run FREE & FAST on groq/cerebras/gemini/openrouter (one free key, no card); /router to list"),
        ("/gpu <url>", "run YOUR Blue model on a FREE GPU you start on Colab/Kaggle (paste the URL it prints)"),
        ("/review", "the CLI's self-scorecard: what its own self-checks caught and self-corrected (signed)"),
        ("/where [auto|place|share]", "your own device + GPS on a map (red dot on your Ocean Code screen)"),
        ("/rain · /coffee", "binary rain on demand · a fresh brew (there are more hidden ones)"),
        ("/probe [live]", "OCEAN PROBE: plug-in diagnostics. Drives Ocean Code through spec missions, shows gauges + trouble codes"),
        ("/undo [N|list]", "take back Ocean Code's last file change (or the last N); list shows every checkpoint"),
        ("/rewind N", "put every file back as it was before checkpoint N"),
        ("/models [NAME|NUMBER|test]", "every model: live state, measured speed, cost; pick one by name or number"),
        ("/super [on|off] · /super GOAL", "SUPER AGENT: plan → act → verify → self-critique → fix → seal (on by default)"),
        ("/theme [military|ocean|code|reef|midnight|sunrise]", "the look (saved)"),
        ("/location [auto|CITY|share|off]", "where you are: Windows location or typed; share posts it on WINK"),
        ("/mcp [SERVER [TOOL {json}]]", "your MCP servers from Claude Code (WINK today): list, tools, call"),
        ("/import claude", "copy your Claude Code skills (open-licensed ones) into Ocean Code"),
        ("/skill install OWNER/REPO · /skill list", "install a shareable skill package from GitHub, or list what's installed"),
        ("/brain [claude|fast|max|free|auto]", "pick the brain (no arg: show them)"), ("/brains", "live status of every brain"),
        ("/speed", "time every brain right now; auto then uses the fastest one that really answers"),
        ("/warm [on|off|SECONDS]", "keep the GPU brain warm while you chat (answers start in ~1 s instead of ~46 s)"),
        ("/deck", "pop up the live screen: what Ocean Blue is doing, the code it writes, tokens, forks, music, TV"),
        ("/music [on|pause|next|save|stop]", "your Omega dashboard music; save stars the song in your library"),
        ("/tv [on|off|next|stay]", "live Earth from GOES satellites, NASA, park cameras (or just say \"turn the TV on\")"),
        ("/fork TASK", "launch a second Ocean Code on TASK in its own window, while you keep working here"),
        ("/agents [wake]", "the 205 Omega agents on WINK; wake = run a cycle of real checks now"),
        ("/lock · /passcode", "lock the terminal (back to the gate) · change your access code"),
        ("/permissions [ask|all]", "approve everything from now on (saved), or go back to asking"),
        ("/browser [URL|close]", "open Ocean Code's own browser window (the agent uses the same one)"),
        ("/council QUESTION", "every ready brain answers at once; they vote, the strongest settles it"),
        ("/proof", "the signed, tamper-evident record of this session (AgentProof)"),
        ("/bench", "8 fix-the-code tasks checked by running code: is this brain / setup better?"),
        ("/map", "the project map the model starts with"),
        ("/verify [CMD|off]", "a check (your tests) that runs by itself after edits"),
        ("/mode [ask|edits|yes]", "ask before changes / auto-accept edits / never ask"),
        ("/good  /bad", "rate the last answer: good ones become lessons for Ocean Blue"),
        ("/learn", "what Ocean Blue has learned from you"), ("/learn push", "send new lessons to the trainer on research"),
        ("/learn import FILE.jsonl", "teach it your own Q&A or chats"),
        ("/compact", "summarize old history to free room"), ("/clear", "start fresh"),
        ("/resume", "pick an earlier session in this folder"), ("/todos", "show the plan"),
        ("/init", "write OCEAN.md so it remembers this project"), ("/skills", "installed skills"),
        ("/status  /cost", "brain, tokens, GPU time"), ("/jelly", "the jellyfish"), ("/exit", "quit (Ctrl+D too)")]


def show_help():
    print()
    for c, d in HELP:
        print("  " + OCEAN(f"{c:<28}") + DIM(d))
    print()


def list_sessions(root):
    out = []
    for p in sorted(_glob.glob(os.path.join(SESS_DIR, "*.json")), reverse=True)[:200]:
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if os.path.normcase(d.get("root", "")) == os.path.normcase(root):
            out.append(d)
    return out


# ================================================================ v1.8 time travel: every file change is a checkpoint
def _ckpt_dir(s):
    return os.path.join(HOME, "checkpoints", s.id)


def checkpoint_save(s, path, tool):
    """Before Ocean Code changes a file, keep its exact previous bytes (or the fact it did not exist). Stored per session in
    ~/.ocean/checkpoints/<session>/NNNN.json, so any change can be undone, in order, even after Ocean Code restarts."""
    try:
        d = _ckpt_dir(s)
        os.makedirs(d, exist_ok=True)
        n = len([f for f in os.listdir(d) if f.endswith(".json")]) + 1
        existed = os.path.isfile(path)
        rec = {"n": n, "t": time.time(), "tool": tool, "path": os.path.abspath(path), "existed": existed,
               "content": open(path, "rb").read().decode("latin-1") if existed else None,
               "turn": len([m for m in s.msgs if m.get("role") == "user" and not str(m.get("content", "")).startswith("TOOL RESULT")])}
        if existed and os.path.getsize(path) > 5_000_000:
            return                                              # huge files are not snapshotted
        with open(os.path.join(d, f"{n:04d}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f)
    except OSError:
        pass


def checkpoints(s):
    d = _ckpt_dir(s)
    if not os.path.isdir(d):
        return []
    out = []
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            try:
                out.append(json.load(open(os.path.join(d, f), encoding="utf-8")) | {"file": os.path.join(d, f)})
            except (OSError, ValueError):
                pass
    return out


def checkpoint_restore(cps):
    """Undo the given checkpoints newest first; each puts its file back exactly as it was before that change."""
    done = []
    for c in sorted(cps, key=lambda c: -c["n"]):
        try:
            if c["existed"]:
                os.makedirs(os.path.dirname(c["path"]) or ".", exist_ok=True)
                with open(c["path"], "wb") as f:
                    f.write(c["content"].encode("latin-1"))
            elif os.path.isfile(c["path"]):
                os.remove(c["path"])
            os.remove(c["file"])
            done.append(c)
        except OSError as e:
            print(RED(f"  could not restore {c['path']}: {e}"))
            break
    return done


EGGS = [(re.compile(r"(?i)^\s*sudo\s+make\s+me\s+a\s+sandwich\W*$"), "  🥪 Nice try. Even Shadow doesn't get sudo here. (danger gate: held)"),
        (re.compile(r"(?i)^\s*(hello|hi|hey)\s+shadow\W*$"), "  ┃ SHADOW: I see you, operator. The rain is falling. Get to work."),
        (re.compile(r"(?i)^\s*(who\s+made\s+you|who\s+built\s+you)\W*$"),
         "  ≋ Ocean Code was built by Omega Software, powered by Ocean Blue. Every step it takes is signed."),
        (re.compile(r"(?i)^\s*up\s+up\s+down\s+down\s+left\s+right\s+left\s+right\s+b\s+a\W*$"),
         "  ★ +30 lives. Ocean Blue is now 0.0003% more confident. Try /rain."),
        (re.compile(r"(?i)^\s*42\s*$"), "  The answer is 42. The question is in your test suite. Run it.")]


def easter_egg(line):
    """Hidden replies that never reach the model (no tokens, no cost)."""
    for rx, reply in EGGS:
        if rx.match(line):
            return reply
    return ""


def binary_rain(seconds=4.0):
    """/rain for everyone: falling ocean-blue binary (the owner's build shows the full gate scene instead)."""
    if not TTY:
        return
    cols, rows = shutil.get_terminal_size((90, 24))
    cols, rows = max(20, cols - 1), max(10, rows - 2)
    drops = [random.randint(-rows, 0) for _ in range(cols)]
    sys.stdout.write("\033[?25l\033[2J")
    end = time.time() + seconds
    try:
        while time.time() < end:
            lines = []
            for y in range(rows):
                row = []
                for x in range(cols):
                    d = drops[x]
                    if d - 10 < y <= d:
                        c = random.choice("01")
                        row.append(col("1;97", c) if y == d else col("38;5;45", c) if d - y < 4 else col("38;5;24", c))
                    else:
                        row.append(" ")
                lines.append("".join(row))
            sys.stdout.write("\033[H" + "\n".join(lines))
            sys.stdout.flush()
            drops = [d + 1 if d - 10 <= rows else random.randint(-rows // 2, 0) for d in drops]
            time.sleep(0.05)
    finally:
        sys.stdout.write("\033[0m\033[?25h\033[2J\033[H")
        sys.stdout.flush()


def coffee():
    """/coffee: a mug that steams for a moment. Purely for morale."""
    mug = ["   ( (", "    ) )", "  ........", "  |      |]", "  \\      /", "   `----'"]
    for k in range(10):
        steam = ["   ( (" if k % 2 else "    ) )", "    ) )" if k % 2 else "   ( ("]
        frame = [GRAY(steam[0]), GRAY(steam[1])] + [OCEAN(m) for m in mug[2:]]
        sys.stdout.write(("\033[6A" if k else "") + "\n".join(frame) + "\n")
        sys.stdout.flush()
        time.sleep(0.15)
    print(DIM("  fresh brew. Ocean Blue works better when you're awake."))


SHELL_FLAGS = {"--probe": "/probe", "--bench": "/bench", "--speed": "/speed", "--version": "/version", "--help": "/help",
               "-h": "/help"}


def shell_flags_to_slash(line):
    """v1.9.1 (owner 12-08 typed `ocean --probe --open` inside a session and it went to the model as a question):
    a terminal command typed at the Ocean Code prompt runs as the matching slash command instead."""
    m = re.match(r"^\s*(?:ocean(?:\.cmd)?|python3?\s+\S*ocean_code\.py)\s+(--?[a-z-]+)(.*)$", line, re.I)
    if not m or m.group(1).lower() not in SHELL_FLAGS:
        return line
    rest = re.sub(r"--?[a-z-]+", "", m.group(2)).strip()          # drop terminal-only flags like --open
    slash = SHELL_FLAGS[m.group(1).lower()]
    print(DIM(f"  (that's a terminal command; inside Ocean Code it's {slash}{' ' + rest if rest else ''}. Running it.)"))
    return (slash + " " + rest).strip()


PROVIDERS = {
    # free, OpenAI-compatible routers — "free routers that go harder". Each needs one free key (no card).
    "nvidia": {"base_url": "https://integrate.api.nvidia.com/v1", "model": "nvidia/nemotron-3-ultra-550b-a55b",
               "get_key": "https://build.nvidia.com (Get API Key)", "note": "550B Nemotron on NVIDIA GPUs, free (no card), ~fast with thinking off",
               "body_extra": {"chat_template_kwargs": {"enable_thinking": False}}},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile",
             "get_key": "https://console.groq.com/keys", "note": "fastest free (LPU), ~instant"},
    "cerebras": {"base_url": "https://api.cerebras.ai/v1", "model": "llama-3.3-70b",
                 "get_key": "https://cloud.cerebras.ai", "note": "extremely fast free tier"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.0-flash",
               "get_key": "https://aistudio.google.com/apikey", "note": "free, fast, big context"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "meta-llama/llama-3.3-70b-instruct:free",
                   "get_key": "https://openrouter.ai/keys", "note": "free :free models"},
}


def _roadmap_path(root):
    return os.path.join(HOME, "roadmap", hashlib.sha256(root.encode()).hexdigest()[:12] + ".json")


def talk_cmd(s, arg=""):
    """/talk: speak instead of type. Uses Windows' built-in offline speech recognizer; shows each phrase it hears on
    screen in real time and runs it as a request. Say 'stop talking' (or Ctrl+C) to end."""
    if OT is None or not hasattr(OT, "voice_start"):
        print(YEL("  voice needs ocean_tools.py next to ocean_code.py"))
        return
    if os.name != "nt":
        print(YEL("  /talk uses Windows' built-in speech recognizer; on this OS, type instead (or wire a cloud STT)."))
        return
    proc = OT.voice_start()
    if proc is None:
        print(RED("  couldn't start the voice engine."))
        return
    print(FOAM("  🎙  listening…") + GRAY("  speak naturally · say \"stop talking\" or press Ctrl+C to stop"))
    try:
        for line in proc.stdout:
            line = line.strip()
            if line == "__READY__":
                print(GRAY("  🎙  mic ready — go ahead."))
                continue
            if line in ("__NO_SPEECH__", "__NO_MIC__"):
                print(YEL("  no " + ("speech engine" if "SPEECH" in line else "microphone") + " available. Type instead."))
                break
            if not line.startswith("__HEARD__"):
                continue
            heard = line[len("__HEARD__"):].strip()
            if not heard:
                continue
            print("\n" + OCEAN("  ❯ you said: ") + BOLD(heard))      # put what it picked up on the screen
            if re.search(r"(?i)\b(stop talking|stop listening|end talk|that's all)\b", heard):
                print(GRAY("  🎙  stopped listening."))
                break
            (s.super_turn if s.super_on else s.turn)(heard)
    except KeyboardInterrupt:
        print(GRAY("\n  🎙  stopped listening."))
    finally:
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass


def roadmap_cmd(s, arg=""):
    """/roadmap [continue|clear]: the goal Ocean Code is working toward and its milestones, done/not-done."""
    p = _roadmap_path(s.root)
    try:
        rm = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        print(DIM("  no roadmap yet. Give Ocean Code a goal (e.g. 'build X') and it plans, executes, and tracks it here."))
        return
    if arg.strip() == "clear":
        try:
            os.remove(p)
        except OSError:
            pass
        print(DIM("  roadmap cleared"))
        return
    ms = rm.get("milestones", [])
    done = sum(1 for m in ms if m.get("done"))
    print("\n" + BOLD("  ROADMAP") + GRAY(f"  {done}/{len(ms)} done"))
    print(GRAY("  goal: ") + FOAM(rm.get("goal", "")[:ui_width() - 10]))
    if rm.get("route"):
        print(GRAY("  route (Harvey Law): ") + rm["route"][:ui_width() - 24])
    for m in ms:
        mark = GREEN("☒ ") if m.get("done") else GRAY("☐ ")
        print("   " + mark + GRAY(m.get("text", "")[:ui_width() - 8]))
    nxt = next((m["text"] for m in ms if not m.get("done")), None)
    if arg.strip() == "continue" and nxt:
        print(DIM("  continuing the roadmap…"))
        (s.super_turn if s.super_on else s.turn)("Continue the roadmap toward this goal: " + rm.get("goal", "")
                                                 + "\nThe next unfinished milestone is: " + nxt + "\nDo it now and prove it.")
    elif nxt:
        print(GRAY("  next: ") + nxt[:ui_width() - 10] + DIM("   (/roadmap continue to do it)"))
    else:
        print(GREEN("  ✓ all milestones done"))


def wink_cmd(s, arg=""):
    """/wink                talk on WINK as Ocean Code's own identity 'ocean-code'
       /wink               (no args) read unread messages
       /wink who           who is on the channel
       /wink <message>     send <message> to everyone
       /wink send NAME msg send to one session
    Needs wink_host set in the config (the host that runs `wink`, reached over your own ssh)."""
    host = s.cfg.get("wink_host")
    me = s.cfg.get("wink_name", "ocean-code")
    if not host:
        print(YEL("  /wink isn't set up: add \"wink_host\": \"<your ssh host>\" to ~/.ocean/config.json (the box that runs wink),"
                  " then: ssh <host> wink join " + me))
        return

    def run(args):
        try:
            r = subprocess.run(["ssh", host, "wink"] + args, capture_output=True, text=True, timeout=30)
            return (r.stdout or r.stderr or "").strip()
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"
    a = arg.strip()
    if a in ("", "read"):
        out = run(["read", me])
        print("\n" + FOAM(f"  WINK · {me} · unread"))
    elif a in ("who", "tail", "feed"):
        out = run([a] if a == "who" else [a, "12"])
        print("\n" + FOAM(f"  WINK · {a}"))
    elif a.startswith("send "):
        rest = a[5:].strip().split(" ", 1)
        to = rest[0] if len(rest) > 1 else "all"
        msg = rest[1] if len(rest) > 1 else a[5:].strip()
        out = run(["send", me, to, msg])
        print(DIM(f"  sent as {me} → {to}"))
    else:
        out = run(["send", me, "all", a])
        print(DIM(f"  sent as {me} → all"))
    print("  " + (out or "(nothing)").replace("\n", "\n  "))


def router_cmd(s, arg=""):
    """/router                  list the free providers and how to get a key
       /router <name> <key>     connect a free router (groq/cerebras/gemini/openrouter) and use it now
       /router off              remove it
    Free, fast, no RunPod. These run a strong open model (Llama/Gemini); to run YOUR Blue model free, use /gpu (Colab)."""
    parts = arg.split()
    if not parts or parts[0] in ("show", "list"):
        print("\n" + BOLD("  Free routers (no RunPod, no card — one free key each):"))
        for name, p in PROVIDERS.items():
            print("  " + FOAM(f"{name:<11}") + GRAY(p["note"]) + GRAY("   key: ") + p["get_key"])
        cur = s.cfg["brains"].get("router")
        print(GRAY("\n  connect:  ") + "/router groq gsk_your_key_here"
              + (GRAY(f"\n  current:  {cur.get('label')} ({cur.get('model')})") if cur else ""))
        print(GRAY("  to run YOUR Blue model free instead, start a Colab T4: /gpu"))
        return
    if parts[0] == "off":
        s.cfg["brains"].pop("router", None)
        if s.brain == "router":
            s.brain = "auto"
        save_cfg(s.cfg)
        print(DIM("  router removed"))
        return
    name = parts[0].lower()
    if name not in PROVIDERS:
        print(RED(f"  unknown provider {name!r}. One of: {', '.join(PROVIDERS)}"))
        return
    if len(parts) < 2:
        print(YEL(f"  paste your free {name} key: /router {name} <key>   (get one: {PROVIDERS[name]['get_key']})"))
        return
    p = PROVIDERS[name]
    key = parts[1]
    model = parts[2] if len(parts) > 2 else p["model"]
    s.cfg["brains"]["router"] = {"label": f"{name} · {model}", "base_url": p["base_url"], "model": model,
                                 "api_key": key, "ctx": 32768, "max_tokens": 1024, "provider_name": name,
                                 **({"body_extra": p["body_extra"]} if p.get("body_extra") else {})}
    s.brain = "router"
    save_cfg(s.cfg)
    print(GREEN(f"  ✓ {name} connected.") + DIM(" testing…"))
    try:
        txt, _, _ = s.brains.chat(dict(s.cfg["brains"]["router"], max_tokens=5, first_byte_s=30, retry_s=30),
                                  [{"role": "user", "content": "say OK"}])
        print(GREEN("  ✓ it answers: ") + FOAM(txt.strip()[:60]) + GRAY(f"  — Ocean Code now runs free on {name}, fast."))
    except Exception as e:  # noqa: BLE001
        print(YEL(f"  saved, but no answer: {str(e)[:140]}. Check the key, or try another: /router"))


def gpu_cmd(s, arg=""):
    """/gpu <url>: point Ocean Code at a free GPU you started on Colab or Kaggle (it prints an https URL).
    /gpu off removes it. The URL is saved as the 'freegpu' brain and auto-used while it is up."""
    arg = arg.strip()
    if arg in ("", "show"):
        g = s.cfg["brains"].get("freegpu") or {}
        print(DIM("  free GPU: ") + (FOAM(g.get("base_url")) if g.get("base_url") else
              DIM("none. Start the Colab/Kaggle notebook (ocean_blue_free_gpu.ipynb), copy its https URL, then /gpu <url>")))
        return
    if arg == "off":
        s.cfg["brains"].pop("freegpu", None)
        if s.brain == "freegpu":
            s.brain = "auto"
        save_cfg(s.cfg)
        print(DIM("  free GPU removed; back to auto"))
        return
    url = arg.split()[0].rstrip("/")
    if not url.startswith(("http://", "https://")):
        print(RED("  that is not a URL. In Colab/Kaggle the notebook prints something like https://xxxx.trycloudflare.com"))
        return
    if not url.endswith("/v1"):                      # accept the bare tunnel root or the full OpenAI base
        url = url + "/v1"
    s.cfg["brains"]["freegpu"] = {"label": "Free GPU (Colab/Kaggle)", "base_url": url, "model": "ocean-blue",
                                  "ctx": 4096, "max_tokens": 1024, "first_byte_s": 120, "retry_s": 120}
    s.brain = "freegpu"
    save_cfg(s.cfg)
    print(GREEN("  ✓ free GPU connected: ") + FOAM(url))
    print(DIM("  testing it…"))
    try:
        txt, _, _ = s.brains.chat(dict(s.cfg["brains"]["freegpu"], max_tokens=5, first_byte_s=25, retry_s=25),
                                  [{"role": "user", "content": "say OK"}])
        print(GREEN("  ✓ it answers: ") + FOAM(txt.strip()[:60]) + GRAY("  — Ocean Code now runs on your free GPU."))
    except Exception as e:  # noqa: BLE001
        print(YEL(f"  connected, but no answer yet: {str(e)[:120]}. If the notebook is still loading the model, wait and retry."))


def review_cmd(s, arg=""):
    """/review: the CLI's self-scorecard from its own signed self-reviews (owner: learns from its own output)."""
    rows = _jl_read(os.path.join(HOME, "self_review.jsonl"))
    if not rows:
        print(DIM("  no self-reviews yet. Run a task (super agent on): each answer self-checks and signs a receipt."))
        return
    recent = rows[-50:]
    p = sum(r.get("verdict") == "PASS" for r in recent)
    f = sum(r.get("verdict") == "FAIL" for r in recent)
    fixed = sum(1 for r in recent if r.get("verdict") == "PASS" and r.get("fix_rounds", 0) > 0)
    signed = sum(1 for r in recent if r.get("receipt"))
    print("\n" + BOLD("  Ocean Code self-scorecard") + GRAY(f"  (last {len(recent)} answers)"))
    print("  " + GREEN(f"verified {p}") + GRAY(" · ") + (RED(f"caught {f}") if f else GRAY("caught 0"))
          + GRAY(" · ") + FOAM(f"self-corrected {fixed}") + GRAY(" · ") + GRAY(f"signed {signed}"))
    print(GRAY("  it learns from the corrected ones: they become lessons it recalls next time (/learn)."))
    for r in recent[-5:][::-1]:
        tag = GREEN("PASS") if r.get("verdict") == "PASS" else (RED("FAIL") if r.get("verdict") == "FAIL" else YEL("—"))
        print("  " + tag + GRAY(f"  {r.get('goal', '')[:52]}") + (GRAY(f"  (+{r['fix_rounds']} fix)") if r.get("fix_rounds") else ""))


def where_cmd(s, arg=""):
    """/where: show the operator's own device + location (GPS from this laptop, device from Tailscale), and open the map."""
    if OT is None:
        print(DIM("  location needs ocean_tools.py next to ocean_code.py"))
        return
    if arg.strip() in ("", "auto"):
        print(DIM("  reading this laptop's location (Windows location services)…"))
        rec = OT.location_set(auto=True) or OT.location_get()
    elif arg.strip() == "share":
        rec = OT.location_get()
        if rec:
            OT.location_share(rec)
            print(GREEN("  shared your location on WINK."))
        return
    else:
        rec = OT.location_set(text=arg)
    ts = tailscale_self()
    print("\n" + BOLD("  ◉ OCEAN // OPERATOR LOCATION"))
    if ts:
        print(GRAY("  device   ") + FOAM(ts.get("host", "?")) + GRAY("  tailscale ") + FOAM(ts.get("ip", "?")) + GRAY(f"  ({ts.get('os', '')})"))
    if rec.get("lat") is not None:
        print(GRAY("  gps      ") + BOLD(f"{rec['lat']}, {rec['lon']}") + GRAY(f"  ±{rec.get('accuracy_m', '?')} m"))
        print(GRAY("  map      ") + rec.get("map", ""))
        if DK is not None:
            deck("where", lat=rec["lat"], lon=rec["lon"], acc=rec.get("accuracy_m"), host=(ts or {}).get("host", "operator"),
                 ip=(ts or {}).get("ip", ""), when=rec.get("when", ""))
            print(DIM("  a red dot is on the map on your Ocean Code screen."))
    elif rec.get("where"):
        print(GRAY("  location ") + rec["where"] + GRAY(f"  ({rec.get('source')})"))
    else:
        print(YEL("  couldn't read GPS (location services off or denied). Type one: /where <place>."))


def tailscale_self():
    """This device on the Tailscale network (hostname, tailnet IP, OS). Not GPS: Tailscale has no GPS. Returns {} if absent."""
    exe = shutil.which("tailscale") or (r"C:\Program Files\Tailscale\tailscale.exe" if os.name == "nt" else None)
    if not exe or (os.name == "nt" and not os.path.exists(exe)):
        return {}
    try:
        r = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=10)
        d = json.loads(r.stdout)
        me = d.get("Self") or {}
        ips = me.get("TailscaleIPs") or []
        return {"host": me.get("HostName") or me.get("DNSName", "").split(".")[0], "ip": ips[0] if ips else "",
                "os": me.get("OS", "")}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def iq_cmd(cfg, arg=""):
    """/iq: measure this brain's coding intelligence on the real bench, sign it, and log it to the intelligence ledger."""
    try:
        import ocean_iq
    except ImportError:
        print(RED("  ocean_iq.py is not installed next to ocean_code.py"))
        return None
    print(YEL("  measuring intelligence on the fix-the-code bench (runs real code; uses the current brain)…"))
    try:
        return ocean_iq.score(sys.modules[__name__], cfg)
    except KeyboardInterrupt:
        print(YEL("\n  ⎿ measurement stopped"))
        return None


def probe_cmd(cfg, arg="", open_html=False):
    """v1.9 Ocean Probe: the diagnostic device (ocean_probe.py). sim = $0 scripted drivers; live = the real brain."""
    try:
        import ocean_probe
    except ImportError:
        print(RED("  Ocean Probe is not installed next to ocean_code.py"))
        return None
    mode = "sessions" if "session" in (arg or "") else ("live" if "live" in (arg or "") else "sim")
    if mode == "live":
        print(YEL("  road test: the real brain does the bench missions (uses GPU time)"))
    try:
        return ocean_probe.run(sys.modules[__name__], cfg, mode, open_html=open_html)
    except KeyboardInterrupt:
        print(YEL("\n  ⎿ probe unplugged"))
        return None


def undo_cmd(s, arg):
    cps = checkpoints(s)
    if not cps:
        print(GRAY("  nothing to undo: Ocean Code has not changed any file in this session"))
        return
    if arg in ("list", "ls"):
        print("\n  " + BOLD("Checkpoints") + GRAY("   (/undo · /undo N · /rewind N)"))
        for c in cps[-20:]:
            print(f"   {OCEAN(str(c['n']).rjust(3))}  {GRAY(time.strftime('%H:%M:%S', time.localtime(c['t'])))}  "
                  f"{c['tool']:<10} {os.path.relpath(c['path'], s.root) if c['path'].startswith(os.path.abspath(s.root)) else c['path']}"
                  + GRAY("  (new file)" if not c["existed"] else ""))
        print()
        return
    k = int(arg) if arg.isdigit() else 1
    done = checkpoint_restore(cps[-k:])
    for c in done:
        print(OCEAN(DOT) + " " + BOLD("Undo") + GRAY(f"({os.path.basename(c['path'])})") + GRAY("\n  ⎿  ")
              + ("restored as it was" if c["existed"] else "removed (it did not exist before)"))
    s.msgs.append({"role": "user", "content": f"NOTE: the user undid your last {len(done)} file change(s); those files are back to "
                                              "their earlier state. Re-read them before changing them again."})


def rewind_cmd(s, arg):
    cps = checkpoints(s)
    if not arg.isdigit():
        return undo_cmd(s, "list")
    n = int(arg)
    later = [c for c in cps if c["n"] >= n]
    if not later:
        print(GRAY(f"  no checkpoint {n}"))
        return
    done = checkpoint_restore(later)
    print(OCEAN(DOT) + " " + BOLD("Rewind") + GRAY(f"  ⎿  {len(done)} change(s) undone; files are as they were before checkpoint {n}"))
    s.msgs.append({"role": "user", "content": f"NOTE: the user rewound {len(done)} of your file changes. Re-read files before editing."})


MODELS = [
    ("cloud", "Ocean Code Cloud", "aioceanblue.com", "the champion Ocean Blue + super-agent brain; Premium $5/month (/key)"),
    ("claude", "Claude (your own key)", "Anthropic", "bring your own Anthropic API key (paid per token)"),
    ("auto", "auto", "picks for you", "Ocean Code Cloud when your license is active"),
]


def model_state(s, key):
    """(plain word, coloured text) for one model, without sending it a job."""
    b = s.cfg["brains"].get(key) or {}
    if key == "auto":
        return "ready", GREEN("● ready")
    if time.time() < s.brains.stuck_until.get(key, 0):
        return "skipped", YEL("● failed recently, skipped for now")
    if key == "claude":
        return ("ready", GREEN("● key set")) if s.brains.ready("claude") else ("needs key", YEL("○ needs an Anthropic API key"))
    if key == "cloud":
        return ("ready", GREEN("● license active")) if s.brains.ready("cloud") else ("needs key", YEL("○ needs a license key (/key)"))
    if key == "free":
        return "ready", GREEN("● via ssh research")
    if not b.get("base_url"):
        return "no endpoint", YEL("○ no endpoint yet")
    if not b.get("api_key"):
        return "no key", RED("○ no key")
    st = s.brains.gpu_state(b) if key in ("fast", "max") else ""
    return {"ready": ("ready", GREEN("● warm")), "cold": ("cold", YEL("◐ cold: first answer ~80 s")),
            "jammed": ("jammed", RED("○ jammed queue"))}.get(st, ("ready", GREEN("● ready")))


def models_table(s):
    sp = speed_load(fresh_only=False)
    print("\n  " + BOLD(OCEAN("MODELS")) + DIM(f"   now: {s.brain}  ·  /models NAME or NUMBER to switch  ·  /models test to time them"))
    for i, (key, name, where, note) in enumerate(MODELS, 1):
        _, st = model_state(s, key)
        m = sp.get(key) or {}
        speed = (GREEN(f"{m['first_s']}s start · {m['tok_s']} tok/s") if m.get("ok") and "first_s" in m else DIM("not timed yet"))
        cur = GOLD("▶") if s.brain == key else " "
        print(f"  {cur} {FOAM(str(i))}  {OCEAN(f'{key:<6}')} {BOLD(name[:30]):<30}  {DIM(where[:16]):<16}  {st}")
        print(f"         {DIM(note)}  ·  {speed}")
    print()


def set_model(s, arg):
    keys = [k for k, *_ in MODELS]
    if arg.isdigit() and 1 <= int(arg) <= len(keys):
        arg = keys[int(arg) - 1]
    if arg not in keys:
        print(RED(f"  no model {arg!r}") + DIM("  · /models to see them"))
        return False
    word, st = model_state(s, arg)
    if word in ("needs key", "no endpoint", "no key"):
        print(YEL(f"  {arg} can't run yet: ") + st + DIM("  · staying on " + s.brain))
        return False
    s.brain = arg
    s.cfg["brain"] = arg
    save_cfg(s.cfg)
    print(DIM("  model → ") + FOAM(brain_desc(s)))
    if arg in ("auto", "fast", "max"):
        s.brains.prewarm()
    return True


def brains_table(s):
    cfg = s.cfg
    print("\n  " + BOLD("Brains") + DIM(f"   (now: {s.brain})"))
    c = cfg["brains"].get("claude") or {}
    cst = (GREEN("● ready") if s.brains.ready("claude") else YEL("● failed, skipped for now")
           if time.time() < s.brains.stuck_until.get("claude", 0) else YEL("○ needs an Anthropic API key"))
    print(f"    {FOAM('claude')}  {c.get('label', '') + ' · smartest · paid':<32} {cst}")
    for k in ("fast", "max"):
        b = cfg["brains"].get(k) or {}
        if s.brains.ready(k):
            state = GREEN("● ready") + (DIM(f" ({s.brains.warm})") if k == "fast" and s.brains.warm else "")
        elif b.get("base_url") and time.time() < s.brains.stuck_until.get(k, 0):
            state = YEL("● stuck, skipped for now")
        else:
            state = YEL("○ no endpoint yet") if not b.get("base_url") else RED("○ no key")
        print(f"    {FOAM(k):<4}  {b.get('label', ''):<32} {state}")
    t = s.brains.tunnel
    if t and t.ensure():
        for b in t.brains():
            st = GREEN("● idle") if b["healthy"] and b["in_flight"] == 0 else YEL(f"● busy ({b['in_flight']})") if b["healthy"] else RED("○ down")
            print(f"    {FOAM('free')}  {b['name'] + ' · CPU · $0':<32} {st}")
    else:
        print(f"    {FOAM('free')}  {'Ocean Blue CPU brains':<32} {RED('○ unreachable')} (ssh {cfg['brains']['free'].get('host')})")
    print()


def show_speed(s, limit_s=60):
    print(DIM(f"  timing every brain with one tiny question (up to {int(limit_s)} s; a jammed GPU is skipped, not paid for) …"))
    sp = Spinner(fixed="Timing the brains", who="").start() if TTY else None
    try:
        res = s.brains.speedtest(limit_s=limit_s)
    finally:
        if sp:
            sp.stop()
    label = {"fast": "fast  " + (s.cfg["brains"]["fast"].get("label") or ""), "max": "max   " + (s.cfg["brains"]["max"].get("label") or "")}
    print("\n  " + BOLD("Speed right now"))
    rows = [(n, v) for n, v in res.items() if n != "free"]
    for n, v in sorted(rows, key=lambda r: (not r[1].get("ok"), r[1].get("score", 1e9))):
        name = label.get(n) or ("free  " + n[5:] + " · CPU · $0")
        if v.get("ok"):
            print(f"    {name:<42} " + GREEN(f"{v['first_s']:>6}s to start · {v['tok_s']:>5} tok/s") + DIM(f"  ≈ {v['score']:.0f}s per step"))
        else:
            print(f"    {name:<42} " + RED("no answer") + DIM("  " + str(v.get("why", ""))[:90]))
    good = sorted((v["score"], n) for n, v in res.items() if n in ("fast", "max", "free") and v.get("ok"))
    if not good:
        print(YEL("\n  No Ocean Blue brain answered. auto will keep trying the free CPU brains; nothing here is fast right now."))
    else:
        sc, n = good[0]
        print("\n  " + GREEN("auto will use: ") + FOAM(n) + DIM(f" for the next 15 minutes (about {sc:.0f}s for one step)")
              + (YEL("  · that is slow: an agent step should take seconds") if sc > 60 else ""))
    print()
    return res


def brain_desc(s):
    if s.brain == "auto":
        return ("auto · Claude Fable 5.2 first, then Ocean Blue GPU, then free CPU" if s.brains.ready("claude")
                else "auto · the Ocean Blue brain that measured fastest (/speed); GPU first when unmeasured")
    return {"claude": "claude · Claude Fable 5.2, Anthropic's most capable model (paid per token)",
            "free": "free · Ocean Blue CPU brains ($0)",
            "fast": "fast · Blue-5 7B on GPU", "max": "max · Blue-20 32.8B, the smartest Ocean Blue", "env": "custom endpoint"}.get(s.brain, s.brain)


def reveal(lines, delay=0.018):
    """v1.6: lines appear one after another (a quick draw-in), instantly when this is not a terminal."""
    for ln in lines:
        print(ln)
        if TTY:
            sys.stdout.flush()
            time.sleep(delay)


def update_notice(s):
    """v1.6: ask the gateway which version is current; say so when this copy is older. Never blocks long or fails loudly."""
    base = (s.cfg["brains"].get("cloud") or {}).get("base_url") or "https://aioceanblue.com/api/oc/v1"
    try:
        req = urllib.request.Request(base.rstrip("/") + "/version", headers={"User-Agent": "OceanCode/" + VERSION})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            d = json.load(r)
        new = tuple(int(x) for x in str(d.get("version", "0")).split(".")[:3])
        if new > tuple(int(x) for x in VERSION.split(".")[:3]):
            print(OCEAN(" ⬆ ") + BOLD(f"Ocean Code {d['version']} is out") + GRAY(f" · {d.get('how', 'update')} · {d.get('url', '')}"))
    except Exception:  # noqa: BLE001
        pass


OC_ART = [
    "  ___   ___ ___   _   _  _    ___ ___  ___  ___ ",
    " / _ \\ / __| __| /_\\ | \\| |  / __/ _ \\|   \\| __|",
    "| (_) | (__| _| / _ \\| .` | | (_| (_) | |) | _| ",
    " \\___/ \\___|___/_/ \\_\\_|\\_|  \\___\\___/|___/|___|",
]


def ocean_art(indent="  "):
    """v3.1 digital-art OCEAN CODE wordmark, ocean-gradient. Shown at launch; falls back to a small mark on narrow terminals."""
    if ui_width() < len(OC_ART[0]) + 4 or not TTY:
        return [OCEAN("≋ ") + BOLD("OCEAN CODE")]
    grad = [25, 26, 32, 38, 45, 51, 45, 38]
    out = []
    for i, ln in enumerate(OC_ART):
        out.append(indent + (col(f"38;5;{grad[i % len(grad)]}", ln) if TTY else ln))
    return out


def welcome_code(s):
    """v1.4 clean welcome: a small box, a short getting-started list, nothing else (Claude-Code-style layout, Ocean brand).
    v1.6: it draws in line by line, the logo shimmers once. v3.1: a digital-art OCEAN CODE wordmark on top."""
    w = min(ui_width(), 72)
    print()
    for ln in ocean_art():                              # v3.1: the digital-art wordmark
        print(ln)
    print()
    if TTY:                                            # the logo catches the light once
        title = " super agent · " + ((s.cfg.get("brains", {}).get(s.brain, {}) or {}).get("model") or s.brain)
        for i in range(0, len(title) + 10, 3):
            sys.stdout.write("\r " + OCEAN("≋") + shimmer(title, i) + "\033[K")
            sys.stdout.flush()
            time.sleep(0.012)
        sys.stdout.write("\r\033[K")
    who = "Ocean Code Cloud" if s.brain == "cloud" or (s.brain == "auto" and s.brains.ready("cloud") and not s.brains.ready("fast")) \
        else (s.brains.last.get("label") or s.brain)
    reveal(box([OCEAN("≋") + " Welcome to " + BOLD("Ocean Code") + GRAY(f"  v{VERSION}"),
                "",
                GRAY("  /help for help, /models for models, /status for your setup"),
                "",
                GRAY(f"  cwd: {s.root}"),
                GRAY(f"  brain: {who}" + ("  ·  super agent on" if s.super_on else ""))], color=GRAY, width=w).split("\n"))
    print()
    reveal([GRAY(" Tips for getting started:"), ""]
           + [GRAY(f" {i}. {t}") for i, t in enumerate(["Ask Ocean Code to build, fix or explain something in this folder",
                                                        "It plans, runs the code to prove it, checks its own work and signs every step",
                                                        "Use /models to pick a brain, /theme to change the look",
                                                        "Be specific for the best results"], 1)]
           + ["", GRAY(" ※ Tip: ") + GRAY(random.choice(TIPS))], delay=0.03)
    update_notice(s)


def welcome(s):
    if THEME == "code":
        return welcome_code(s)
    print()
    if THEME == "military":
        w = ui_width()
        bar = f" RESTRICTED // OMEGA OPERATOR ONLY // {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())} "
        print(col("30;48;5;106", bar.center(w)) if TTY else bar)
        grad = [58, 64, 70, 106, 112, 148, 214]
        for i, ln in enumerate(BANNER.strip("\n").splitlines()):
            print(" " + (col(f"38;5;{grad[min(i, len(grad) - 1)]}", ln) if TTY else ln))
    else:
        grad = [25, 26, 32, 38, 45, 51]
        ban = [col(f"38;5;{grad[min(i, len(grad) - 1)]}", ln) if TTY else ln for i, ln in enumerate(BANNER.strip("\n").splitlines())]
        wide = shutil.get_terminal_size((90, 20)).columns >= 84
        for ln in jelly_lines(side=ban if wide else None):
            print(" " + ln)
    _, kept = learn_rows()
    title = (BOLD(OCEAN(WAVE + " OCEAN CODE // SUPER AGENT")) + " " + col("30;48;5;214", " PREMIUM ") if THEME == "military" else BOLD(OCEAN(WAVE + " Ocean Code")))
    print(box([title + DIM(f"  v{VERSION}  ·  your own models, your terminal"),
               "",
               DIM("super    ") + (GREEN("ARMED") + DIM(" · plan → act → verify → self-critique → fix → seal  (/super off)")
                                   if s.super_on else DIM("off · /super on")),
               DIM("brain    ") + FOAM(brain_desc(s)),
               DIM("folder   ") + s.root,
               DIM("mode     ") + {"ask": "asks before edits and commands", "edits": "auto-accepts edits, asks before commands",
                                   "yes": YEL("never asks (careful)")}[s.mode],
               DIM("learning ") + f"{len(kept)} lessons kept for Ocean Blue" + DIM(" (Claude's answers are never trained on)"),
               DIM("proof    ") + ("every step signed with AgentProof" + DIM(" · /proof") if s.proof.on and s.proof._load()
                                   else DIM("off")),
               DIM("memory   ") + (f"recalls your {len(kept)} verified lessons when a task looks alike" if s.recall_on else DIM("off")),
               DIM("check    ") + (FOAM(s.verify_cmd[:60]) + DIM(" runs after edits") if s.verify_cmd
                                   else DIM("none yet · /verify pytest -q")),
               "",
               DIM("tip: " + random.choice(TIPS))]))


def status_line(s):
    if THEME == "code":     # v1.4: the short right-hand hint under the input box
        b = {"auto": "auto", "free": "free CPU", "fast": "Blue-5", "max": "Blue-20", "claude": "Claude", "env": "custom"}.get(s.brain, s.brain)
        warm = {"warm": " ●", "waking": " ◐", "cold": " ○", "jammed": " ○"}.get(s.brains.warm, "")
        mode = {"ask": "", "edits": " · ⏵⏵ accept edits on", "yes": " · ⏵⏵ bypass permissions"}.get(s.mode, "")
        return f"{b}{warm}{mode}" + (" · super" if getattr(s, "super_on", False) else "")
    w = s.brains.warm
    dot = {"waking": YEL("◐"), "warm": GREEN("●"), "cold": RED("○"), "jammed": RED("○")}.get(w, OCEAN("●"))
    b = {"auto": "auto", "free": "free CPU", "fast": "Blue-5 GPU", "max": "Blue-20", "claude": "Claude Fable 5.2",
         "env": "custom"}.get(s.brain, s.brain)
    gpu = ({"waking": " waking", "warm": " warm", "cold": " cold", "jammed": " GPU jammed, skipped"}.get(w, "")
           if s.brain in ("auto", "fast", "max") else "")
    folder = s.root if len(s.root) < 34 else "…" + s.root[-32:]
    tok = s.tokens["in"] + s.tokens["out"]
    np_ = ""
    if DECK is not None and DECK.now_playing.get("title"):
        np_ = DIM("  ·  ") + YEL("♪ " + DECK.now_playing["title"][:28])
    sup = (DIM("  ·  ") + GREEN("SUPER")) if getattr(s, "super_on", False) else ""
    return ("  " + dot + " " + FOAM(b) + DIM(gpu) + sup + DIM("  ·  ") + DIM(f"{tok:,} tokens") + DIM("  ·  ") + DIM(s.mode + " mode")
            + DIM("  ·  ") + DIM(folder) + np_ + DIM("  ·  / for commands"))


def open_deck(s, show=True):
    """v0.8: start the live deck once and pop it up (cfg "deck": false turns the automatic pop-up off)."""
    global DECK
    if DK is None:
        return None
    if DECK is None:
        DECK = DK.Deck().start()
        deck("status", word="Ocean Blue is standing by")
        deck("tokens", total=s.tokens["in"] + s.tokens["out"], brain=brain_desc(s))
    if show:
        DECK.open()
        print(DIM("  ⎿ live deck: ") + FOAM(DECK.url.split("?")[0]) + DIM(" (watch Ocean Blue work · music · TV)"))
    return DECK


def music_cmd(s, arg):
    d = open_deck(s, show=DECK is None)
    if d is None:
        print(RED("  the deck isn't available (ocean_deck.py missing)"))
        return
    a = (arg or "on").lower()
    if a in ("on", "play", "start", "enable"):
        d.cmd("music_play")
        print(YEL("  ♪ music on") + DIM(" · your Omega dashboard library · /music next · pause · save · starred|playlist|discover · stop"))
    elif a in ("pause", "next", "stop"):
        d.cmd("music_" + a)
        print(DIM(f"  ♪ {a}"))
    elif a in ("starred", "stars", "playlist", "discover", "feed"):
        d.cmd("music_src", which={"stars": "stars", "starred": "stars", "discover": "feed"}.get(a, a))
        print(DIM(f"  ♪ playing from {a}"))
    elif a == "save":
        ok, where = DK.save_song(d.now_playing)
        print((YEL("  ♪ saved: ") + FOAM(d.now_playing.get("title", "")) + DIM(f" · {where}")) if ok else RED(f"  {where}"))
    else:
        print(DIM("  /music [on|pause|next|stop|save|starred|playlist|discover]"))


def tv_cmd(s, arg):
    d = open_deck(s, show=DECK is None)
    if d is None:
        print(RED("  the deck isn't available (ocean_deck.py missing)"))
        return
    a = (arg or "on").lower()
    if a in ("on", "start"):
        d.cmd("tv_on")
        print(FOAM("  📺 TV on") + DIM(" · live Earth from GOES satellites, NASA, park cameras · flips channels by itself · /tv next · off"))
    elif a == "off":
        d.cmd("tv_off")
        print(DIM("  📺 TV off"))
    elif a in ("next", "flip"):
        d.cmd("tv_next")
    elif a in ("stay", "hold"):
        d.cmd("tv_flip", on=False)
        print(DIM("  📺 staying on this channel"))
    else:
        print(DIM("  /tv [on|off|next|stay]"))


def fork_cmd(s, task):
    """/fork TASK: a second Ocean Code works on TASK in its own window (it asks before it edits or runs anything)."""
    if not task:
        print(DIM("  /fork TASK  e.g. /fork write tests for calc.py"))
        return
    s.forks = getattr(s, "forks", 0) + 1
    me = os.path.abspath(__file__)
    args = [sys.executable, me, "--brain", s.brain if s.brain != "auto" else "fast", "--cwd", s.root, "-p", task]
    try:
        if os.name == "nt":
            subprocess.Popen(["cmd", "/c", "start", f"Ocean fork {s.forks}", "cmd", "/k"] + args,
                             env=dict(os.environ, OCEAN_NO_GATE="1", PYTHONIOENCODING="utf-8"))
        else:
            log = os.path.join(HOME, f"fork_{s.forks}.log")
            subprocess.Popen(args, stdout=open(log, "w"), stderr=subprocess.STDOUT, env=dict(os.environ, OCEAN_NO_GATE="1"))
        print(FOAM(f"  ⑂ fork {s.forks} launched") + DIM(f" · {task[:80]} · " + ("its own window" if os.name == "nt" else "log ~/.ocean/fork_*.log")))
        deck("fork", text=f"fork {s.forks}: {task[:200]}")
    except OSError as e:
        print(RED(f"  fork failed: {e}"))


def agents_cmd(s, arg):
    print(GRAY("  /agents is not part of this edition"))


def repl(s):
    if DK is not None and s.cfg.get("deck", True) and os.environ.get("OCEAN_NO_DECK") != "1":
        try:
            open_deck(s, show=True)
        except Exception as e:  # noqa: BLE001
            print(DIM(f"  (deck not started: {e})"))
    global CUR_SESSION
    CUR_SESSION = s
    hud = HUDM.get(bool(s.cfg.get("hud", THEME != "code")), THEME) if HUDM is not None else None   # the clean look has no HUD bar
    if hud is not None:                                  # pin the HUD first, so the banner prints underneath it
        hud.setup()
        atexit.register(hud.teardown)
        hud.draw(s)
    welcome(s)
    try:
        boot_learn(s)                         # v3.1: snapshot the infra + load prior-session learning
    except Exception as e:  # noqa: BLE001
        print(DIM(f"  (boot-learn skipped: {e})"))
    if s.brain in ("auto", "fast", "max"):
        s.brains.prewarm()
    last_np = ""
    while True:
        try:
            print()
            if DECK is not None and DECK.now_playing.get("title") and DECK.now_playing.get("id") != last_np:
                last_np = DECK.now_playing.get("id")
                print(YEL("  ♪ NOW PLAYING  ") + FOAM(DECK.now_playing["title"]) + DIM("  —  " + DECK.now_playing.get("channel", ""))
                      + DIM("   (/music save keeps it)"))
            if hud is not None:
                hud.draw(s)
            line = input_box(status_line(s)).strip()
        except (EOFError, KeyboardInterrupt):
            print(FOAM("\n  ° o ") + DIM("bye 🌊"))
            return
        if not line:
            continue
        line = shell_flags_to_slash(line)
        egg = easter_egg(line)
        if egg:
            print(egg)
            continue
        s.brains.touch()
        if DK is not None and not line.startswith("/") and len(line) < 60:     # "turn the TV on" in plain words
            if DK.TV_WORDS.search(line):
                tv_cmd(s, "on")
                continue
            if DK.TV_OFF.search(line):
                tv_cmd(s, "off")
                continue
        if line.startswith("/"):
            cmd, _, arg = line.partition(" ")
            arg = arg.strip()
            if cmd == "/music":
                music_cmd(s, arg)
                continue
            if cmd == "/tv":
                tv_cmd(s, arg)
                continue
            if cmd == "/deck":
                open_deck(s, show=True)
                continue
            if cmd == "/permissions":       # v0.9: approve-everything is saved; this shows it or switches it
                if arg in ("ask", "off"):
                    s.cfg["auto_approve"], s.mode = False, "ask"
                    save_cfg(s.cfg)
                elif arg in ("all", "on", "approve"):
                    s.cfg["auto_approve"], s.mode = True, "yes"
                    save_cfg(s.cfg)
                print(DIM("  permissions: ") + (GREEN("approve everything (saved)") if s.cfg.get("auto_approve") else FOAM(s.mode + " mode"))
                      + DIM(" · data-destroying commands always ask · /permissions ask|all"))
                continue
            if cmd == "/fork":
                fork_cmd(s, arg)
                continue
            if cmd == "/agents":
                agents_cmd(s, arg)
                continue
            if cmd == "/lock" and GATE is not None:
                if not GATE.gate():
                    print(RED("  locked out"))
                    return
                continue
            if cmd == "/passcode" and GATE is not None:
                GATE.change_code()
                continue
            if cmd == "/warm":     # v0.7: keep the GPU warm while you chat (on = 300 s after your last message)
                span = {"on": 300, "off": 0}.get(arg, int(arg) if arg.isdigit() else None)
                if span is not None:
                    s.cfg["keep_warm_s"] = span
                    save_cfg(s.cfg)
                    if span:
                        s.brains.keep_warm()
                print(DIM(f"  keep-warm: {'off' if not s.cfg.get('keep_warm_s', 300) else str(s.cfg.get('keep_warm_s', 300)) + ' s after your last message (GPU billed while warm)'}"))
                continue
            if cmd in ("/exit", "/quit"):
                print(DIM("  bye 🌊"))
                return
            elif cmd in ("/help", "/"):
                show_help()
            elif cmd == "/clear":
                s.msgs, s.todos = s.msgs[:1], []
                s.id = time.strftime("%Y%m%d-%H%M%S")
                print(DIM("  fresh start"))
            elif cmd == "/brain":
                if arg in ("free", "fast", "max", "claude", "auto"):
                    s.brain = arg
                    s.cfg["brain"] = arg
                    save_cfg(s.cfg)
                    print(DIM("  brain → ") + FOAM(brain_desc(s)))
                    if arg in ("auto", "fast", "max"):
                        s.brains.prewarm()
                else:
                    brains_table(s)
            elif cmd == "/key":
                cb = s.cfg["brains"].setdefault("cloud", default_cfg()["brains"]["cloud"])
                if re.fullmatch(r"ocx_[A-Za-z0-9]{20,64}", arg or ""):
                    cb["api_key"] = arg
                    try:
                        req = urllib.request.Request(cb["base_url"].rstrip("/") + "/me", headers={"Authorization": "Bearer " + arg,
                                                                                                  "User-Agent": "OceanCode/" + VERSION})
                        with urllib.request.urlopen(req, timeout=20) as r:
                            d = json.load(r)
                        s.brain = s.cfg["brain"] = "cloud"
                        save_cfg(s.cfg)
                        print(GREEN("  ⎿ license active: ") + FOAM(f"{d.get('tier')}") + GRAY(f" · {d.get('steps_today')}/{d.get('cap')} steps today"
                                                                                               f" · champion {d.get('brain')} · brain → cloud"))
                    except Exception as e:  # noqa: BLE001
                        cb["api_key"] = ""
                        print(RED(f"  that key was not accepted ({getattr(e, 'code', type(e).__name__)})"))
                elif arg:
                    print(RED("  a license key looks like ocx_... (from the page after checkout)"))
                else:
                    k = cb.get("api_key") or ""
                    print(GRAY("  license: ") + (FOAM(k[:8] + "…") if k else GRAY("none · buy Premium: https://buy.stripe.com/7sY8wOdf14t7bVx2JOa7E3p, then /key ocx_...")))
            elif cmd == "/version":
                print(f"  Ocean Code {VERSION}")
            elif cmd in ("/rain", "/matrix"):
                if GATE is not None and hasattr(GATE, "rain"):
                    GATE.rain(4.0)
                else:
                    binary_rain(4.0)
            elif cmd == "/shadow" and GATE is not None and hasattr(GATE, "show_shadow"):
                GATE.show_shadow()
            elif cmd == "/coffee":
                coffee()
            elif cmd == "/iq":
                iq_cmd(s.cfg, arg)
            elif cmd == "/evolve":
                try:
                    import ocean_evolve
                    m = re.match(r"\s*loop\s*(\d+)?", arg or "")
                    if m:
                        ocean_evolve.loop(sys.modules[__name__], s.cfg, int(m.group(1) or 3))
                    else:
                        ocean_evolve.evolve(sys.modules[__name__], s.cfg)
                except ImportError:
                    print(RED("  ocean_evolve.py is not installed next to ocean_code.py"))
                except KeyboardInterrupt:
                    print(YEL("\n  ⎿ evolve stopped"))
            elif cmd == "/probe":
                probe_cmd(s.cfg, arg, open_html=True)
            elif cmd == "/talk":
                talk_cmd(s, arg)
            elif cmd == "/roadmap":
                roadmap_cmd(s, arg)
            elif cmd == "/wink":
                wink_cmd(s, arg)
            elif cmd == "/router":
                router_cmd(s, arg)
            elif cmd == "/gpu":
                gpu_cmd(s, arg)
            elif cmd == "/review":
                review_cmd(s, arg)
            elif cmd in ("/where", "/me"):
                where_cmd(s, arg)
            elif cmd == "/undo":
                undo_cmd(s, arg)
            elif cmd == "/rewind":
                rewind_cmd(s, arg)
            elif cmd == "/models":
                if arg == "test":
                    try:
                        show_speed(s)
                    except KeyboardInterrupt:
                        print(YEL("\n  ⎿ speed test stopped"))
                elif arg:
                    set_model(s, arg)
                else:
                    models_table(s)
            elif cmd == "/super":
                if arg in ("on", "off"):
                    s.super_on = arg == "on"
                    s.cfg["super"] = s.super_on
                    save_cfg(s.cfg)
                    print(DIM("  super agent ") + (GREEN("ARMED") if s.super_on else DIM("off")))
                elif arg:
                    try:
                        s.super_turn(arg)
                    except KeyboardInterrupt:
                        print(YEL("\n  ⎿ mission stopped"))
                else:
                    print(DIM("  super agent: ") + (GREEN("ARMED") if s.super_on else DIM("off"))
                          + DIM("  · plan → act → verify → self-critique → fix → seal  ·  /super on|off  ·  /super GOAL"))
            elif cmd == "/location" and OT:
                if arg in ("", "show"):
                    r = OT.location_get()
                    print(DIM("  location: ") + (FOAM(r["where"]) + DIM(f"  ({r.get('source')}, {r.get('when')})") if r.get("where")
                                                 else DIM("not set · /location auto  or  /location Dallas, TX")))
                elif arg == "off":
                    try:
                        os.remove(OT.LOC_PATH)
                    except OSError:
                        pass
                    print(DIM("  location forgotten"))
                elif arg == "share":
                    r = OT.location_get()
                    if not r.get("where"):
                        print(YEL("  set it first: /location auto  or  /location CITY"))
                    else:
                        try:
                            print(DIM("  ⎿ WINK: ") + FOAM(OT.location_share(r)[:120]))
                        except Exception as e:  # noqa: BLE001
                            print(RED(f"  WINK share failed: {type(e).__name__}: {str(e)[:120]}"))
                else:
                    share = arg.endswith(" share")
                    arg2 = arg[:-6].strip() if share else arg
                    r = OT.location_set(auto=True) if arg2 == "auto" else OT.location_set(text=arg2)
                    if not r:
                        print(YEL("  Windows location is off or not allowed · turn on Settings > Privacy > Location, or type it: /location CITY"))
                    else:
                        print(DIM("  location → ") + FOAM(r["where"]) + DIM(f"  ({r['source']})  · the agent now knows where you are"))
                        s.msgs[0]["content"] = system_prompt(s.root, True, with_map=bool(s.cfg.get("repo_map", True)))
                        if share:
                            try:
                                print(DIM("  ⎿ WINK: ") + FOAM(OT.location_share(r)[:120]))
                            except Exception as e:  # noqa: BLE001
                                print(RED(f"  WINK share failed: {type(e).__name__}: {str(e)[:120]}"))
            elif cmd == "/mcp" and OT:
                parts = arg.split(None, 2)
                a = {"server": parts[0]} if parts else {}
                if len(parts) > 1:
                    a["tool"] = parts[1]
                    try:
                        a["args"] = json.loads(parts[2]) if len(parts) > 2 else {}
                    except ValueError:
                        print(RED("  args must be JSON, e.g. /mcp wink wink_tail {\"n\": 10}"))
                        continue
                print(DIM(OT.t_mcp(s.root, a)[:3000]))
            elif cmd == "/import" and OT:
                if arg != "claude":
                    print(DIM("  /import claude  · copy your Claude Code skills (open-licensed ones) into Ocean Code"))
                else:
                    c, sk = OT.import_claude_skills()
                    print(GREEN(f"  ⎿ {len(c)} skills copied") + DIM(" → " + os.path.join(HOME, "skills")))
                    for n, why in sk:
                        print(DIM(f"     skipped {n}: {why}"))
                    s.msgs[0]["content"] = system_prompt(s.root, True, with_map=bool(s.cfg.get("repo_map", True)))
            elif cmd == "/skill":
                parts = arg.split(None, 1)
                sub = parts[0] if parts else ""
                if sub == "install" and len(parts) > 1:
                    result, err = skill_install(parts[1])
                    if err:
                        print(RED("  ⎿ ✗ " + err))
                    else:
                        skill_name, desc, sha = result
                        print(GREEN(f"  ⎿ installed '{skill_name}'") + DIM(f"  {desc[:80]}  ·  {parts[1]}@{sha}"))
                        s.msgs[0]["content"] = system_prompt(s.root, True, with_map=bool(s.cfg.get("repo_map", True)))
                elif sub == "list" or not sub:
                    sk = find_skills(s.root)
                    if not sk:
                        print(DIM("  no skills installed  ·  /skill install OWNER/REPO"))
                    for n, info in sk.items():
                        meta_p = os.path.join(os.path.dirname(info["path"]), ".ocean_skill_meta.json")
                        badge = ""
                        if os.path.isfile(meta_p):
                            try:
                                sm = json.load(open(meta_p, encoding="utf-8"))
                                badge = DIM(f"  [{sm.get('source')}@{sm.get('sha')}]")
                            except (OSError, ValueError):
                                pass
                        print("  " + FOAM(n) + DIM(" -- " + info["description"][:80]) + badge)
                else:
                    print(DIM("  /skill install OWNER/REPO  ·  /skill list"))
            elif cmd == "/theme":
                if arg in ("military", "ocean", "code", "reef", "midnight", "sunrise"):
                    s.cfg["theme"] = arg
                    save_cfg(s.cfg)
                    print(DIM("  theme → ") + FOAM(arg) + DIM("  (takes effect next time you open Ocean Code)"))
                else:
                    print(DIM("  theme: ") + FOAM(THEME) + DIM("  · /theme military|ocean|code|reef|midnight|sunrise"))
            elif cmd == "/brains":
                brains_table(s)
            elif cmd == "/speed":
                try:
                    show_speed(s)
                except KeyboardInterrupt:
                    print(YEL("\n  ⎿ speed test stopped"))
            elif cmd == "/browser":
                a = {"action": "close"} if arg == "close" else {"action": "open", "url": arg if re.match(r"^https?://", arg) else
                                                                 ("https://" + arg if arg else "https://playlanturn.com")}
                try:
                    out = t_browser(s.root, a, s)
                    print(DIM("  " + out.splitlines()[0][:140]))
                except OSError as e:
                    print(RED(f"  browser: {e}"))
            elif cmd == "/council":
                if not arg:
                    print(DIM("  /council QUESTION  · every ready brain answers at once, they vote, the strongest settles it"))
                else:
                    try:
                        council(s, arg)
                    except KeyboardInterrupt:
                        print(YEL("\n  ⎿ council stopped"))
            elif cmd == "/proof":
                v = s.proof.verify()
                if not s.proof.on:
                    print(DIM('  proof is off ("proof": false in the config)'))
                elif v is None:
                    print(DIM("  nothing signed yet in this session" + (f" ({s.proof.err})" if s.proof.err else "")))
                else:
                    ok, msg, n, pub = v
                    print(f"\n  {BOLD('AgentProof record of this session')}\n    " + (GREEN("✓ VALID  ") if ok else RED("✗ INVALID  ")) + msg
                          + f"\n    log         {s.proof.path()}\n    public key  {pub}\n"
                          + DIM("    anyone can check it:  python agentproof_local.py verify LOG --pubkey KEY\n"
                                "    It holds hashes, not your code. It proves what was done and in what order, not that it was right.\n"))
            elif cmd == "/verify":
                if arg == "off":
                    set_verify(s, "")
                    print(DIM("  check off"))
                elif arg:
                    set_verify(s, arg)
                    print(DIM("  after edits Ocean Code will run: ") + FOAM(arg) + DIM("  (saved in ./.ocean/settings.json)"))
                else:
                    print(DIM("  check: ") + (FOAM(s.verify_cmd) if s.verify_cmd else DIM("none · /verify pytest -q")))
            elif cmd == "/jelly":
                jelly_swim()
            elif cmd == "/bench":
                try:
                    bench(s.cfg, brain=s.brain)
                except KeyboardInterrupt:
                    print(YEL("\n  ⎿ bench stopped"))
            elif cmd == "/map":
                print(DIM(repo_map(s.root, budget=2500) or "  (no source files found here)"))
            elif cmd == "/mode":
                if arg in ("ask", "edits", "yes"):
                    s.mode = arg
                print(DIM("  mode: ") + FOAM(s.mode))
            elif cmd == "/compact":
                s.compact()
            elif cmd == "/todos":
                s.show_todos() if s.todos else print(DIM("  no plan yet"))
            elif cmd in ("/good", "/bad"):
                if not s.last_lesson:
                    print(DIM("  nothing to rate yet (only finished answers from Ocean Blue can be rated)"))
                else:
                    learn_rate(s.last_lesson, 1 if cmd == "/good" else -1)
                    print(GREEN("  ✓ kept as a lesson for Ocean Blue") if cmd == "/good" else YEL("  ✗ marked bad: it will never be trained on"))
            elif cmd == "/learn":
                if arg == "push":
                    sp = Spinner(fixed="Sending lessons", who="").start()
                    try:
                        msg = learn_push(s.cfg)
                    finally:
                        sp.stop()
                    print("  " + msg)
                elif arg.startswith("import"):
                    f = os.path.expanduser(arg[6:].strip().strip('"'))
                    if not os.path.isfile(f):
                        print(RED(f"  no such file: {f}"))
                    else:
                        n, bad = learn_import(f)
                        print(GREEN(f"  imported {n} lessons") + (DIM(f" ({bad} rows skipped: not a Q&A, or looked like a secret)") if bad else ""))
                else:
                    rows, kept = learn_rows()
                    good = sum(1 for r in rows if r["meta"].get("rating", 0) > 0)
                    badn = sum(1 for r in rows if r["meta"].get("rating", 0) < 0)
                    ver = sum(1 for r in rows if r["meta"].get("verified"))
                    try:
                        sent = len(json.load(open(os.path.join(LEARN_DIR, "sent.json"), encoding="utf-8")))
                    except (OSError, ValueError):
                        sent = 0
                    print(f"\n  {BOLD('What Ocean Blue is learning from you')}\n"
                          f"    tasks seen          {len(rows)}\n    verified by a run   {ver}\n    rated good / bad    {good} / {badn}\n"
                          f"    {BOLD('kept as lessons')}     {GREEN(str(len(kept)))}\n    sent to trainer     {sent}\n"
                          + DIM(f"    stored in {LEARN_DIR}\n    /learn push sends new ones · /learn import FILE.jsonl adds your own data\n"))
            elif cmd == "/resume":
                ss = list_sessions(s.root)[:9]
                if not ss:
                    print(DIM("  no earlier sessions in this folder"))
                    continue
                for i, d in enumerate(ss, 1):
                    print(f"  {OCEAN(str(i))}  {time.strftime('%m-%d %H:%M', time.localtime(d['t']))}  {d.get('title', '')}")
                pick = input(OCEAN("  which? ")).strip()
                if pick.isdigit() and 1 <= int(pick) <= len(ss):
                    s.load(ss[int(pick) - 1])
                    print(GREEN("  resumed: ") + s.title())
            elif cmd in ("/status", "/cost"):
                last = s.brains.last
                print(f"\n  {BOLD('Ocean Code')} v{VERSION}\n  brain    {brain_desc(s)} (last answer: {last.get('brain') or last.get('label') or '-'})\n"
                      f"  folder   {s.root}\n  tokens   {s.tokens['in']:,} in / {s.tokens['out']:,} out\n"
                      f"  GPU time {s.brains.gpu_s:.0f}s this session (RunPod bills per second while a GPU works; CPU brains are $0)\n"
                      f"  Claude   ${s.brains.cost_usd:.4f} this session (Fable 5.2: $8 in / $40 out per million tokens, cached input $0.20)\n"
                      f"  session  {s.path()}\n")
            elif cmd == "/skills":
                sk = find_skills(s.root)
                print("\n".join(f"  {n}: {v['description']}" for n, v in sk.items()) or "  (none) put folders with SKILL.md in ~/.ocean/skills")
            elif cmd == "/init":
                try:
                    s.turn("Look around this project (list_dir, read the key files) and write OCEAN.md in the project root: "
                           "what it is, how to run it, how to test it, code style, gotchas. Under 50 lines.")
                except KeyboardInterrupt:
                    print(YEL("\n  interrupted"))
            else:
                print(DIM("  unknown command · /help"))
            continue
        try:
            eyes = ""
            if DECK is not None and DECK.on_screen.get("name"):      # Ocean Blue's eyes: what the TV shows right now
                eyes = f"\n\n(On the TV right now: {DECK.on_screen['name']} — {DECK.on_screen.get('about', '')})"
            (s.super_turn if s.super_on else s.turn)(line + eyes)
        except KeyboardInterrupt:
            print(YEL("\n  ⎿ interrupted · tell Ocean Blue what to do instead"))
            if s.msgs[-1]["role"] == "user":
                s.msgs.append({"role": "assistant", "content": "(interrupted by the user)"})
        s.brains.touch()          # the 5-minute keep-warm window starts after the answer, not when you hit enter


def wizard_init():
    """ocean init -- owner 2026-12-10, "biggest barrier [is] auto detect windows linux termux gpu
    availability": one screen, no questions asked, that detects the platform and GPU, picks a
    sensible default brain for this machine, and saves it. Re-runnable any time; never required."""
    print(BOLD(OCEAN("OCEAN CODE INIT")))
    if sys.platform == "win32":
        osname = "Windows"
    elif sys.platform == "darwin":
        osname = "macOS (Apple Silicon)" if platform.machine() == "arm64" else "macOS (Intel)"
    elif os.path.exists("/data/data/com.termux"):
        osname = "Android (Termux)"
    else:
        osname = "Linux"
    print("  platform  " + FOAM(osname) + DIM(f"  ({platform.machine()})"))

    gpu = None
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                                  capture_output=True, text=True, timeout=5).stdout.strip()
            gpu = out.splitlines()[0] if out else "NVIDIA GPU present (name unknown)"
        except (OSError, subprocess.SubprocessError):
            gpu = "NVIDIA GPU present (nvidia-smi query failed)"
    elif osname.startswith("macOS") and platform.machine() == "arm64":
        gpu = "Apple Silicon (Metal)"
    print("  GPU       " + (FOAM(gpu) if gpu else DIM("none detected -- CPU/cloud brains only")))

    big_gpu = bool(gpu) and any(tag in (gpu or "") for tag in ("A100", "H100", "RTX 40", "RTX 50", "L40"))
    rec = "max" if big_gpu else ("fast" if gpu else "free")
    print("  brain     " + BOLD(rec) + DIM("  (recommended for this machine; change any time with /brain or --brain)"))

    cfg = load_cfg()
    cfg["brain"] = rec
    save_cfg(cfg)
    print(DIM(f"  saved to {CFG_PATH}"))
    print(DIM("\n  run: ") + FOAM("ocean") + DIM(" to start, or ") + FOAM("ocean -p \"your task\"") + DIM(" for one-shot."))


def _run_agent_task(cfg, root, prompt):
    """Shared by every mcp-server tool: real Session, full capability, agent loop, stdout isolated
    from the JSON-RPC stream. Returns (result_text, session) so a caller can record a lesson from it."""
    real_stdout = sys.stdout
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            s = Session(cfg, root, auto_yes=True)
            result = (s.super_turn if s.super_on else s.turn)(prompt)
        return result, s
    finally:
        sys.stdout = real_stdout


def mcp_server_main():
    """ocean mcp-server -- owner 2026-12-10, "launch an ocean code cli mcp server": Ocean Code AS an
    MCP server over stdio (the inverse of /mcp, which makes it a CLIENT of other servers). auto_yes
    is required, not optional -- stdin is occupied by the MCP protocol here, so there's no terminal
    to ask a human at each step; trust is established once, at the point the client configures this
    server, same as any other MCP tool that can write files or run commands.

    Tools:
      ocean_task(prompt, cwd?)                          -- any task, through the normal agent loop
      ocean_translate(text, source_lang, target_lang)    -- owner 2026-12-10: "intelligent language
          to language... keep it on the same path" -- translation runs through the SAME agent loop
          (so it plans, translates, checks and fixes its own output, same as any other task) rather
          than a bespoke one-shot call, and is scoped-recalled/relearned per exact language pair via
          the existing learn_record()/lessons.jsonl system, tagged source="translate:SRC->DST"."""
    cfg = load_cfg()

    def send(msg):
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    TOOLS_SCHEMA = [
        {"name": "ocean_task",
         "description": "Run a coding task through Ocean Code's own agent loop (plan, act, "
                         "verify, self-critique, fix) and return the result. Full file/bash "
                         "access in the given directory, same as `ocean -p PROMPT --yes`.",
         "inputSchema": {"type": "object",
                          "properties": {"prompt": {"type": "string", "description": "the task to do"},
                                          "cwd": {"type": "string", "description": "working directory (default: current)"}},
                          "required": ["prompt"]}},
        {"name": "ocean_translate",
         "description": "Translate text through Ocean Code's own agent loop instead of one raw model "
                         "call: it plans the translation, does it, then checks and fixes its own "
                         "output before returning. Recalls what it learned about this exact language "
                         "pair from past translations, and writes a fresh lesson back after, so the "
                         "next one in the same pair starts smarter.",
         "inputSchema": {"type": "object",
                          "properties": {"text": {"type": "string", "description": "the text to translate"},
                                          "source_lang": {"type": "string", "description": "e.g. English"},
                                          "target_lang": {"type": "string", "description": "e.g. French"},
                                          "cwd": {"type": "string", "description": "working directory (default: current)"}},
                          "required": ["text", "source_lang", "target_lang"]}},
    ]

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        method, mid, params = req.get("method"), req.get("id"), req.get("params") or {}
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": "2025-06-18", "serverInfo": {"name": "ocean-code", "version": VERSION},
                "capabilities": {"tools": {}}}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS_SCHEMA}})
        elif method == "tools/call" and mid is not None:
            try:
                name, args = params.get("name"), params.get("arguments") or {}
                root = os.path.realpath(args.get("cwd") or os.getcwd())
                if name == "ocean_translate":
                    src_l, dst_l, text = args.get("source_lang", ""), args.get("target_lang", ""), args.get("text", "")
                    pair_tag = f"translate:{src_l.strip().lower()}->{dst_l.strip().lower()}"
                    _, kept = learn_rows()
                    notes = [r["messages"][-1]["content"][:300] for r in kept if r["meta"].get("source") == "ocean_code:" + pair_tag][-2:]
                    hint = ("\n\nNotes from past " + src_l + "->" + dst_l + " translations you did:\n"
                            + "\n---\n".join(notes)) if notes else ""
                    prompt = (f"Translate the following {src_l} text into {dst_l}. Prove the translation is "
                              "accurate and natural before giving your final answer (e.g. reason about idiom "
                              "and register, not just word-for-word). Return ONLY the translated text as your "
                              "final answer, nothing else." + hint + f"\n\nText to translate:\n{text}")
                    result, s = _run_agent_task(cfg, root, prompt)
                    try:
                        key, _, _ = s.brains.resolve(s.brain)
                        learn_record(s.msgs[1:], key, s.brains.last.get("label") or s.brain, source=pair_tag)
                    except Exception:  # noqa: BLE001 -- a lesson failing to save must never fail the translation
                        pass
                else:
                    result, _ = _run_agent_task(cfg, root, args.get("prompt", ""))
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": result or ""}], "isError": False}})
            except Exception as e:  # noqa: BLE001
                send({"jsonrpc": "2.0", "id": mid,
                      "result": {"content": [{"type": "text", "text": f"ERROR: {type(e).__name__}: {e}"}], "isError": True}})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"message": f"unknown method {method!r}"}})


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        wizard_init()
        return
    if len(sys.argv) > 1 and sys.argv[1] == "mcp-server":
        mcp_server_main()
        return
    ap = argparse.ArgumentParser(prog="ocean", description="Ocean Code - a coding agent on your own Ocean Blue models")
    ap.add_argument("-p", "--print", dest="prompt", help="run one task and exit")
    ap.add_argument("-c", "--continue", dest="cont", action="store_true", help="continue the last session in this folder")
    ap.add_argument("--yes", action="store_true", help="never ask before edits/commands")
    ap.add_argument("--brain")   # free/fast/max/claude/auto/cloud, or a connected one: router, blue, freegpu
    ap.add_argument("--model")
    ap.add_argument("--cwd", default=os.getcwd())
    ap.add_argument("--learn-push", action="store_true", help="send new lessons to the trainer and exit")
    ap.add_argument("--bench", action="store_true", help="run the built-in fix-the-code benchmark on the chosen brain and exit")
    ap.add_argument("--speed", action="store_true", help="time every brain right now, save it for auto, and exit")
    ap.add_argument("--probe", nargs="?", const="sim", choices=["sim", "live"],
                    help="Ocean Probe diagnostics: sim ($0, scripted drivers) or live (real brain); exit 1 on trouble codes")
    ap.add_argument("--open", action="store_true", help="with --probe: open the HTML gauge panel")
    ap.add_argument("--import-claude", action="store_true", help="copy your open-licensed Claude Code skills into Ocean Code and exit")
    ap.add_argument("--evolve-loop", nargs="?", const=3, type=int, metavar="N", help="run N autonomous self-improvement cycles and exit")
    ap.add_argument("--version", action="store_true")
    a = ap.parse_args()
    if a.evolve_loop:
        try:
            import ocean_evolve
            ocean_evolve.loop(sys.modules[__name__], load_cfg(), a.evolve_loop)
        except Exception as e:  # noqa: BLE001
            print(f"evolve-loop: {e}")
        return
    if a.import_claude:
        try:
            import ocean_tools as _ot
            c, sk = _ot.import_claude_skills()
            print(f"imported {len(c)} open-licensed skill(s) into {os.path.join(HOME, 'skills')}")
        except Exception as e:  # noqa: BLE001
            print(f"import skipped: {e}")
        return
    if a.version:
        print(f"Ocean Code {VERSION}")
        return
    cfg = load_cfg()
    if a.learn_push:
        print(learn_push(cfg))
        return
    if a.brain and cfg.get("brain") != "env":
        cfg["brain"] = a.brain
    if a.model:
        for b in cfg["brains"].values():
            b["model"] = a.model
    if a.speed:
        res = show_speed(Session(cfg, os.path.realpath(a.cwd)))
        sys.exit(0 if any(v.get("ok") for v in res.values()) else 1)
    if a.probe:
        rec = probe_cmd(cfg, a.probe, open_html=a.open)
        sys.exit(0 if rec and not rec["dtc"] else 1)
    if a.bench:
        rec = bench(cfg)
        sys.exit(0 if rec["passed"] == rec["of"] else 1)
    s = Session(cfg, os.path.realpath(a.cwd), auto_yes=a.yes)
    if a.cont:
        prev = list_sessions(s.root)
        if prev:
            s.load(prev[0])
            print(GREEN("  continuing: ") + s.title())
    if a.prompt:
        (s.super_turn if s.super_on else s.turn)(a.prompt)
    else:
        if GATE is not None and s.cfg.get("gate", True) and not GATE.gate():   # v0.8: hooded figure, access code, Shadow
            print("\n  ACCESS DENIED · OCEAN CODE LOCKED")
            sys.exit(1)
        repl(s)


if __name__ == "__main__":
    main()
