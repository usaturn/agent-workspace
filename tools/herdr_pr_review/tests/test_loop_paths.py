"""変更パスの規則（loop_models.check_repository_path）が、それを使うすべての経路で同じ判定になることを確かめる。"""

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review.loop_git import GitAdapterError, GitPrAdapter
from tools.herdr_pr_review.loop_models import (
    Disposition,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopPhase,
    PlanFinding,
    check_repository_path,
)
from tools.herdr_pr_review.models import Repository

# (入力, 計画の変更対象として受理するか, 実装結果の変更ファイル・実差分として受理するか)
# 期待値はここに直接書き、テスト対象の関数から計算しない。
PATH_CASES = [
    # Issue #487 の表の入力（63c4d79 では a/ と src/a.py 以外で経路ごとに判定が食い違った）
    pytest.param("a\\b", False, False, id="issue-backslash"),
    pytest.param(".git/config", False, False, id="issue-git-metadata"),
    pytest.param("./a", False, False, id="issue-leading-dot-element"),
    pytest.param("a//b", False, False, id="issue-empty-element"),
    pytest.param("a\x01b", False, False, id="issue-c0-control"),
    pytest.param(".", False, False, id="issue-dot"),
    pytest.param("../x", False, False, id="issue-parent-traversal"),
    pytest.param("-x", False, False, id="issue-leading-dash"),
    pytest.param("a/", True, False, id="issue-directory-target"),
    pytest.param("src/a.py", True, True, id="issue-file"),
    # Spec 2.2 節と 8.1 節で足した入力
    pytest.param("sub/", True, False, id="nested-repository-listing"),
    pytest.param("a/b/", True, False, id="nested-directory-target"),
    pytest.param("a/./b", False, False, id="inner-dot-element"),
    pytest.param("a//", False, False, id="double-trailing-slash"),
    pytest.param("..", False, False, id="dot-dot"),
    pytest.param("a/..", False, False, id="trailing-traversal"),
    pytest.param("/abs", False, False, id="absolute"),
    pytest.param("/", False, False, id="root"),
    pytest.param("-", False, False, id="dash-only"),
    pytest.param("", False, False, id="empty"),
    pytest.param(" ", False, False, id="blank"),
    pytest.param(".git", False, False, id="git-directory"),
    pytest.param(".GIT/config", False, False, id="git-metadata-uppercase"),
    pytest.param("a/.git/config", False, False, id="nested-git-metadata"),
    pytest.param("a\x00b", False, False, id="nul"),
    pytest.param("a\tb", False, False, id="tab"),
    pytest.param("a\nb", False, False, id="line-break"),
    pytest.param("a\x7fb", False, False, id="delete"),
    pytest.param("a\x85b", False, False, id="c1-control"),
    # a78ab78 が test_loop_models.py に置いた 2 テストから移した入力
    # （".git/config" は Issue の表と同じなので 1 件にした）
    pytest.param("src/module.py", True, True, id="a78ab78-file"),
    pytest.param("tools/herdr_pr_review/", True, False, id="a78ab78-directory-target"),
    pytest.param("../outside.txt", False, False, id="a78ab78-parent-traversal"),
    pytest.param("tools/../outside.txt", False, False, id="a78ab78-inner-traversal"),
    pytest.param("/etc/passwd", False, False, id="a78ab78-absolute"),
    pytest.param("./tools/a.py", False, False, id="a78ab78-leading-dot-element"),
    pytest.param("tools/./a.py", False, False, id="a78ab78-inner-dot-element"),
    pytest.param("tools//a.py", False, False, id="a78ab78-empty-element"),
    pytest.param("tools/herdr_pr_review//", False, False, id="a78ab78-double-trailing-slash"),
    pytest.param("-rf", False, False, id="a78ab78-leading-dash"),
    pytest.param("tools\\a.py", False, False, id="a78ab78-backslash"),
    # 正当な名前（拒否を広げても受理し続けるもの）
    pytest.param(".gitignore", True, True, id="gitignore"),
    pytest.param(".github/workflows/ci.yml", True, True, id="github-directory"),
    pytest.param(".claude/skills/a/SKILL.md", True, True, id="hidden-directory"),
    pytest.param("a/.gitmodules", True, True, id="nested-gitmodules"),
    pytest.param("a.git/x", True, True, id="element-ending-in-git"),
    pytest.param("...", True, True, id="three-dots"),
    pytest.param("a/-b", True, True, id="dash-after-first-element"),
    pytest.param("a b.py", True, True, id="space-in-name"),
    pytest.param("日本語/ファイル.rst", True, True, id="non-ascii"),
]

_CONTEXT = LoopContext(
    run_id="run-paths",
    round_number=0,
    phase=LoopPhase.IMPLEMENT,
    repository=Repository.PARENT,
    pr_number=482,
    head_sha="a" * 40,
)
# 不正な値が 1 件だけ混ざった場合も全体を拒否することを確かめるため、型には受理される値と並べて渡す。
_COMPANION = "tests/test_companion.py"


def _plan_finding(target: str) -> PlanFinding:
    return PlanFinding(
        id="R-1",
        content="Finding R-1",
        source="review-1",
        original_disposition=Disposition.FIX,
        reason="Triage rationale",
        final_disposition=Disposition.FIX,
        decision_reason="Implement the fix",
        fix_approach="Correct the behavior",
        change_targets=(_COMPANION, target),
        verification="Run verification",
        verification_argv=(("uv", "run", "pytest"),),
    )


def _implementation_result(*changed_files: str) -> ImplementationResult:
    return ImplementationResult(
        context=_CONTEXT,
        start_context=_CONTEXT,
        status=ExecutionStatus.COMPLETED,
        worktree=Path("/owned/worktree"),
        adopted_finding_ids=("R-1",),
        changed_files=changed_files,
    )


def _accepted(check: Callable[[], object], rejection: type[Exception]) -> bool:
    """経路の拒否の型だけを拒否として数える。ほかの例外（IndexError など）はテストを失敗させる。"""
    try:
        check()
    except rejection:
        return False
    return True


@pytest.mark.parametrize(("path", "as_target", "as_changed"), PATH_CASES)
def test_every_route_applies_the_same_path_rule(path: str, as_target: bool, as_changed: bool) -> None:
    target_routes = {
        "check_repository_path(allow_directory=True)": _accepted(
            lambda: check_repository_path(path, allow_directory=True), ValueError
        ),
        "PlanFinding.change_targets": _accepted(lambda: _plan_finding(path), ValidationError),
    }
    changed_routes = {
        "check_repository_path": _accepted(lambda: check_repository_path(path), ValueError),
        "ImplementationResult.changed_files": _accepted(
            lambda: _implementation_result(_COMPANION, path), ValidationError
        ),
        "GitPrAdapter._validate_changed_path": _accepted(
            lambda: GitPrAdapter._validate_changed_path(path),  # pyright: ignore[reportPrivateUsage]
            GitAdapterError,
        ),
    }

    assert target_routes == dict.fromkeys(target_routes, as_target)
    assert changed_routes == dict.fromkeys(changed_routes, as_changed)


def test_implementation_result_rejects_duplicate_changed_files() -> None:
    with pytest.raises(ValidationError, match="duplicate changed files"):
        _implementation_result("src/module.py", "src/module.py")


def test_adapter_reports_dot_as_an_unsafe_changed_path() -> None:
    with pytest.raises(GitAdapterError, match=r"changed path is unsafe: '\.'"):
        GitPrAdapter._validate_changed_path(".")  # pyright: ignore[reportPrivateUsage]
