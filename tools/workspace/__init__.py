"""ワークスペースが扱うリポジトリの一覧（projects.toml）を読み、作業場所の登録先を判定する。"""

from tools.workspace.checks import (
    FAILED_CONCLUSIONS,
    GREEN_CONCLUSIONS,
    PENDING_CHECK_STATUSES,
    PENDING_STATUSES,
    CheckClass,
    RequiredCheck,
    RequiredChecks,
    check_name,
    classify_check,
    evaluate_required_checks,
    local_verify_argv,
)
from tools.workspace.errors import WorkspaceError
from tools.workspace.git import repo_from_url
from tools.workspace.locate import Located, which
from tools.workspace.prepare import Outcome, prepare_projects
from tools.workspace.registry import DEFAULT_REGISTRY, Entry, Registry, load_registry, parse_registry

__all__ = [
    "DEFAULT_REGISTRY",
    "FAILED_CONCLUSIONS",
    "GREEN_CONCLUSIONS",
    "PENDING_CHECK_STATUSES",
    "PENDING_STATUSES",
    "CheckClass",
    "Entry",
    "Located",
    "Outcome",
    "Registry",
    "RequiredCheck",
    "RequiredChecks",
    "WorkspaceError",
    "check_name",
    "classify_check",
    "evaluate_required_checks",
    "load_registry",
    "local_verify_argv",
    "parse_registry",
    "prepare_projects",
    "repo_from_url",
    "which",
]
