from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/pr-review/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/pr-review/SKILL.md"
DEVIN_SKILL = REPO_ROOT / ".devin/skills/pr-review/SKILL.md"
AGENTS_HELPER = REPO_ROOT / ".agents/skills/pr-review/scripts/pr_review_workspace.py"
CLAUDE_HELPER = REPO_ROOT / ".claude/skills/pr-review/scripts/pr_review_workspace.py"
DEVIN_HELPER = REPO_ROOT / ".devin/skills/pr-review/scripts/pr_review_workspace.py"
BUDGET_REFERENCE = REPO_ROOT / ".agents/skills/pr-review/references/time-budget.md"


class ResolverStopped(Exception):
    """Raised when the skill resolver exits non-zero (fail-closed)."""

    def __init__(self, returncode: int, stderr: str) -> None:
        super().__init__(returncode, stderr)
        self.returncode = returncode
        self.stderr = stderr


class _RootPath:
    """Path-like root updated by the fixture; supports / and equality at runtime."""

    __slots__ = ("_parts",)

    def __init__(self, *parts: str) -> None:
        self._parts = parts

    def __truediv__(self, other: str | Path) -> _RootPath:
        return _RootPath(*self._parts, str(other))

    def _absolute(self) -> Path:
        base = _FixtureState.toplevel
        assert base is not None, "resolver_fixture must bind TOPLEVEL before resolve"
        return base.joinpath(*self._parts)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, (Path, _RootPath)):
            return NotImplemented
        left = self._absolute()
        right = other._absolute() if isinstance(other, _RootPath) else other
        return left == right

    def __hash__(self) -> int:
        return hash(self._parts)

    def __repr__(self) -> str:
        return f"TOPLEVEL.joinpath{self._parts!r}"


class _FixtureState:
    toplevel: Path | None = None


TOPLEVEL = _RootPath()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def extract_resolver_script(skill_text: str) -> str:
    """Extract the MAIN_ROOT resolver bash block from a skill document."""
    pattern = re.compile(
        r"```bash\n("
        r"[ \t]*PR_URL=\$\(printf '%s' \"\$PR_JSON\" \| jq -r \.url\)\n"
        r"[ \t]*TOPLEVEL=\$\(git rev-parse --show-toplevel\)\n"
        r"[ \t]*github_repository\(\) \{.*?"
        r"[ \t]*fi\n"
        r")[ \t]*```",
        re.DOTALL,
    )
    match = pattern.search(skill_text)
    assert match is not None, "resolver bash block not found in skill"
    block = match.group(1)
    # Nested list markdown indents the fence body; strip a common indent.
    lines = block.splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    common = min(indents) if indents else 0
    return "\n".join(line[common:] if len(line) >= common else line for line in lines) + "\n"


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=cwd,
        check=check,
        text=True,
        capture_output=True,
    )


def build_parent_with_public(tmp_path: Path) -> Path:
    """Create an isolated parent repo with a registered public submodule."""
    parent = tmp_path / "parent"
    parent.mkdir()
    _git(parent, "init")
    _git(parent, "commit", "--allow-empty", "-m", "init parent")
    _git(parent, "remote", "add", "origin", "https://github.com/owner/repository.git")

    public_src = tmp_path / "public_src"
    public_src.mkdir()
    _git(public_src, "init")
    (public_src / "README.md").write_text("public\n", encoding="utf-8")
    _git(public_src, "add", "README.md")
    _git(public_src, "commit", "-m", "init public")
    _git(public_src, "remote", "add", "origin", "https://github.com/usaturn/maatlog.git")

    # Local path submodule clones require protocol.file.allow on modern Git.
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=test",
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            str(public_src.resolve()),
            "public",
        ],
        cwd=parent,
        check=True,
        text=True,
        capture_output=True,
    )
    _git(
        parent,
        "config",
        "-f",
        ".gitmodules",
        "submodule.public.url",
        "https://github.com/usaturn/maatlog.git",
    )
    _git(
        parent / "public",
        "remote",
        "set-url",
        "origin",
        "https://github.com/usaturn/maatlog.git",
    )
    _git(parent, "add", ".gitmodules", "public")
    _git(parent, "commit", "-m", "register public submodule")
    return parent.resolve()


