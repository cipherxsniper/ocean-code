# Skills authoring

A skill is a markdown file Ocean Code can read on demand with `read_skill`,
instead of it being stuffed into every prompt whether it's relevant or not.

## File layout

```
.ocean/skills/<skill-name>/SKILL.md      # project-local, this repo only
~/.ocean/skills/<skill-name>/SKILL.md    # global, every project
```

Ocean Code checks both locations (project-local first) every time it builds
the list of available skills.

## Format

```markdown
---
name: deploy-checklist
description: Steps to safely deploy this project's backend
---

1. Run the test suite
2. Check the migration diff
3. Deploy to staging first, smoke-test, then prod
```

The YAML-style frontmatter between the `---` markers needs at least `name`
and `description` — the description is what the model sees when deciding
whether a skill is relevant; keep it specific (what it's *for*, not what it
*contains*) since that's the only part shown before the model chooses to
read the rest.

## Using it

```
> /import claude
```

copies any open-licensed skills already sitting in your Claude Code setup
into `~/.ocean/skills/`. Or just write a `SKILL.md` by hand in either
location above — no registration step, no build process. Next session,
`find_skills()` picks it up automatically.
