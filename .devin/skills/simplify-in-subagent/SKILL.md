---
name: simplify-in-subagent
description: git diff 範囲限定のコード簡素化。変更行だけを対象にネスト解消・命名改善・冗長削減を行い、サブエージェントとして実行する。--staged / --ref=<ref> / ファイル指定を受け付ける。Devin には組み込みの /simplify が無いため、このスキルが simplify 相当の経路になる
argument-hint: "[--staged|--ref=<ref>|<files>]"
subagent: true
allowed-tools:
  - read
  - edit
  - grep
  - glob
  - exec
---

# Simplify in Subagent（Devin 版）

対象指定: $ARGUMENTS

Only changed lines. Never whole-file refactors. Run every `git` command in own cwd, not the parent's.

## Devin 固有の注意

- Devin CLI はスキル呼び出し時、本文中の `＄ARGUMENTS` と `＄1`〜`＄9`（ドル記号+数字1文字）形式のプレースホルダを呼び出し引数で全文置換する（この節では補間されないよう意図的に全角で表記している。半角で書くとこの説明文自体が引数で上書きされる）。埋め込みコードではシェルの位置パラメータ表記を使わず、入力は stdin や名前付き変数で受けること
- 冒頭の `対象指定` 行がこの補間欄である。値が空欄、またはドル記号始まりのプレースホルダ表記のまま残っている場合は未指定（既定の `HEAD` との diff）として扱う
- `subagent: true` により本文はサブエージェントの task として実行される。サブエージェントでは `ask_user_question` が常に使えないため、不明点や異常は質問にせず Recovery に従って報告に回す。`run_subagent` / `read_subagent` もサブエージェント内では無効だが、本手順はネストしたサブエージェントを必要としない
- Devin には `/simplify` 相当の組み込みコマンドが無いため、メインセッションからの直呼び出しでも `subagent: true` によりサブエージェントで実行される

## Inputs

- Required: one of ref (default `HEAD`), `--staged`, or explicit file list, taken from the interpolated 対象指定 line. An empty or placeholder line means `HEAD`.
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

`/simplify-in-subagent --ref=origin/main` touching `src/foo.py` lines 10-18: confirm via `name-status`, derive `10-18` from the per-file diff, rename and flatten nesting inside 10-18 only, run pytest, summarize changes plus any out-of-range idea without editing it.