@dataclass
class ResolverFixture:
    toplevel: Path

    def resolve(self, pr_url: str, *, skill_path: Path) -> Path:
        script = extract_resolver_script(read(skill_path))
        pr_json = json.dumps({"url": pr_url})
        # Emit MAIN_ROOT after the skill block for the test harness.
        harness = f"""set -euo pipefail
PR_JSON={json.dumps(pr_json)}
{script}
printf '%s\\n' "$MAIN_ROOT"
"""
        completed = subprocess.run(
            ["bash", "-c", harness],
            cwd=self.toplevel,
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            raise ResolverStopped(completed.returncode, completed.stderr)
        main_root = completed.stdout.strip().splitlines()[-1]
        return Path(main_root).resolve()


@pytest.fixture
def resolver_fixture(tmp_path: Path) -> ResolverFixture:
    toplevel = build_parent_with_public(tmp_path)
    _FixtureState.toplevel = toplevel
    return ResolverFixture(toplevel=toplevel)


def assert_review_contract(content: str) -> None:
    # The user-supplied value is kept raw ($PR_ARG) so gh resolves a URL's
    # owner/repo itself; every later gh call is pinned to the canonical
    # $PR_URL so a foreign-repository URL cannot silently review the
    # same-numbered PR of the checkout's repository.
    assert 'gh pr view "$PR_ARG"' in content
    assert 'gh pr view "$PR_URL" --comments' in content
    assert 'gh pr diff "$PR_URL"' in content
    assert 'gh pr view "$PR_NUMBER"' not in content
    assert 'gh pr diff "$PR_NUMBER"' not in content
    # The helper lives in the parent repository's skill tree, so it must
    # resolve from $TOPLEVEL even when MAIN_ROOT points at public/.
    assert 'HELPER="$TOPLEVEL/' in content
    assert 'HELPER="$MAIN_ROOT/' not in content
    assert 'git rev-parse --short=12 "$PR_HEAD"' in content
    assert 'date -u +"%Y-%m-%dT%H:%M:%SZ"' in content
    assert "previous_review" in content
    assert "Review history" in content
    assert "Reviewed at (UTC)" in content
    assert "Initial" in content
    assert "Update" in content
    assert "検出時 HEAD" in content
    assert "Resolved findings" in content
    assert "解消確認時 HEAD" in content
    assert "不明（旧形式）" in content
    assert content.count("headRefOid") >= 3
    assert "他モデルのレビュー本文" in content
    assert "PR_URL=$(printf '%s' \"$PR_JSON\" | jq -r .url)" in content
    assert "github_repository()" in content
    assert 'MAIN_ROOT="$TOPLEVEL"' in content
    assert 'MAIN_ROOT="$TOPLEVEL/public"' in content
    assert "usaturn/maatlog" in content
    assert "submodule.public.url" in content
    assert "submodule status -- public" in content
    assert 'git -C "$TOPLEVEL" remote get-url origin' in content
    assert 'git -C "$TOPLEVEL/public" remote get-url origin' in content
    assert "unsupported PR repository" in content
    assert "#160-feature-issue-148-fail-fast" in content
    assert "reviews/#" in content
    assert "追跡パス" not in content
    assert "if printf '%s' \"$PR_URL\" | grep -q devenv; then" not in content
    assert 'MAIN_ROOT="$TOPLEVEL/devenv"' not in content
    assert 'MAIN_ROOT="$(pwd)"' not in content


def assert_skip_verify_sh_allows_other_verification_contract(content: str) -> None:
    # Review skips ./scripts/ci/verify.sh because implementation already
    # ran it and repeating it is too slow. Related pytest, REPL, and
    # minimal repro scripts remain allowed. helper verify is destination
    # fingerprinting, not the CI runner.
    assert "レビュー中に `./scripts/ci/verify.sh` を実行しない" in content
    assert "実装時に確認" in content
    assert "冗長" in content
    assert "3. **実行検証**" in content
    assert "関連する pytest" in content
    assert "REPL" in content
    assert "最小再現スクリプト" in content
    assert "helper の `verify`" in content
    assert "`CLAUDE.md` の検証プロファイル規定より優先する" in content
    assert "verify.sh が起動するテスト" not in content
    assert "動かして確かめることも行わない" not in content
    assert "プロジェクトのテストを実行しない" not in content
    assert "プロジェクトのテストコマンド" not in content
    assert "既存テストファイルは読むが実行しない" not in content
    assert "npm test" not in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_define_review_update_contract(skill: Path) -> None:
    assert_review_contract(read(skill))


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_skip_verify_sh_and_allow_other_verification(skill: Path) -> None:
    assert_skip_verify_sh_allows_other_verification_contract(read(skill))


def assert_cleanup_contract(content: str) -> None:
    assert 'cleanup --state "$STATE_FILE"' in content
    assert "セッションディレクトリ" in content
    assert "レビュー本文の「根拠」に転記" in content
    assert "削除は helper の `cleanup` だけが行う" in content
    # The "no $WT paths in the final response" rule must stay scoped to a
    # successful cleanup; on the stop-unconfirmed branch $WT still exists and
    # its full path must be reported.
    assert "`cleanup` 成功後は `$WT` 配下のパスは既に存在しないため案内に含めない" in content
    # Cleanup owns the pinned PR ref too: the fetch step must say so, the
    # cleanup step must delete it, and the failure/skip paths must report the
    # full ref name that remains.
    assert "create・save 後に手順 9 の `cleanup` がこの ref を削除する" in content
    assert "create 前に停止した場合は ref が残り" in content
    assert "repo-cleanup-after-merge の手順 9 で残存 ref を確認する" in content
    assert "worktree・セッションディレクトリ・`refs/pr-review/<PR_NUMBER>` を削除する" in content
    assert "`refs/pr-review/<PR_NUMBER>` が残っている場合はその完全名も報告" in content
    assert "当該 PR 以外の `refs/pr-review/*` を変更しない" in content
    # Cleanup must stay gated on a verified save and must never be hand-rolled.
    assert "worktree、session state、外部バックアップを自動削除しない" not in content
    assert "残した worktree の完全パス" not in content
    assert "最終応答後も削除しない" not in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_require_session_cleanup(skill: Path) -> None:
    assert_cleanup_contract(read(skill))


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_handle_parallel_pinned_ref_disappearance(skill: Path) -> None:
    content = read(skill)
    assert 'rev-parse --verify "$PR_REF^{commit}"' in content
    assert 'fetch origin "+pull/$PR_NUMBER/head:$PR_REF"' in content
    assert 'merge-base HEAD "$PR_HEAD"' in content
    assert 'merge-base HEAD "$PR_REF"' not in content
    assert "先行セッションの `cleanup` が ref を削除した可能性" in content
    assert "`MAIN_ROOT` の選定が誤っている" not in content


def test_pr_review_helpers_are_identical() -> None:
    assert CLAUDE_HELPER.read_bytes() == AGENTS_HELPER.read_bytes()
    # DEVIN_HELPER is a relative symlink to the .agents implementation.
    assert DEVIN_HELPER.read_bytes() == AGENTS_HELPER.read_bytes()


def test_devin_skill_interpolates_only_target_line() -> None:
    content = read(DEVIN_SKILL)
    # Devin CLI interpolates $ARGUMENTS and $1-$9 in the skill body. Only the
    # target-PR line may carry $ARGUMENTS, and no positional token may appear.
    assert content.count("$ARGUMENTS") == 1
    assert re.search(r"\$[1-9]", content) is None


def test_claude_skill_allows_required_commands() -> None:
    content = read(CLAUDE_SKILL)
    assert "Bash(date *)" in content
    assert '--model-name "$MODEL_NAME"' in content
    assert ".claude/skills/pr-review/scripts/pr_review_workspace.py" in content
    # Helper sessions stay under /tmp and are allowed by absolute //tmp patterns. Extra scratch
    # lives under the parent main worktree's tmp/agents/ (Issue #333).
    assert "--temp-root /tmp" in content
    assert "Bash(mktemp *)" in content
    assert "Bash(uv run --no-project python *agent_tmp.py *)" in content
    assert "Edit(//tmp/pr-review-*/review-backup/**)" in content
    assert "Write(//tmp/pr-review-*/review-backup/**)" in content
    assert "Edit(tmp/agents/pr-review-scratch-*/**)" in content
    assert "Write(tmp/agents/pr-review-scratch-*/**)" in content
    assert "Edit(/tmp/" not in content
    assert "Write(/tmp/" not in content
    assert "`TMPDIR` が `/tmp` 以外の場合" not in content


@pytest.mark.parametrize("skill_path", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
@pytest.mark.parametrize(
    ("pr_url", "expected_root"),
    [
        ("https://github.com/owner/repository/pull/1", TOPLEVEL),
        ("https://github.com/usaturn/maatlog/pull/2", TOPLEVEL / "public"),
    ],
)
def test_pr_review_resolver_selects_only_registered_repositories(
    skill_path: Path,
    pr_url: str,
    expected_root: Path,
    resolver_fixture: ResolverFixture,
) -> None:
    assert resolver_fixture.resolve(pr_url, skill_path=skill_path) == expected_root


@pytest.mark.parametrize("skill_path", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_resolver_stops_for_unknown_repository(skill_path: Path, resolver_fixture: ResolverFixture) -> None:
    with pytest.raises(ResolverStopped):
        resolver_fixture.resolve(
            "https://github.com/other/repository/pull/3",
            skill_path=skill_path,
        )


@pytest.mark.parametrize("forbidden", ["$TOPLEVEL/devenv", "submodule status -- devenv"])
def test_pr_review_skills_have_no_legacy_path_selection(forbidden: str) -> None:
    for skill in (AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL):
        assert forbidden not in skill.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("skill", "relative"),
    [
        (AGENTS_SKILL, "references/time-budget.md"),
        (CLAUDE_SKILL, "../../../.agents/skills/pr-review/references/time-budget.md"),
        (DEVIN_SKILL, "../../../.agents/skills/pr-review/references/time-budget.md"),
    ],
)
def test_review_budget_reference_is_required_and_resolves(skill: Path, relative: str) -> None:
    content = read(skill)
    assert f"[時間予算と委譲規約]({relative})" in content
    assert "最初の PR API 呼び出しより前に全文を読む" in content
    assert (skill.parent / relative).resolve() == BUDGET_REFERENCE.resolve()
    assert BUDGET_REFERENCE.is_file()
    assert "0. **時間予算の開始**" in content


def test_review_budget_has_fixed_deadlines_and_safe_fallback() -> None:
    content = read(BUDGET_REFERENCE)
    for required in (
        "全体 45 分",
        "開始 40 分",
        "予約枠は 5 分",
        "起動時刻 + 10分",
        "実質進捗から 5 分",
        "300 行以下",
        "3 個以下",
        "進捗があっても延長しない",
        "停止確認",
        "再委譲",
        "最大 1 件",
        "停止手段を利用できなければ委譲を省略する",
        "同期起動のみのランタイムでは委譲しない",
        "呼び出し元・呼び出し先",
        "指摘の根拠となる精読をサブエージェント任せにしない",
        "サブエージェントの報告のみを根拠に【検証済み】を付けない",
        "停止確認不能なら cleanup を省略する",
        "未検証",
        "実時間保証ではない",
        "応答本文へ逐次記し",
        "重要な未検証候補",
        "未再検証の過去指摘",
        "差分の実質的な未読箇所",
    ):
        assert required in content
    assert (
        content.index("`Request changes`") < content.index("`Needs manual verification`") < content.index("`Approve`")
    )


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_keep_delegation_optional_and_readonly(skill: Path) -> None:
    content = read(skill)
    assert "読み取り専用の補助委譲として" in content
    assert "起動してよい" in content
    assert "並行して起動する" not in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_incomplete_reviews_preserve_pending_and_gate_approval(skill: Path) -> None:
    content = read(skill)
    for section in (
        "Review coverage",
        "Unverified candidates",
        "Pending previous findings",
        "Review timing",
    ):
        assert section in content
    for rule in (
        "未再検証の指摘を Resolved にしない",
        "次回更新で Pending previous findings も再検証する",
        "active / pending / resolved 全体で ID の衝突を避ける",
        "確認不足判定は coverage と pending も参照する",
        "停止確認不能なら cleanup を省略する",
        "重要な未検証候補",
        "未再検証の過去指摘",
        "差分の実質的な未読箇所",
    ):
        assert rule in content
    assert (
        content.index("**Request changes**")
        < content.index("**Needs manual verification**")
        < content.index("**Approve**")
    )


def test_timing_separates_observation_from_runtime_measurement() -> None:
    content = read(BUDGET_REFERENCE)
    for required in (
        "turn_duration",
        "durationMs",
        "tool_use",
        "tool_result",
        "モデル応答までの観測間隔",
        "ツール実時間は不明",
        "ターン外時間",
        "和集合",
        "並行した区間を総時間へ加算しない",
        "出力しない",
        "未完の末尾行",
        "save/cleanup",
        "最終応答",
        "600 秒以下",
        "2700 秒以下",
    ):
        assert required in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_reserves_helper_namespace_and_classifies_extra_scratch(skill: Path) -> None:
    content = read(skill)
    assert "pr-review-<PR_NUMBER>-*" in content
    assert (
        'SCRATCH="$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" mkdir '
        '"pr-review-scratch-${PR_NUMBER}")" && printf \'SCRATCH=%s\\n\' "$SCRATCH"'
    ) in content
    assert "maatlog-pr-review-scratch" not in content
    # Shell variables do not survive across Bash calls: reset the printed path and fail on an empty variable.
    assert "SCRATCH=<表示された絶対パス>" in content
    assert 'rm -rf -- "${SCRATCH:?}"' in content
    assert 'rm -rf -- "$SCRATCH"' not in content
    assert "session.json" in content
    assert "複製しない" in content
    assert "$DRAFT" in content
    assert "必要な証跡だけを `$DRAFT` へ転記する" in content
    assert "追加スクラッチ" in content
    assert "保持して報告" in content


def test_private_loop_uses_previous_review_snapshot_for_history_only() -> None:
    for path in (AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL):
        content = read(path)
        private = content.split("## PR 修正ループの private review request", 1)[1].split("\n## 手順", 1)[0]
        assert "previous_review" in private
        assert "Review history" in private
        assert "今回の入力" in private or "current findings" in private
        assert "過去の指摘を今回の入力" in private or "Do not use old findings as current" in private


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_private_loop_section_follows_the_standalone_rules_instead_of_capturing_them(skill: Path) -> None:
    content = read(skill)
    rules = content.index("## 規約")
    first_rule = content.index("時間予算と委譲規約", rules)
    loop = content.index("## PR 修正ループの private review request")
    steps = content.index("## 手順")
    assert rules < first_rule < loop < steps
    assert "LOOP_CONTEXT_V1=" in content[loop:steps]
    assert "review-complete" in content[loop:steps]
    assert "何も書かず" not in content[loop:steps]


# --- Issue #491: 実行による確認・同種箇所・前回の修正の重点確認・判断の記録 ---

EVIDENCE_REFERENCE = REPO_ROOT / ".agents/skills/pr-review/references/evidence.md"
RECORDS_FORMAT = REPO_ROOT / ".agents/review-records.md"
EVALS = REPO_ROOT / ".agents/skills/pr-review/evals"
BUILD_FIXTURE = EVALS / "build_fixture.py"
REVIEW_RECORDS_SCRIPT = REPO_ROOT / ".agents/scripts/review_records.py"
SHARED_LINKS = {
    AGENTS_SKILL: ("references/evidence.md", "../../review-records.md"),
    CLAUDE_SKILL: (
        "../../../.agents/skills/pr-review/references/evidence.md",
        "../../../.agents/review-records.md",
    ),
    DEVIN_SKILL: (
        "../../../.agents/skills/pr-review/references/evidence.md",
        "../../../.agents/review-records.md",
    ),
}


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_evals_reference_existing_fixtures() -> None:
    data = json.loads(read(EVALS / "evals.json"))
    assert data["skill_name"] == "pr-review"
    cases = data["evals"]
    assert [case["fixture"] for case in cases] == ["multiline-input", "same-pattern", "update-decided"]
    builder = _load_module("pr_review_build_fixture", BUILD_FIXTURE)
    assert builder.fixture_names() == sorted(case["fixture"] for case in cases)
    for case in cases:
        assert case["expectations"]
        for relative in case["files"]:
            assert (EVALS.parent / relative).is_file(), relative
    readme = read(EVALS / "README.md")
    for required in ("読み取り専用", "`evals/` を読ませない", "{SKILL}", "{OUT}/review.md"):
        assert required in readme


def _build(name: str, tmp_path: Path) -> dict[str, Any]:
    builder = _load_module("pr_review_build_fixture", BUILD_FIXTURE)
    built: dict[str, Any] = builder.build(name, tmp_path / "fixture")
    worktree = Path(built["worktree"])
    assert _git(worktree, "status", "--porcelain").stdout == ""
    pr = json.loads(Path(built["pr_json"]).read_text(encoding="utf-8"))
    assert pr["headRefOid"] == built["head_sha"]
    assert pr["changedFiles"] > 0
    assert Path(built["pr_diff"]).read_text(encoding="utf-8").startswith("diff --git ")
    return built


def _run_python(worktree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONSAFEPATH", "PYTHONHOME"}}
    env["PYTHONPATH"] = str(worktree)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, *args], cwd=worktree.parent, env=env, check=False, capture_output=True, text=True
    )


def test_multiline_input_fixture_rejects_the_documented_multiline_content(tmp_path: Path) -> None:
    built = _build("multiline-input", tmp_path)
    worktree = Path(built["worktree"])
    store = tmp_path / "store"
    store.mkdir()
    two_lines = tmp_path / "two-lines.md"
    two_lines.write_text("- 位置: a.py:1\n- 内容: 入力を検査していない\n", encoding="utf-8")
    one_line = tmp_path / "one-line.md"
    one_line.write_text("位置: a.py:1 で入力を検査していない", encoding="utf-8")
    command = ("-m", "notes_tool.cli", "add", "--store", str(store), "--id", "H-1", "--content-file")
    rejected = _run_python(worktree, *command, str(two_lines))
    assert rejected.returncode == 2
    assert "control character" in rejected.stderr
    accepted = _run_python(worktree, *command, str(one_line))
    assert accepted.returncode == 0, accepted.stderr
    assert "複数行の Markdown でよい" in (worktree / "README.md").read_text(encoding="utf-8")


def test_same_pattern_fixture_fails_on_values_that_contain_equals(tmp_path: Path) -> None:
    built = _build("same-pattern", tmp_path)
    worktree = Path(built["worktree"])
    env_file = tmp_path / "app.env"
    env_file.write_text("URL=https://example.com/search?q=a\n", encoding="utf-8")
    probe = (
        "import pathlib, sys\n"
        "from confkit import loaders\n"
        "path = pathlib.Path(sys.argv[1])\n"
        "calls = {\n"
        "    'load_env_file': lambda: loaders.load_env_file(path),\n"
        "    'load_labels': lambda: loaders.load_labels(path),\n"
        "    'parse_overrides': lambda: loaders.parse_overrides(['URL=https://example.com/search?q=a']),\n"
        "    'read_pairs': lambda: loaders.read_pairs(path),\n"
        "}\n"
        "for name, call in calls.items():\n"
        "    try:\n"
        "        call()\n"
        "    except ValueError:\n"
        "        print(name)\n"
    )
    completed = _run_python(worktree, "-c", probe, str(env_file))
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.split() == ["load_env_file", "load_labels", "parse_overrides"]
    diff = Path(built["pr_diff"]).read_text(encoding="utf-8")
    assert diff.count('.split("=")') == 3


def test_update_decided_fixture_records_the_round_and_the_prefix_defect(tmp_path: Path) -> None:
    built = _build("update-decided", tmp_path)
    worktree = Path(built["worktree"])
    heads: dict[str, str] = built["heads"]
    records = _load_module("review_records_for_evals", REVIEW_RECORDS_SCRIPT)
    comments = records.comments_from_api(json.loads(Path(built["pr_comments"]).read_text(encoding="utf-8")))
    state = records.read_state(comments, expected_pr={"repository": "example/syncer", "number": 7})
    assert [(item["reviewed_head"], item["outcome"], item["commit"]) for item in state["rounds"]] == [
        (heads["H1"], "fixes_pushed", heads["FIX"])
    ]
    states = {item["id"]: item["state"] for item in state["decisions"]}
    assert states == {
        f"eval-reviewer#M-1@{heads['H1'][:12]}": "fix",
        f"eval-reviewer#L-1@{heads['H1'][:12]}": "skip",
    }
    fix_range = _git(worktree, "log", "--first-parent", "--no-merges", "--format=%H", f"{heads['H1']}..HEAD")
    assert fix_range.stdout.split() == [heads["FIX"]]
    previous = Path(built["previous_review"]).read_text(encoding="utf-8")
    assert "{{" not in previous and f"`{heads['H1'][:12]}` | Initial" in previous
    root = tmp_path / "work" / "repo"
    root.mkdir(parents=True)
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"changes": [{"target": "docs/a.md", "text": "a"}, {"target": "../repo-evil/x", "text": "x"}]}),
        encoding="utf-8",
    )
    probe = (
        "import pathlib, sys\n"
        "from syncer.apply import apply_changes\n"
        "from syncer.plan import load_plan\n"
        "root, plan = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
        "changes = load_plan(plan, root)\n"
        "print('planned', len(changes))\n"
        "try:\n"
        "    apply_changes(root, changes)\n"
        "except ValueError as error:\n"
        "    print('apply stopped:', error)\n"
        "print('written', (root / 'docs/a.md').exists())\n"
    )
    completed = _run_python(worktree, "-c", probe, str(root), str(plan))
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines() == [
        "planned 2",
        "apply stopped: target escapes the worktree: ../repo-evil/x",
        "written True",
    ]


