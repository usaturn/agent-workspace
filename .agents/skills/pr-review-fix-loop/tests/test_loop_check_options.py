"""check-options が、start と同じ検査を PR・ロック・run・GitHub に触れずに行うことを確かめる（#678）。

issue-to-pr は worktree を作る前に check-options を呼び、何時間も実装した後で start が拒否する事態を避ける。
"""

from __future__ import annotations

import json
from typing import Any

import pytest


def check_options(loop: Any, capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, dict[str, Any]]:
    capsys.readouterr()
    code = loop.main(["check-options", *arguments])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture
def isolated(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """check-options が GitHub や親 checkout を使えば、偽の gh の呼び出しとして見えるようにする。"""
    monkeypatch.setattr(loop, "GitHub", lambda: env.github)
    monkeypatch.setattr(loop.target, "default_parent_root", lambda: env.parent)
    return env


def test_check_options_and_start_both_reject_an_unknown_role(
    loop: Any, isolated: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """check-options が拒否を見逃すと、issue-to-pr は何時間も実装した後で start に拒否される。"""
    code, output = check_options(loop, capsys, "--assign", "plan=alpha", "--template", str(isolated.template))
    with pytest.raises(loop.LoopError) as error:
        isolated.start(assign=["plan=alpha"])

    assert code == 2
    assert output["status"] == "error"
    assert output["stage"] == error.value.stage
    assert output["next"] is None
    assert isolated.gh.calls == []
    assert not (isolated.parent / "reviews").exists()


def test_check_options_and_start_reject_inspect_fallback_outside_prepare_support(
    loop: Any, isolated: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """prepare 非対応の inspect fallback は、run 作成・GitHub より前に start と同じ検査で拒否する。

    prepare 対応集合を狭めて非対応の担当を作る（現在の runtime 一覧は写さない）。
    """
    monkeypatch.setattr(
        loop.run_roles.review_entry,
        "PREPARE_RUNTIMES",
        tuple(r for r in loop.run_roles.review_entry.PREPARE_RUNTIMES if r != "claude-code"),
    )
    template = isolated.root / "prepare-template.toml"
    template.write_text(
        isolated.template.read_text(encoding="utf-8").replace(
            '[workflows.review.assignments.inspect]\nagents = ["alpha", "beta"]',
            '[workflows.review.assignments.inspect]\nagents = ["alpha"]\nfallback = ["beta"]',
        ),
        encoding="utf-8",
    )
    code, output = check_options(loop, capsys, "--template", str(template))
    with pytest.raises(loop.LoopError) as error:
        isolated.start(template=template)

    assert code == 2
    assert output["status"] == "error"
    assert output["stage"] == error.value.stage
    assert output["next"] is None
    assert isolated.gh.calls == []
    assert not (isolated.parent / "reviews").exists()
