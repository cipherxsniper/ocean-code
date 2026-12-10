# Config reference

Config lives at `~/.ocean/config.json` (override the whole directory with
`OCEAN_HOME`), written with `0600` permissions since it can hold API keys.

## Top-level keys

| Key | Meaning |
|---|---|
| `theme` | one of the 6 — see [Themes](themes.md) |
| `brain` | default brain tier (`free`/`fast`/`max`/`auto`/...), set by `ocean init` or `/brain` |
| `temperature` | sampling temperature, default `0.2` |
| `auto_approve` | `true` once you've typed `!` at a permission prompt ("approve everything from now on"). Dangerous commands and deny rules still ask regardless. Turn it back off with `/permissions ask` |
| `proof` | `false` disables local AgentProof signing for the session (on by default) |
| `repo_map` | whether a project map gets included in the system prompt |

## `brains`

Each tier is its own dict:

```json
"brains": {
  "fast":  {"api_key": "...", "base_url": "...", "model": "...", "ctx": 8192, "max_tokens": 1024, "paid": true},
  "max":   {"api_key": "...", "base_url": "...", "model": "...", "ctx": 64000, "max_tokens": 32000, "paid": true},
  "free":  {"ctx": 4096, "max_tokens": 900, "paid": false}
}
```

`max`'s `api_key` falls back to `fast`'s if not set separately.

## Environment variable overrides

These win over whatever's in `config.json` for that run only:

| Variable | Effect |
|---|---|
| `OCEAN_THEME` | one of the 6 theme names |
| `OCEAN_HOME` | redirect the whole `~/.ocean` directory elsewhere |
| `OCEAN_BASE_URL` / `OCEAN_MODEL` / `OCEAN_API_KEY` / `OCEAN_CTX` | point at one custom endpoint directly, registered as the `env` brain and selected automatically |

!!! note
    `OCEAN_HOME` exists specifically so automated tests never touch your
    real config — if you're scripting around Ocean Code, set it to a
    throwaway directory rather than risk writing to your real `~/.ocean`.