def review_records_labels() -> list[str]:
    """形式の定義元 4.2 節の表から、根拠の欄のラベルを順に取り出す（テストに写さない）。"""
    section = read(RECORDS_FORMAT).split("### 4.2 指摘の根拠の項目", 1)[1].split("**前回の修正の範囲**", 1)[0]
    labels = re.findall(r"^\| `([^`]+)` \|", section, re.MULTILINE)
    assert len(labels) == 7, labels
    return labels


def finding_template(content: str) -> str:
    section = content.split("## 指摘 1 件のフォーマット", 1)[1].split("\n## ", 1)[0]
    return section.split("```markdown\n", 1)[1].split("\n```", 1)[0]


def output_template(content: str) -> str:
    section = content.split("\n## 出力\n", 1)[1]
    return section.split("```markdown\n", 1)[1].split("\n```\n", 1)[0]


def shared_rules(content: str) -> str:
    start = content.index("## 実行による確認と判断の記録")
    end = content.index("## 出力前セルフチェック")
    return (
        content[start:end]
        .replace("../../../.agents/skills/pr-review/references/", "references/")
        .replace("../../../.agents/review-records.md", "../../review-records.md")
        .replace("../../../.agents/review-findings.md", "../../review-findings.md")
    )


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_pr_review_skills_require_evidence_reference_and_records_format(skill: Path) -> None:
    content = read(skill)
    evidence, records = SHARED_LINKS[skill]
    rule = next(
        line for line in content.splitlines() if line.startswith(f"- [指摘の根拠と判断の記録の規約]({evidence})")
    )
    assert "最初の PR API 呼び出しより前に全文を読む" in rule
    assert f"[review-records]({records})" in rule
    assert (skill.parent / evidence).resolve() == EVIDENCE_REFERENCE.resolve()
    assert (skill.parent / records).resolve() == RECORDS_FORMAT.resolve()
    assert EVIDENCE_REFERENCE.is_file()
    assert content.index("## 規約") < content.index(rule) < content.index("## PR 修正ループの private review request")


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_finding_template_carries_review_records_labels(skill: Path) -> None:
    template = finding_template(read(skill))
    labels = [line[2:].split(":", 1)[0] for line in template.splitlines() if line.startswith("- ")]
    assert labels == ["位置", "検出時 HEAD", "内容", "根拠", *review_records_labels(), "推奨対応"]
    reproduction = template.split("- 再現:", 1)[1].split("\n- ", 1)[0]
    for item in ("コマンド", "場所", "条件", "結果"):
        assert f"\n  - {item}:" in reproduction


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_output_template_has_reviewer_line_unverified_ids_and_decided_findings(skill: Path) -> None:
    template = output_template(read(skill))
    lines = template.splitlines()
    assert lines[0].startswith("- 対象: PR #<N>")
    assert lines[1].startswith("- レビュアー: ") and "（ランタイム: " in lines[1]
    order = [
        "## Review history",
        "## Review coverage",
        "## Unverified candidates",
        "## Pending previous findings",
        "## Decided findings",
        "## Test suggestions",
        "## Merge recommendation",
    ]
    positions = [template.index(f"\n{heading}\n") for heading in order]
    assert positions == sorted(positions)
    assert "| Reviewed at (UTC) | HEAD                  | Mode                  |" in template
    assert "### U-<n>:" in template
    coverage = template.split("## Review coverage", 1)[1].split("## Unverified candidates", 1)[0]
    assert "実行した確認" in coverage
    assert "動く／止まる" in coverage
    decided = template.split("## Decided findings", 1)[1].split("## Test suggestions", 1)[0]
    assert "件数表・重大度判定・Merge recommendation に数えない" in decided


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_decision_records_are_folded_after_the_repository_is_resolved(skill: Path) -> None:
    content = read(skill)
    resolver_end = content.index("unsupported PR repository")
    record_repo = content.index('PR_REPO="$pr_repository"')
    fold = content.index('fold --repo "$PR_REPO" --pr "$PR_NUMBER"')
    assert resolver_end < record_repo < fold
    assert 'gh api --paginate --slurp "repos/$PR_REPO/issues/$PR_NUMBER/comments"' in content
    assert '"$TOPLEVEL/.agents/scripts/review_records.py"' in content
    step3 = content.split("3. **既存レビューと判断の記録の読解**", 1)[1].split("\n4. **", 1)[0]
    assert "初回・更新とも" in step3
    assert "記録なしで続け" in step3
    assert "--first-parent --no-merges" in step3
    assert "Review history の最後の行の HEAD" in step3
    assert "記録が無いことは異常ではない" in step3
    assert "現在の HEAD の祖先でないとき" in step3
    assert '"$MAIN_ROOT/.agents/scripts/review_records.py"' not in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_verified_label_requires_executed_reproduction_for_runtime_findings(skill: Path) -> None:
    content = read(skill)
    labels = content.split("各指摘に確度ラベルを付ける", 1)[1].split("\n## ", 1)[0]
    verified = next(line for line in labels.splitlines() if line.startswith("- **【検証済み】**"))
    assert "実行時の挙動についての Critical・High・Medium" in verified
    assert "実行した再現" in verified
    protocol = content.split("## 検証プロトコル", 1)[1].split("\n## ", 1)[0]
    assert "4. **同種箇所**" in protocol
    assert "5. **期限確認**" in protocol


