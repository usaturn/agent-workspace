"""check-options が、start と同じ検査を PR・ロック・run・GitHub に触れずに行うことを確かめる（#678）。

issue-to-pr は worktree を作る前に check-options を呼び、何時間も実装した後で start が拒否する事態を避ける。
"""

from __future__ import annotations

import json
from pathlib import Path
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
    code, output = check_options(
        loop,
        capsys,
        "--controller-runtime",
        "claude-code",
        "--assign",
        "plan=alpha",
        "--template",
        str(isolated.template),
    )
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
    code, output = check_options(loop, capsys, "--controller-runtime", "claude-code", "--template", str(template))
    with pytest.raises(loop.LoopError) as error:
        isolated.start(template=template)

    assert code == 2
    assert output["status"] == "error"
    assert output["stage"] == error.value.stage
    assert output["next"] is None
    assert isolated.gh.calls == []
    assert not (isolated.parent / "reviews").exists()


def start_controller(loop: Any, isolated: Any, kit: Any, runtime: str, **model: str) -> dict[str, Any]:
    """conftest の start と同じ隔離で、司令塔の runtime（とモデル）だけを変えて start を呼ぶ。"""
    started: dict[str, Any] = loop.start(
        f"#{kit.number}",
        controller_runtime=runtime,
        github=isolated.github,
        parent_root=isolated.parent,
        tool_root=isolated.parent,
        pin_review_tools=False,
        template=isolated.template,
        **model,
    )
    isolated.run_dirs.append(Path(started["run_dir"]))
    return started


def test_check_options_and_start_reject_an_unregistered_controller_before_creating_a_run(
    loop: Any, isolated: Any, kit: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """登録の検査が実行されないと、未登録の司令塔は PR の作成後まで進んでから止まる（取り消せない操作の後）。

    名前の形式は正しいので、形式の検査だけでは止まらない。
    """
    runtime = "unregistered-controller"
    assert loop.records.is_known_runtime(runtime)

    with pytest.raises(loop.LoopError) as error:
        start_controller(loop, isolated, kit, runtime, controller_model="test-planner")
    code, output = check_options(loop, capsys, "--controller-runtime", runtime, "--template", str(isolated.template))

    assert error.value.code == 2
    assert code == 2
    assert output["status"] == "error"
    assert output["stage"] == error.value.stage
    assert output["next"] is None
    assert isolated.gh.calls == []
    assert not (isolated.review_dir / "loop" / "lock.json").exists()
    assert list((isolated.parent / "reviews").glob("**/run.json")) == []


def test_an_agy_controller_without_a_model_is_recorded_as_unobserved(
    loop: Any, isolated: Any, kit: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """モデルを省いた agy の司令塔は、既定の self の自己レビューのまま開始でき、未観測として記録される。

    check-options と start が別の値を返したり、申告していない値を申告値として保存したりすると、
    記録キーが黙って食い違う。
    """
    code, output = check_options(loop, capsys, "--controller-runtime", "agy", "--template", str(isolated.template))
    started = start_controller(loop, isolated, kit, "agy")
    saved = json.loads((Path(started["run_dir"]) / "run.json").read_text(encoding="utf-8"))["controller"]
    unobserved = loop.controller_runtimes.unobserved_model("agy")

    assert code == 0
    assert output["controller"] == {"runtime": "agy", "model": unobserved, "model_source": "unobserved"}
    assert saved == {"runtime": "agy", "model": unobserved, "model_source": "unobserved"}
