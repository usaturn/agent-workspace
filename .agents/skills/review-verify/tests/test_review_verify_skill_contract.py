"""Issue #547: review-verify（候補を確かめてまとめる工程）のスキル文書の仕様。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
AGENTS_SKILL = REPO_ROOT / ".agents/skills/review-verify/SKILL.md"
CLAUDE_SKILL = REPO_ROOT / ".claude/skills/review-verify/SKILL.md"
EVALS = REPO_ROOT / ".agents/skills/review-verify/evals"
SKILLS = (AGENTS_SKILL, CLAUDE_SKILL)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def frontmatter(content: str) -> str:
    return content.split("---", 2)[1]


def body(content: str) -> str:
    return content.split("---", 2)[2]


def normalized_body(path: Path) -> str:
    return body(read(path)).replace("../../../.agents/skills/", "../").replace("../../../.agents/", "../../")


def section(content: str, heading: str) -> str:
    marker = f"\n## {heading}"
    assert marker in content, heading
    return content.split(marker, 1)[1].split("\n## ", 1)[0]


def test_both_runtimes_share_the_same_body() -> None:
    assert normalized_body(CLAUDE_SKILL) == normalized_body(AGENTS_SKILL)


@pytest.mark.parametrize("skill", SKILLS)
def test_frontmatter_names_the_skill_and_its_output(skill: Path) -> None:
    meta = frontmatter(read(skill))
    assert "\nname: review-verify\n" in meta
    description = meta.split("description:", 1)[1].split("\n", 1)[0]
    for token in ("確認済みの一覧", "review-fix-planning", "修正の確認", "採否は決めない"):
        assert token in description, token


@pytest.mark.parametrize("skill", SKILLS)
def test_links_resolve(skill: Path) -> None:
    for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", read(skill)):
        if target.startswith(("http://", "https://")):
            continue
        assert (skill.parent / target).resolve().exists(), target


@pytest.mark.parametrize("skill", SKILLS)
def test_rules_keep_the_verifier_read_only_and_out_of_adoption(skill: Path) -> None:
    rules = section(read(skill), "守ること")
    for token in (
        "読み取り専用",
        "`verified/`",
        "git show",
        "作業ツリーのファイルを根拠にしない",
        "`not_reproduced` にしない",
        "重大度の再評価",
        "採否",
        "修正の設計",
        "秘密の値",
    ):
        assert token in rules, token


@pytest.mark.parametrize("skill", SKILLS)
def test_isolated_worktree_and_teardown_are_defined(skill: Path) -> None:
    content = read(skill)
    isolation = section(content, "隔離した worktree での再現")
    for token in (
        'REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"',
        "`review-fix-planning.XXXXXX`",
        'git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$VERIFY_HEAD"',
        'test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$VERIFY_HEAD^{commit}")"',
        'git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "${REPRO_ROOT:?}"',
        # Issue #483: a usaturn repository without a checkout in the parent is cloned inside $REPRO_ROOT
        'review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"',
        "`worktree remove` が失敗したら",
    ):
        assert token in isolation, token


@pytest.mark.parametrize("skill", SKILLS)
def test_time_budget_follows_the_pr_review_rules_with_its_own_values(skill: Path) -> None:
    budget = section(read(skill), "時間")
    assert "time-budget.md" in budget
    for token in ("30 分", "予約枠 5 分", "15 分", "予約枠 3 分", "最大 1 件", "再委譲しない"):
        assert token in budget, token


@pytest.mark.parametrize("skill", SKILLS)
def test_cycle_procedure_covers_the_issue_547_checks(skill: Path) -> None:
    procedure = section(read(skill), "サイクルの確認（`mode: cycle`）")
    for token in (
        "1. **集める**",
        "from-markdown",
        "古いレビュアー",
        "2. **まとめる**",
        "レビュアーの数は根拠にしない",
        "3. **確かめる**",
        "4. **別の入力を試す**",
        "5. **条件を述べている箇所と照合する**",
        "6. **未確認の範囲を閉じる**",
        "7. **PR 起因を確かめる**",
        "安全性の経路",
        "8. **書き出す**",
        'review_findings.py" validate',
    ):
        assert token in procedure, token


@pytest.mark.parametrize("skill", SKILLS)
def test_fix_check_is_scoped_to_the_fix_and_written_per_attempt(skill: Path) -> None:
    fix_check = section(read(skill), "修正の確認（`mode: fix_check`）")
    for token in (
        "push する前",
        "新しいコンテキスト",
        "修正の差分",
        "別の入力",
        "条件を述べている箇所",
        "書き足した説明",
        "PR 全体の再レビューはしない",
        "verified/<修正後 HEAD 先頭 12 文字>.fix-check.json",
    ):
        assert token in fix_check, token


@pytest.mark.parametrize("skill", SKILLS)
def test_outputs_and_accuracy_record_are_defined(skill: Path) -> None:
    output = section(read(skill), "書き出すもの")
    for token in (
        "verified/<HEAD 先頭 12 文字>.json",
        "verified/<HEAD 先頭 12 文字>.md",
        "`accuracy`",
        "見逃し",
        "遅れた発見",
        "一時ファイル",
    ):
        assert token in output, token


def test_claude_skill_allows_only_the_needed_writes() -> None:
    meta = frontmatter(read(CLAUDE_SKILL))
    for token in (
        "Write(reviews/*/*/*/verified/**)",
        "Edit(reviews/*/*/*/verified/**)",
        "Write(reviews/*/verified/**)",
        "Write(public/reviews/*/verified/**)",
        "Bash(uv run --no-project python *review_findings.py *)",
        "Bash(git *)",
        "Bash(gh *)",
    ):
        assert token in meta, token
    assert "Write(reviews/**)" not in meta


def test_evals_cover_the_issue_547_behaviours() -> None:
    evals = json.loads(read(EVALS / "evals.json"))["evals"]
    names = {item["name"] for item in evals}
    assert {
        "variants-beyond-the-reported-input",
        "statement-sites-in-other-documents",
        "unreproduced-claim-is-not-reproduced",
        "missing-environment-is-unverified",
        "duplicates-merge-with-every-source",
        "no-adoption-or-severity-change",
        "fix-check-scope",
    } <= names
    for item in evals:
        assert item["expectations"], item["name"]
        for name in item["files"]:
            assert (EVALS / name).is_file(), name


@pytest.mark.parametrize("skill", SKILLS)
def test_statement_sites_are_searched_by_old_wording_and_state_names(skill: Path) -> None:
    content = read(skill)
    cycle = section(content, "サイクルの確認（`mode: cycle`）")
    fix_check = section(content, "修正の確認（`mode: fix_check`）")
    for part in (cycle, fix_check):
        assert "状態・操作・コマンドの名前" in part
    assert "書き換える前の記述の語" in fix_check
    assert 'git -C "$TARGET_REPO_ROOT" diff <from>..<to> --' in fix_check
    assert 'statement-candidates --root "$TARGET_REPO_ROOT"' in fix_check
    assert "$MAIN_ROOT" not in read(skill)


@pytest.mark.parametrize("skill", SKILLS)
def test_narrowed_conditions_flag_unconditional_statements(skill: Path) -> None:
    fix_check = section(read(skill), "修正の確認（`mode: fix_check`）")
    assert "条件を狭めた" in fix_check
    assert "条件なしで述べている箇所" in fix_check


@pytest.mark.parametrize("skill", SKILLS)
def test_final_review_inputs_are_checked_before_they_are_trusted(skill: Path) -> None:
    # 最終レビュー I-1・I-2・M-1
    cycle = section(read(skill), "サイクルの確認（`mode: cycle`）")
    assert "check-pair" in cycle
    assert "Markdown を直接読む" in cycle
    assert "黙って落とさない" in cycle
    assert "挙動を実行した再現" in cycle


@pytest.mark.parametrize("skill", SKILLS)
def test_entrance_resolves_the_review_directory_with_review_target(skill: Path) -> None:
    # Issue #483: number, URL, or path; the owner rule stops other owners before reading reviews
    entrance = section(read(skill), "入口")
    for token in (
        'review_target.py" review-dir',
        "--for-planning",
        "reviews/<owner>/<repo>/",
        "usaturn",
        "対象外",
        "保存済みレビューも読まず",
        "候補の完全パス",
        "TARGET_REPO_ROOT",
        "旧配置",
    ):
        assert token in entrance, token
    cycle = section(read(skill), "サイクルの確認（`mode: cycle`）")
    assert 'gh pr view "$PR_URL" --json headRefOid,baseRefName' in cycle