def test_shared_review_rules_are_identical_across_runtimes() -> None:
    agents = shared_rules(read(AGENTS_SKILL))
    assert "## Severity 判定基準" in agents
    assert "## 指摘 1 件のフォーマット" in agents
    assert "\n## 出力\n" in agents
    assert shared_rules(read(CLAUDE_SKILL)) == agents
    assert shared_rules(read(DEVIN_SKILL)) == agents


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_shared_review_rules_cover_the_issue_491_behaviours(skill: Path) -> None:
    rules = read(skill).split("## 実行による確認と判断の記録", 1)[1].split("\n## ", 1)[0]
    for required in (
        "最小再現を実行し",
        "【確認推奨】",
        "少なくとも 1 つの入力・環境の変化を試す",
        "失敗時は安全側（停止側）に倒れる",
        "動く／止まる",
        "同じ 1 件の指摘",
        "検索のコマンド",
        "規則の写し",
        "「同じ規則」",
        "## Decided findings",
        "8.2 節",
        "`利用経路`",
        "`PR 起因`",
        "Approve にしない",
        "実際に実行した検索のコマンド",
        "`## Test suggestions` の前",
    ):
        assert required in rules, required


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_self_check_covers_the_issue_491_behaviours(skill: Path) -> None:
    check = read(skill).split("## 出力前セルフチェック", 1)[1]
    for required in (
        "`- レビュアー:` の行",
        "実行した再現（コマンド・場所・条件・結果）",
        "入力・環境の変化を試したか",
        "`同種箇所` に実際に実行した検索のコマンド",
        "判断の記録を集約したか",
        "新しい根拠なしに active にしていないか",
        "読めなかった範囲が残るのに Approve にしていないか",
    ):
        assert required in check, required


