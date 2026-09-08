---
name: monitoring-long-tasks
description: Use when waiting for or supervising a long-running command, verification job, background process, or sub-agent where completion, liveness, progress, or stall detection matters.
---
# Monitoring Long Tasks

Completion (artifact or notification arrived), liveness (target process still exists), and progress (log output advancing) are separate signals; never infer one from another.

## Workflow

1. Wait for `report exists OR worker is not alive`; never wait on the report alone. Use runtime completion or notification facilities, never a foreground sleep loop, and never end a turn while work is merely running.
2. Treat exit without the expected report as abnormal: recheck the report once after observed death, then handle as failure and confirm the terminal `EXIT=<code>` in the log.
3. Prefer a known PID with `kill -0` for liveness. For `verify.sh`, take the numeric suffix from the printed log basename (`verify-<profile>-<timestamp>-<pid>.log`), validate it against `^[0-9]+$` and the live command line, then use `kill -0`. After either wait condition ends for `verify.sh`, confirm the terminal `EXIT=<code>` in its log.
4. Use `pgrep -f` only when no PID is available. Match the target command line, keep the pattern in a script file or bracket form such as `[v]erify\.sh` so the monitor cannot match itself, and never use the log path as the process marker. Do not match a profile such as `full` alone; include a path such as `scripts/ci/verify.sh` to make the target specific.
5. Monitor the log path printed by `verify.sh`; do not require a fixed manual redirect.
6. Check log mtime, size, or last line about every ten minutes. Two consecutive unchanged checks mean report a stall; a live stalled task is never permission to kill it.
7. Report before dispatching dependent work. Every status report carries task identity, actual log path, known or unknown exit status, and last progress.

## Quick reference

| State | Action |
| --- | --- |
| `completed` | Report arrived; consume it and continue. |
| `exited without report` | Abnormal; recheck report, report failure, confirm `EXIT=<code>`. |
| `alive and progressing` | Keep waiting; record latest log position. |
| `alive but stalled` | Report stall with all four fields; keep the task alive and hold dependents. |

## Common mistakes

| Mistake | Fix |
| --- | --- |
| Wait on report existence only | Wait for `report exists OR worker is not alive`. |
| Inline `pgrep -f` that matches the monitor | Use a script file or bracket pattern; inspect matches. |
| Use the log path as the `pgrep` marker | Match the command line; keep log path for progress only. |
| Require a fixed manual log redirect | Use the printed log path for each run. |
| Kill a live stalled task to meet a deadline | Report the stall and request a decision. |
| Start dependent work before reporting | Report first, including all four status fields. |

Do not use this skill for short synchronous commands that already return their result.
