from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SKILLS = [ROOT / f"{host}/skills/repo-cleanup-after-merge/SKILL.md" for host in (".agents", ".claude")]
CONFLICT_BYPASS = "`--force` / `--merge` / `git stash` / `git reset`"
EVALS = ROOT / ".agents/skills/repo-cleanup-after-merge/evals/evals.json"


def _section(content: str, start: str, end: str) -> str:
    return content.split(start, maxsplit=1)[1].split(end, maxsplit=1)[0]


@pytest.mark.parametrize("skill", SKILLS)
def test_missing_or_invalid_helper_evidence_is_reported_and_nonblocking(skill: Path) -> None:
    content = skill.read_text(encoding="utf-8")
    cleanup_step = content.split("### 6.", maxsplit=1)[1].split("### 7.", maxsplit=1)[0]

    assert "review-backup/ 欠落" in cleanup_step
    assert "対象外・保留" in cleanup_step
    assert "報告して保持し、削除しない" in cleanup_step
    assert "独立して安全に確認できる操作を続行する" in cleanup_step
    assert "session.json" in cleanup_step
    assert "state_file" in cleanup_step
    assert "worktree" in cleanup_step
    assert "draft" in cleanup_step
    assert "正しいリポジトリの `reviews/` 配下" in cleanup_step
    assert cleanup_step.index("対象外・保留") < cleanup_step.index("diff -rq")


@pytest.mark.parametrize("skill", SKILLS)
def test_cleanup_requires_only_known_helper_entries_and_retains_unknown_ones(
    skill: Path,
) -> None:
    content = skill.read_text(encoding="utf-8")
    cleanup_step = content.split("### 6.", maxsplit=1)[1].split("### 7.", maxsplit=1)[0]

    assert "worktree/` が残っている候補は手順 4・5 の worktree 安全確認に委ね" in cleanup_step
    assert "ゲート A では削除しない" in cleanup_step
    assert "worktree 削除後" in cleanup_step
    assert "直下のエントリが `session.json` と `review-backup/` のみ" in cleanup_step
    assert "未知のエントリ" in cleanup_step
    assert "パスとともに報告して保持" in cleanup_step
    assert "候補を削除しない" in cleanup_step


@pytest.mark.parametrize("skill", SKILLS)
def test_valid_helper_debris_keeps_diff_rq_gate(skill: Path) -> None:
    content = skill.read_text(encoding="utf-8")
    cleanup_step = content.split("### 6.", maxsplit=1)[1].split("### 7.", maxsplit=1)[0]

    assert "diff -rq" in cleanup_step
    assert "Files ... differ" in cleanup_step
    assert "stderr" in cleanup_step
    assert "previous-review.md" in cleanup_step


@pytest.mark.parametrize("skill", SKILLS)
def test_step7_gates_on_checkout_result_not_dirty_tree(skill: Path) -> None:
    step7 = _section(skill.read_text(encoding="utf-8"), "### 7.", "### 8.")

    assert "`git status --short` が空であることを確認する" not in step7
    assert "git checkout --no-recurse-submodules --detach origin/main" in step7
    assert "衝突パス" in step7
    assert "手順 7 を停止する" in step7
    assert "`git rev-parse HEAD` と `git status --short` が checkout 前の記録と一致" in step7
    assert CONFLICT_BYPASS in step7


@pytest.mark.parametrize("skill", SKILLS)
def test_step7_keeps_public_off_gitlink(skill: Path) -> None:
    content = skill.read_text(encoding="utf-8")
    step7 = _section(content, "### 7.", "### 8.")
    ownership = _section(content, "## 対象リポジトリの確定", "\n## ")

    assert "git submodule status public" in step7
    assert step7.index("git submodule status public") < step7.index("git checkout --no-recurse-submodules")
    assert "先頭が空白または `-`" in step7
    assert "先頭が `+`" in step7
    assert "`git submodule update` を実行せず" in step7
    assert "巻き戻さない" in step7
    assert "`git -C public rev-parse HEAD` が変わっていない" in step7
    assert "git submodule update --init --checkout public" in step7
    assert (
        "`git submodule status public` と `git submodule update --init --checkout public` は親側だけの操作"
        in ownership
    )
    assert "親経路の手順 7" in ownership


@pytest.mark.parametrize("skill", SKILLS)
def test_step7_records_carried_changes_after_submodule_branch(skill: Path) -> None:
    step7 = _section(skill.read_text(encoding="utf-8"), "### 7.", "### 8.")

    assert step7.count("引き継いだ未コミット変更") == 1
    assert step7.index("引き継いだ未コミット変更") > step7.index(
        "`git submodule update` が public 内の未コミット変更との衝突で失敗した場合"
    )
    assert "checkout の直後には記録しない" in step7


@pytest.mark.parametrize("skill", SKILLS)
def test_step8_branch_deletion_does_not_depend_on_dirty_tree(skill: Path) -> None:
    step8 = _section(skill.read_text(encoding="utf-8"), "### 8.", "### 9.")

    assert "dirty なだけでは止めない" in step8
    assert "手順 7 が衝突で停止した場合" in step8
    assert "git log --oneline origin/main..<branch>" in step8
    assert "HEAD が古いため削除を保留した" in step8
    assert "upstream が tip を含まないため削除を保留した" in step8
    assert "even though it is merged to HEAD" in step8
    assert "手順 7 の checkout が成功している: 未マージである" not in step8
    assert step8.index("git log --oneline origin/main..<branch>") < step8.index("手順 3 の判定が誤っている")


@pytest.mark.parametrize("skill", SKILLS)
def test_step11_reports_carried_changes_and_skipped_update(skill: Path) -> None:
    step11 = _section(skill.read_text(encoding="utf-8"), "### 11.", "\n## ")

    assert "手順 7 で引き継いだ未コミット変更" in step11
    assert "`git submodule update` を省略した" in step11
    assert "checkout 後の `git status --short`" not in step11
    assert "submodule の分岐を終えた後の `git status --short`" in step11


@pytest.mark.parametrize(
    ("skill", "heading"),
    [(SKILLS[0], "## ガードレール"), (SKILLS[1], "## やらないこと")],
)
def test_guardrails_forbid_bypassing_checkout_conflicts(skill: Path, heading: str) -> None:
    prohibitions = _section(skill.read_text(encoding="utf-8"), heading, "## 関連スキル")

    assert CONFLICT_BYPASS in prohibitions
    assert "gitlink と別の commit を指している public" in prohibitions


def test_evals_cover_dirty_tree_cases() -> None:
    evals = json.loads(EVALS.read_text(encoding="utf-8"))["evals"]
    names = {case["name"] for case in evals}
    ids = [case["id"] for case in evals]

    assert {
        "proceed-with-non-conflicting-dirty-tree",
        "stop-on-conflicting-checkout",
        "keep-public-ahead-of-gitlink",
    } <= names
    assert len(ids) == len(set(ids))


def test_non_conflicting_eval_shows_untracked_submodule_status() -> None:
    evals = json.loads(EVALS.read_text(encoding="utf-8"))["evals"]
    case = next(c for c in evals if c["name"] == "proceed-with-non-conflicting-dirty-tree")

    # untracked content だけの submodule は short 形式で `?`。`M` は新しい commit（先頭 `+`）を意味する
    assert "` ? public`" in case["prompt"]
    assert "` M public`" not in case["prompt"]