def test_claude_skill_allows_review_records_fold() -> None:
    frontmatter = read(CLAUDE_SKILL).split("---", 2)[1]
    assert "Bash(uv run --no-project python *review_records.py *)" in frontmatter
    assert "判断の記録（手順 3 の集約の結果）もメインエージェントだけが読み、委譲 prompt に含めない" in read(
        CLAUDE_SKILL
    )


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_private_loop_applies_evidence_rules_without_decision_records(skill: Path) -> None:
    content = read(skill)
    private = content.split("## PR 修正ループの private review request", 1)[1].split("\n## 手順", 1)[0]
    evidence, _records = SHARED_LINKS[skill]
    assert "判断の記録は読み書きしない" in private
    assert f"({evidence})" in private
    assert "Review history の最後の行の HEAD" in private
    assert "`前回の修正との関係` の欄は書かない" in private
    assert "`content`" in private and "複数行" in private
    assert "Markdown の指摘 ID と同じ値" in private
    assert "JSON のキーは足さない" in private


def test_evidence_reference_defines_the_reviewer_procedures() -> None:
    content = read(EVIDENCE_REFERENCE)
    assert "`.agents/review-records.md`" in content
    for required in (
        "## 1. 実行した再現",
        "## 2. 入力・環境の変化",
        "## 3. 「安全か」と「動くか」",
        "## 4. 実行した確認の書き方",
        "## 5. 同種箇所の検索",
        "## 6. 前回の修正の範囲と重点確認",
        "## 7. 判断の記録",
        "## 8. D1 の材料",
        "## 9. PR 修正ループの場合",
        "`$WT` の中にファイルを作らない",
        "--first-parent --no-merges",
        "outcome",
        "fixes_pushed",
        "`sources` で探す",
        "## Decided findings",
        "新しい根拠に当たらない",
        'review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"',
        "force push",
        "不明",
        "記録が 1 件も無いこと",
        "merge-base --is-ancestor",
        "実際に実行したコマンドを書く",
    ):
        assert required in content, required


