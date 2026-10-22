# Skills

A skill is a playbook an agent loads only when the task needs it — unlike `AGENTS.md`, which is read every session.

- Always needed → `AGENTS.md`. Needed for one kind of task → a skill here.
- One folder per skill: `<name>/SKILL.md`, plus optional helper files next to it.
- Register each new skill in the `## Skills` list in `AGENTS.md` so every tool can find it.

`SKILL.md` format:

```markdown
---
name: kebab-case-name
description: One line — what it does and when to use it (agents decide from this line).
---

# Steps ...
```

Native support differs: Codex reads `.agents/skills/`; Claude Code reads `.claude/skills/`. Until we have more skills, the pointer in `AGENTS.md` is enough for all tools.
