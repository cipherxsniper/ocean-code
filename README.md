---
license: other
license_name: ocean-code-eula
license_link: https://huggingface.co/cipherxsnier/ocean-code/blob/main/LICENSE.txt
tags:
- coding-agent
- cli
- super-agent
- ocean-blue
- terminal
- agents
pipeline_tag: text-generation
---

# ≋ Ocean Code — the super-agent coding CLI

**Ocean Code plans, edits your code, runs it to prove it works, checks its own work, fixes what failed, and signs every
step.** It runs in your terminal and is powered by **Ocean Blue**, the model family trained by Thomas Lee Harvey.

```
╭──────────────────────────────────────────────────────────────────────╮
│ ≋ Welcome to Ocean Code  v1.8.0                                      │
│   /help for help, /models for models, /status for your setup         │
╰──────────────────────────────────────────────────────────────────────╯
> fix the bug in mean() in stats.py and run it to prove it prints 4.0
⏺ Plan
  ⎿  ☐ Read stats.py   ☐ Fix the divisor   ☐ Run it and check it prints 4.0
⏺ Read(stats.py)
⏺ Update(stats.py)
     -    return sum(xs) / (len(xs) - 1)
     +    return sum(xs) / len(xs)
⏺ Run(python stats.py)
  ⎿ exit 0
     4.0
⏺ Self-check PASS
⏺ Done · verified · 0 fixes · 13.3s · signed
```

**Powered by: Blue-5** today; the new champion **Blue-20** is rolling out to Ocean Code Cloud (release `20261208-blue20`). This page updates by itself when it is live.

## What makes it a super agent
- **Self-critique that learns.** Every answer is checked by a strict reviewer; what it catches and self-corrects becomes a signed receipt and a lesson it recalls next time (`/review`).
- **Plan → act → prove → self-check → fix.** Every task gets a plan, real tool steps, a run that proves the result, and an
  independent self-check that fails anything not backed by evidence. Failed checks trigger an automatic fix round.
- **Never loops.** Repeated steps are caught and the agent is steered to a different move.
- **Valid tool calls, always.** Tool steps are constrained server-side, so the agent cannot send a broken call.
- **Signed record.** Every step is signed with AgentProof (`/proof`).
- **Live deck.** A side window shows what it is doing right now, the code as it is written, music, and live Earth TV.
- **Your tools.** Connects to your MCP servers, searches the web, edits many places at once, knows where you are (`/location`).

- **Ocean Probe diagnostics.** A built-in test device: `python ocean_code.py --probe --open` drives Ocean Code through 7
  spec missions (agent loop, never-repeat guard, proof gate, call parser, danger gate, time travel, context fit) and shows
  gauges + trouble codes. No model needed, $0. `--probe live` road-tests the real brain: latency, tokens/s, pass rate.
- **Time travel.** Every file change is a checkpoint: `/undo`, `/undo N`, `/undo list`, `/rewind N` restore files byte-exact.

## Free & fast (no GPU to run)
Run Ocean Code on a free, fast router — Groq, Cerebras, Gemini or OpenRouter. Get one free key (no card), then in Ocean Code:
`/router groq <key>` (list them with `/router`). Answers in well under a second. These run a strong open model.

## Free GPU (your own Blue model)
Start Blue-5 on a free Colab/Kaggle **Tesla T4**: open `ocean_blue_free_gpu.py` in a Colab/Kaggle GPU notebook, run it, and it prints a line like `/gpu https://xxxx.trycloudflare.com`. Paste that into Ocean Code and it runs on the free GPU. (Free tiers are not 24/7 — start it when you work. Blue-20 needs a paid GPU.)

## Install in one command
**Windows (PowerShell):**
```
irm https://huggingface.co/cipherxsnier/ocean-code/resolve/main/install.ps1 | iex
```
**macOS / Linux / WSL:**
```
curl -fsSL https://huggingface.co/cipherxsnier/ocean-code/resolve/main/install.sh | sh
```
Then open a new terminal and run `ocean`. Pure Python (3.9+), no extra packages.

## Install (manual)
Needs Python 3.9 or newer, nothing else.
```
git clone https://huggingface.co/cipherxsnier/ocean-code
cd ocean-code
python ocean_code.py          # Windows: ocean.cmd    macOS/Linux: ./ocean
```

## Ocean Code Premium — $5/month
1. Subscribe: **https://buy.stripe.com/7sY8wOdf14t7bVx2JOa7E3p**
2. Copy the license key shown right after checkout (`ocx_...`)
3. In Ocean Code: `/key ocx_...`

Premium runs the champion Ocean Blue model and the full super-agent loop, up to 100 agent steps a day. When a new Ocean
Blue champion wins, Premium users get it automatically.

## Commands
`/review` self-scorecard · `/where` your map · `/probe` diagnostics · `/rain` `/coffee` (hidden ones too) · `/undo` `/rewind` · `/models` brains · `/key` license · `/super on|off` the super-agent loop · `/theme code|ocean|military` the look ·
`/music` · `/tv` · `/mcp` your MCP servers · `/location` · `/proof` signed record · `/help` everything

---
© 2026 Thomas Lee Harvey / Omega Software. See LICENSE.txt.