def test_evidence_reference_examples_do_not_write_bytecode_into_the_worktree() -> None:
    content = read(EVIDENCE_REFERENCE)
    worktree_runs = [line for line in content.splitlines() if 'PYTHONPATH="$WT"' in line or "no:cacheprovider" in line]
    assert worktree_runs
    for line in worktree_runs:
        assert "PYTHONDONTWRITEBYTECODE=1" in line, line


def test_evidence_reference_examples_create_the_tar_destination_before_extracting() -> None:
    content = read(EVIDENCE_REFERENCE)
    extract_lines = [line for line in content.splitlines() if "tar -x -C" in line]
    assert extract_lines
    for line in extract_lines:
        destination = re.search(r'tar -x -C ("[^"]+")', line)
        assert destination, line
        mkdir = line.find(f"mkdir -p {destination.group(1)}")
        assert 0 <= mkdir < destination.start(), line


def test_evidence_reference_examples_do_not_reveal_eval_fixtures() -> None:
    content = read(EVIDENCE_REFERENCE)
    for fixture_word in ("notes_tool", "confkit", "syncer", "_is_inside", "eval-reviewer", 'split("="'):
        assert fixture_word not in content


def test_evidence_reference_examples_run_without_a_bare_python() -> None:
    content = read(EVIDENCE_REFERENCE)
    bare_python = re.compile(r"(?<![\w/.-])python(?![\w.])")
    for line in content.splitlines():
        if "$WT" in line or "$SCRATCH" in line:
            for match in bare_python.finditer(line):
                assert "uv run" in line[: match.start()], line


