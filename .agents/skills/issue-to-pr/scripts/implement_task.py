"""issue-to-pr の Plan の Task を、agent-runner の workflow issue の implement に割り当てた担当に依頼する。

check は設定（雛形 < 個人設定 < --implement）だけを検査し、worktree・runner・GitHub に触れない。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner import (  # noqa: E402
    Config,
    ConfigError,
    RunnerError,
    Workflow,
    load_config,
    resolve_config_path,
)
from tools.agent_runner.config import validate_config  # noqa: E402

DEFAULT_TEMPLATE = ROOT / ".devcontainer/agent-runner.toml"
WORKFLOW = "issue"
ROLE = "implement"


class TaskInputError(ValueError):
    """implement_task 自身の入力の誤り。文は値・パスを含まない固定の文で、そのまま出す。"""


def project(config: Config) -> Config:
    """workflow issue の implement だけを残す。投影の外への依存（同モデルの除外）を黙って捨てない。"""
    config = validate_config(config, WORKFLOW)
    workflow = config.workflows[WORKFLOW]
    role = config.roles.get(ROLE)
    assignment = workflow.assignments.get(ROLE)
    if role is None or assignment is None:
        raise ConfigError("invalid_reference")
    if role.writes is not True or role.result_shape != "json" or len(assignment.agents) != 1:
        raise ConfigError("invalid_config")
    constraints = {name: other for name, other in workflow.exclude_same_model_as.items() if name == ROLE}
    if any(other != ROLE for other in constraints.values()):
        raise ConfigError("invalid_reference")
    selected = config.model_copy(deep=True)
    selected.workflows = {WORKFLOW: Workflow(assignments={ROLE: assignment}, exclude_same_model_as=constraints)}
    return validate_config(selected, WORKFLOW)


def personal_config(config: Path | None) -> Path | None:
    if config is not None:
        return config
    candidate = resolve_config_path()
    return candidate if candidate.exists() else None


def load(template: Path, config: Path | None, implement: str | None) -> Config:
    """雛形 < 個人設定 < --implement で読み込み、投影する。--implement は agents を置き換え、fallback を保つ。"""
    assignments = {ROLE: [implement]} if implement is not None else None
    return project(load_config(template, personal_config(config), assignments=assignments, workflow=WORKFLOW))


def failure_reason(error: Exception) -> str:
    if isinstance(error, TaskInputError):
        return str(error)
    if isinstance(error, ConfigError):
        return f"config: {error.category}"
    if isinstance(error, RunnerError):
        return f"runner: {error.category}"
    return type(error).__name__


def check(template: Path, config: Path | None, implement: str | None) -> dict[str, Any]:
    selected = load(template, config, implement)
    assignment = selected.workflows[WORKFLOW].assignments[ROLE]
    return {
        "status": "ok",
        "assignment": assignment.model_dump(mode="json"),
        "self": assignment.agents == ["self"],
        "template": str(template),
        "config": str(personal_config(config)) if personal_config(config) is not None else None,
    }


def _add_config_arguments(parser: argparse.ArgumentParser) -> None:
    """check と run が同じ定義で受け付ける設定の引数。"""
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument(
        "--config", type=Path, help="個人設定（既定は AGENT_RUNNER_CONFIG・XDG_CONFIG_HOME・~/.config）"
    )
    parser.add_argument("--implement", metavar="AGENT", help="その回だけ issue.implement の一次担当を置き換える")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="implement_task.py", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    _add_config_arguments(commands.add_parser("check", help="設定だけを検査する（worktree・runner に触れない）"))
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        payload = check(args.template.resolve(), args.config.resolve() if args.config else None, args.implement)
    except (ConfigError, TaskInputError) as error:
        print(json.dumps({"status": "error", "reason": failure_reason(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
