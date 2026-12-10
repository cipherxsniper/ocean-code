# Themes

```sh
/theme [military|ocean|code|reef|midnight|sunrise]
```

6 looks, saved to `~/.ocean/config.json` and applied next launch:

| Theme | Feel |
|---|---|
| `code` | default — clean, minimal, Claude-Code-like |
| `military` | tactical olive/phosphor green, boxy borders |
| `ocean` | the original v0.x blue/cyan look |
| `reef` | warm coral + teal |
| `midnight` | deep indigo/violet, night-sea |
| `sunrise` | dawn orange/gold over water |

You can also set it with an environment variable before launch, which
overrides the saved config for that run only:

```sh
OCEAN_THEME=midnight ocean
```

## The thinking-line animation

While a brain is working, a small star field animates next to the status
line. As of v4.7.0, a fraction of those pops are a tiny pixel-doodle critter
instead of a plain star — a fish, a crab, or a brighter star-twinkle — cycling
through the same 8-frame timing so nothing about the line's width or layout
changes. It's cosmetic, not configurable per-critter today, but harmless to
turn off entirely if you'd rather have a plain spinner: pass `critter_chance=0`
if you're calling `StarField` directly in your own tooling.