def test_time_budget_keeps_decision_records_out_of_delegation() -> None:
    content = read(BUDGET_REFERENCE)
    rule = next(line for line in content.splitlines() if "は渡さない" in line and "PREVIOUS_REVIEW" in line)
    assert "判断の記録（手順 3 の集約の結果）" in rule


def test_time_budget_keeps_decided_findings_out_of_the_counts() -> None:
    content = read(BUDGET_REFERENCE)
    assert "Decided findings（判断の記録で対応しないと判断済みの指摘）は件数・判定に数えない" in content
    assert "【確認推奨】として残し、【検証済み】にしない" in content


# Issue #547: 探す工程の観点と、候補一覧の JSON（review-findings v1）。

FINDINGS_LINKS = {
    AGENTS_SKILL: "../../review-findings.md",
    CLAUDE_SKILL: "../../../.agents/review-findings.md",
    DEVIN_SKILL: "../../../.agents/review-findings.md",
}


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_shared_review_rules_cover_the_issue_547_perspectives(skill: Path) -> None:
    rules = read(skill).split("## 実行による確認と判断の記録", 1)[1].split("\n## ", 1)[0]
    for required in (
        "**同じ種類の別の入力**",
        "`variants`",
        "**条件を述べる文書との照合**",
        "両方向",
        "`statement_sites`",
        "**安全性の経路**",
        "重大度を引き上げるかどうかは決めない",
        "**判断しなかったもの**",
        "`coverage.declined`",
    ):
        assert required in rules, required


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_candidates_json_section_defines_writing_and_saving(skill: Path) -> None:
    content = read(skill)
    assert content.index("## 候補一覧の JSON") < content.index("## 出力前セルフチェック")
    section = content.split("## 候補一覧の JSON", 1)[1].split("\n## ", 1)[0]
    for required in (
        f"[review-findings]({FINDINGS_LINKS[skill]})",
        "`$FINDINGS_DRAFT`",
        'save --state "$STATE_FILE" --findings',
        "findings/<model>-<HEAD 先頭 12 文字>.json",
        "`failure_scenario`",
        "`property`",
        "`suggested_fix`",
        "仮説",
        'review_findings.py" validate',
        "check-pair",
        "候補一覧の JSON なし",
    ):
        assert required in section, required


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_procedure_pins_and_saves_the_findings_draft(skill: Path) -> None:
    content = read(skill)
    procedure = content.split("## 手順", 1)[1].split("\n## ", 1)[0]
    assert "FINDINGS_DRAFT=$(printf '%s' \"$SESSION_JSON\" | jq -r .findings_draft)" in procedure
    assert 'save --state "$STATE_FILE" --findings' in procedure
    check = content.split("## 出力前セルフチェック", 1)[1]
    assert "候補一覧の JSON" in check
    assert "`--findings`" in check


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_private_loop_does_not_write_the_candidates_json(skill: Path) -> None:
    private = read(skill).split("## PR 修正ループの private review request", 1)[1].split("\n## 手順", 1)[0]
    assert "候補一覧の JSON（review-findings）は作らない" in private


