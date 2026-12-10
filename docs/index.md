# Ocean Code

Ocean Code is an AI coding agent CLI. It plans a task, edits your files, runs the
code to prove the change actually works, checks its own work, fixes what failed,
and signs every step with [AgentProof](https://github.com/cipherxsniper/ocean-code/blob/master/agentproof_local.py)
(a local Ed25519 signer, hash-chained — nothing leaves your machine to be signed).

## Why it's different from "just another AI CLI"

- **It proves its own work.** Every tool call — every file write, every shell
  command — gets a signed, hash-chained receipt. `/proof` shows the chain;
  anyone can re-verify it offline.
- **Self-check before it tells you it's done.** The super-agent loop
  (plan → act → verify → self-critique → fix) runs a reviewer pass before
  reporting success, and — as of v4.6.1 — asks before spending another paid
  round on a self-check failure instead of silently retrying.
- **Runs on your own models.** Free CPU brains, a fast router brain, or your
  own GPU — pick with `/brain` or let `ocean init` recommend one for your
  machine.

## Where to go next

- [Install](install.md) — one line, any shell
- [Quickstart](quickstart.md) — your first session
- [Themes](themes.md) — 6 looks, and the pixel-doodle loading animation
- [Skills authoring](skills.md) — write your own reusable `SKILL.md` files
- [Config reference](config.md) — every setting in `~/.ocean/config.json`
