"""OCEAN CODE PREMIUM: the pinned mission HUD (owner 2026-12-08: "the weakest UI build... make it advanced, military grade").

Two lines are pinned to the top of the terminal (a VT scroll region, supported by Windows Terminal and every Linux
terminal); the conversation scrolls underneath. It is redrawn without moving the cursor (save/restore), on every prompt
and about once a second while Ocean Code is working, so the clock, mission timer, tokens and plan ticks stay live.

  ◆ OCEAN CODE // SUPER AGENT  PREMIUM │ ■ Blue-5 GPU ● warm │ ◎ MISSION 00:37 │ STEP 4 │ PLAN ✓✓▣☐ │ 3,199 tok │ 07:14:02Z │ ⌖ Dallas
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Off: "hud": false in ~/.ocean/config.json, OCEAN_NO_HUD=1, or any non-terminal run."""
import os
import re
import shutil
import sys
import threading
import time

ANSI = re.compile(r"\033\[[0-9;?]*[A-Za-z]")
BAR_BG, BAR_FG, AMBER, GREEN, RED, DIM, BOLD, RESET = ("\033[48;5;235m", "\033[38;5;150m", "\033[38;5;214m", "\033[38;5;112m",
                                                        "\033[38;5;203m", "\033[38;5;242m", "\033[1m", "\033[0m")


PALETTES = {   # bar background, text, accent, ok, rule line, badge
    "military": ("\033[48;5;235m", "\033[38;5;150m", "\033[38;5;214m", "\033[38;5;112m", "\033[38;5;58m", "\033[30;48;5;214m"),
    "ocean": ("\033[48;5;17m", "\033[38;5;123m", "\033[38;5;87m", "\033[38;5;114m", "\033[38;5;25m", "\033[30;48;5;45m")}


def _vis(s):
    return len(ANSI.sub("", s))


class HUD:
    ROWS = 2

    def __init__(self, enabled=True, theme="ocean"):
        global BAR_BG, BAR_FG, AMBER, GREEN
        BAR_BG, BAR_FG, AMBER, GREEN, self.rule_col, self.badge = PALETTES.get(theme, PALETTES["ocean"])
        self.on = bool(enabled) and sys.stdout.isatty() and os.environ.get("OCEAN_NO_HUD") != "1"
        self.lock = threading.Lock()
        self.mission_t0 = None
        self.plan = []            # [state] per plan step: 0 open, 1 active, 2 done
        self.steps = 0
        self.verdict = ""
        self.rows = 0
        if self.on and os.name == "nt":
            os.system("")         # enable VT processing in a Windows console

    # ---------- mission state (set by Session.super_turn)
    def mission_start(self, n_steps):
        self.mission_t0, self.plan, self.steps, self.verdict = time.time(), [0] * n_steps, 0, ""
        if self.plan:
            self.plan[0] = 1

    def step_done(self):
        self.steps += 1
        if self.plan:                                   # tick the plan forward as real tool steps complete
            k = min(len(self.plan) - 1, self.steps * len(self.plan) // max(len(self.plan) + 2, self.steps + 1))
            for i in range(len(self.plan)):
                self.plan[i] = 2 if i < k else (1 if i == k else 0)

    def mission_end(self, verdict):
        self.verdict = verdict
        if verdict == "PASS":
            self.plan = [2] * len(self.plan)
        self.mission_t0 = None

    # ---------- drawing
    def setup(self):
        if not self.on:
            return
        rows = shutil.get_terminal_size((100, 30)).lines
        if rows < 12:
            self.on = False
            return
        self.rows = rows
        with self.lock:
            sys.stdout.write("\n" * self.ROWS + f"\033[{self.ROWS + 1};{rows}r" + f"\033[{rows};1H")
            sys.stdout.flush()

    def teardown(self):
        if not self.on:
            return
        with self.lock:
            sys.stdout.write("\0337\033[r\0338")
            sys.stdout.flush()

    def line(self, s):
        """The HUD's first line (plain text when `s` is None, for tests)."""
        brain = {"auto": "auto", "free": "free CPU", "fast": "Blue-5 GPU", "max": "Blue-20 GPU", "claude": "Claude", "env": "custom"}.get(
            getattr(s, "brain", ""), getattr(s, "brain", "?"))
        warm = getattr(getattr(s, "brains", None), "warm", "") or ""
        dot = {"warm": GREEN + "● warm", "waking": AMBER + "◐ waking", "cold": RED + "○ cold", "jammed": RED + "○ jammed"}.get(warm, GREEN + "●")
        tok = sum((getattr(s, "tokens", {}) or {}).values()) if s is not None else 0
        parts = [BOLD + AMBER + "◆ OCEAN CODE // SUPER AGENT" + RESET + BAR_BG + " " + self.badge + " PREMIUM " + RESET + BAR_BG,
                 BAR_FG + "■ " + brain + " " + dot + BAR_FG]
        if self.mission_t0:
            el = int(time.time() - self.mission_t0)
            parts.append(AMBER + f"◎ MISSION {el // 60:02d}:{el % 60:02d}" + BAR_FG)
            parts.append(f"STEP {self.steps}")
        elif self.verdict:
            parts.append((GREEN if self.verdict == "PASS" else RED) + f"◎ LAST MISSION {self.verdict}" + BAR_FG)
        else:
            parts.append(DIM + "◎ STANDING BY" + BAR_FG)
        if self.plan:
            parts.append("PLAN " + "".join(GREEN + "✓" if x == 2 else AMBER + "▣" if x == 1 else DIM + "☐" for x in self.plan) + BAR_FG)
        parts.append(f"{tok:,} tok")
        parts.append(time.strftime("%H:%M:%SZ", time.gmtime()))
        try:
            import ocean_tools
            loc = ocean_tools.location_get().get("where")
            if loc:
                parts.append("⌖ " + loc[:18])
        except Exception:  # noqa: BLE001
            pass
        if getattr(s, "super_on", False):
            parts.append(GREEN + "SUPER ARMED" + BAR_FG)
        return (BAR_FG + " │ ").join(parts)

    def draw(self, s):
        if not self.on:
            return
        cols = shutil.get_terminal_size((100, 30)).columns
        rows = shutil.get_terminal_size((100, 30)).lines
        txt = self.line(s)
        while _vis(txt) > cols - 2 and " │ " in ANSI.sub("", txt):     # drop the least important parts until it fits
            txt = txt.rsplit(" │ ", 1)[0]
        pad = " " * max(0, cols - 1 - _vis(txt))
        with self.lock:
            out = "\0337"
            if rows != self.rows:                                   # the window was resized: re-pin the region
                out += f"\033[{self.ROWS + 1};{rows}r"
                self.rows = rows
            out += "\033[1;1H" + BAR_BG + " " + txt + pad + RESET + "\033[K"
            out += "\033[2;1H" + self.rule_col + "━" * (cols - 1) + RESET + "\033[K" + "\0338"
            sys.stdout.write(out)
            sys.stdout.flush()


HUD_ = None


def get(enabled=True, theme="ocean"):
    global HUD_
    if HUD_ is None:
        HUD_ = HUD(enabled, theme)
    return HUD_
