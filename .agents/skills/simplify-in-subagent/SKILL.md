---
name: simplify-in-subagent
description: "Subagent-portable /simplify: git-diff-scoped code simplification. Use when /simplify slash unavailable, parent requests simplify equivalent, or handling --staged/--ref/file-scoped simplify in subagent/worktree. Not main-session /simplify."
---

# Simplify in Subagent

Only changed lines. Never whole-file refactors. Run every `git` command in own cwd, not the parent's.

## Inputs

- Required: one of ref (default `HEAD`), `--staged`, or explicit file list. Parent SHOULD state which.
- Optional: test command. Default: relevant existing tests.

## Workflow

1. **Derive files.** Run the matching `name-status` command. Map `M→modified`, `A→added`, `R→renamed`, `C→copied`; renamed/copied use the new path. Ignore other statuses.

   | Request | Command in own cwd |
   | --- | --- |
   | default | `git diff --name-status HEAD` |
   | `--staged` | `git diff --name-status --cached` |
   | `--ref=X` | Replace `HEAD` with `X` above |
   | `<files>` | Treat as `modified`, skip `name-status` |
   | empty result | Fall back to `git diff --name-status HEAD~1` once |

2. **Derive lines.** Per file (skip `added`), parse `+start,count` hunks from `git diff --unified=0 --no-ext-diff <ref|--cached> -- <path>` into ranges; merge adjacent. `added` = entire file. Zero ranges = deletions only.
3. **Apply inside ranges only.** Preserve functionality; follow `CLAUDE.md`/`AGENTS.md`; reduce nesting and redundancy, improve names; keep rationale/intent comments, remove only true noise; no nested ternary; no clever code, mega-functions, or removed abstractions. Read surroundings for context. One file at a time. No features, API changes, or unchanged-code edits.
4. **Verify, report.** Run relevant tests. Output per-file changes with reasons plus out-of-scope ideas (mentioned, never edited).

## Validation

- Ranges derived before any edit; `added`/deletions-only handled per step 2.
- Every edit inside a listed range; surrounding code read-only.
- Tests pass before reporting.

## Recovery

- No changed files (including after fallback) → report that and stop.
- Diff failed → inspect `git diff` manually before editing; do not guess ranges.
- File missing or path empty in own cwd → stop, report mismatch; do not edit substitutes.
- Format-only tools (ruff/prettier) never substitute for the clarity pass.

## Examples

`/simplify --ref=origin/main` touching `src/foo.py` lines 10-18: confirm via `name-status`, derive `10-18` from the per-file diff, rename and flatten nesting inside 10-18 only, run pytest, summarize changes plus any out-of-range idea without editing it.
