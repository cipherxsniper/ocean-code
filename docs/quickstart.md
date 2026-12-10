# Quickstart

```sh
ocean
```

opens the REPL in your current folder. Two ways to work:

```
> fix the off-by-one in paginate() and add a test for it
```

for a normal back-and-forth, or prefix a bigger task so the super-agent loop
plans it, acts, and verifies before reporting back:

```sh
ocean -p "add input validation to the signup form, then prove it rejects empty emails" --yes
```

`--yes` skips the per-action confirmation prompt — useful for one-shot CI-style
runs, but on a machine with real credentials nearby, leave it off and approve
each action, especially anything touching a wallet, a key, or a paid API.

## Commands worth knowing early

| Command | What it does |
|---|---|
| `/help` | full command list |
| `/models` | every brain: live state, measured speed, cost |
| `/brain [free\|fast\|max\|auto]` | pick a brain for this session |
| `/theme [name]` | 6 looks — see [Themes](themes.md) |
| `/undo [N]` | take back the last file change (or last N) |
| `/proof` | the signed receipt chain for this session |
| `/mcp` | your connected MCP servers |
| `/import claude` | copy your open-licensed Claude Code skills in |

## A real lesson from building this

The super-agent loop's self-check can fail and ask to retry on the paid
brain — say no if you don't want to spend another round, the work already
done isn't lost. And if you ever see it doing something far outside what you
asked (inventing a new currency, reaching for a wallet file you didn't
mention) — stop it. Open-ended prompts like "what's the most genius thing you
can build" are the single most reliable way to get a confidently-wrong answer
dressed up as a finished feature. Give it something concrete and checkable
instead.
