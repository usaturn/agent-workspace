"""Regression checks for rst-writer's preservation and verification guidance."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[3] / ".claude/skills/rst-writer/SKILL.md"


def test_preflight_inspects_untracked_directories_as_well_as_ignored_ones() -> None:
    guidance = SKILL.read_text(encoding="utf-8")

    assert "未追跡・ignored ディレクトリの中も確認" in guidance


def test_lint_guard_distinguishes_preexisting_backups_from_this_runs_backups() -> None:
    guidance = SKILL.read_text(encoding="utf-8")

    assert "作業前から存在した `.bak`" in guidance
    assert "今回の作業で作った `.bak`" in guidance
    assert "再実行" in guidance


def test_build_guard_reuses_generated_output_and_preserves_other_files() -> None:
    guidance = SKILL.read_text(encoding="utf-8")

    assert "build 出力先に既存の対象外ファイルがあれば" not in guidance
    assert "作業前から存在した再生成可能な build 出力" in guidance
    assert "生成物以外の既存ファイル" in guidance
    assert "上書きした build 出力を報告" in guidance
