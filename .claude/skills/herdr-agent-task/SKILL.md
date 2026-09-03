---
name: herdr-agent-task
description: >
  Use when running inside Herdr (HERDR_ENV=1) and starting, switching, or finishing
  a coding task so the left Agents sidebar shows the current task title and state.
  Do not use outside Herdr or for unrelated shell work.
---

# Herdr Agent Task

Update the Herdr Agents sidebar from this pane. Herdr already detects the agent kind
and lifecycle status (`idle` / `working` / `blocked` / …). This skill only publishes
the human-readable task title and optional state label text.

## When

- Starting a new unit of work
- Switching focus (investigate → implement → review)
- Finishing or abandoning the current task

Do not spam updates on every tool call. Prefer one update at phase boundaries.

## Commands

Require `HERDR_ENV=1`. Pane id defaults to `$HERDR_PANE_ID`.

```bash
herdr-agent-task set "<short title>" --state working
herdr-agent-task set "<short title>" --state waiting
herdr-agent-task set "<short title>" --state reviewing
herdr-agent-task set "<short title>" --state completed
herdr-agent-task set "<short title>" --state idle
herdr-agent-task clear
```

- Title: one line, aim for ≤36 characters. The CLI truncates longer titles.
- `--state attention` is rejected on purpose. User-input waits are detected by Herdr as `blocked`.
- If `herdr-agent-task` is missing from `PATH`, copy from `.devcontainer/herdr-agent-task.bash` or rebuild the Dev Container.

## Examples

```bash
herdr-agent-task set "Implement page transition" --state working
herdr-agent-task set "Review Issue #67" --state reviewing
herdr-agent-task set "Issue #67 done" --state completed
herdr-agent-task clear
```