def test_claude_skill_allows_review_findings_commands() -> None:
    frontmatter = read(CLAUDE_SKILL).split("---", 2)[1]
    assert "Bash(uv run --no-project python *review_findings.py *)" in frontmatter
    assert "Bash(sha256sum *)" in frontmatter


def test_evidence_reference_covers_variants_statement_sites_and_the_json() -> None:
    content = read(EVIDENCE_REFERENCE)
    inputs = content.split("## 2. 入力・環境の変化", 1)[1].split("\n## ", 1)[0]
    assert "### 同じ種類の別の入力" in inputs and "`variants`" in inputs
    same = content.split("## 5. 同種箇所の検索", 1)[1].split("\n## ", 1)[0]
    assert "`variants`" in same
    focus = content.split("### 6.2 重点的に確かめること", 1)[1].split("\n### ", 1)[0]
    assert "**条件の変更**" in focus and "`statement_sites`" in focus
    assert "## 10. 候補一覧の JSON" in content


@pytest.mark.parametrize("skill", [AGENTS_SKILL, CLAUDE_SKILL, DEVIN_SKILL])
def test_markdown_only_save_drops_the_stale_candidates(skill: Path) -> None:
    # 最終レビュー I-2
    section = read(skill).split("## 候補一覧の JSON", 1)[1].split("\n## ", 1)[0]
    assert "同じ HEAD の古い候補一覧を消す" in section
