"""--merge の PR マージまでの統合テスト（#1099）。

実 Git の一時リポジトリ（ローカルの bare を origin にする）で、偽の担当の実行中に main worktree と
feature worktree へ外部の変更を加え、accept の隔離 → isolate の採用した SHA の push → finalize の
マージ確認まで通す。push・マージした内容に外部の変更が入らず、外部の変更が元の worktree と ref に
残ることを確かめる。GitHub への書込みは fake gh だけで行う（本物の push・マージはしない）。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.test_support.registry import write_registry

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当（PROGRAM）だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す
pytestmark = pytest.mark.usefixtures("outside_runner")

SKILLS = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# 偽の担当と runner の設定（FakeAdapter・PROGRAM・Fixture.config）、GitHub のテストダブル（FakeGh・record・checks）は
# 既存のテストモジュールをパスから読んで使う（写さない）
run_tests: Any = _load("issue_merge_run_tests", Path(__file__).with_name("test_implement_task_run.py"))
finalize_tests: Any = _load(
    "issue_merge_finalize_tests", SKILLS / "review-fix-planning" / "tests" / "test_finalize.py"
)
finalize_mod: Any = _load("issue_merge_finalize", SKILLS / "review-fix-planning" / "scripts" / "finalize.py")
mod: Any = run_tests.mod  # implement_task.py（run_tests が読み込んだもの）

BRANCH = "feature"


def test_external_changes_do_not_reach_the_merged_pr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git = run_tests.git
    fx = run_tests.Fixture(tmp_path, "feat ure-é")
    # ローカルの bare を origin にする
    bare = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(fx.main, "remote", "add", "origin", str(bare))
    git(fx.main, "push", "-q", "origin", "main")
    git(fx.main, "remote", "set-head", "origin", "main")
    # IMPLEMENT_SESSION に見立てたディレクトリ。plan.json の base は最初の revision、RUN_DIR はその直下
    session = tmp_path / "agents" / "issue-1099-implement.session"
    session.mkdir(parents=True)
    spec, plan = tmp_path / "spec.md", tmp_path / "plan.md"
    spec.write_text("# Spec\n", encoding="utf-8")
    plan.write_text("# Plan\n", encoding="utf-8")
    (session / "plan.json").write_text(
        json.dumps(
            {
                "repository": "usaturn/agent-workspace",
                "issue": 1099,
                "worktree": str(fx.feature),
                "branch": BRANCH,
                "spec": str(spec),
                "plan": str(plan),
                "base": fx.revision,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    run_dir = session / "task-1-attempt-1"
    # 担当の実行中に、main worktree へ未追跡ファイル・追跡ファイルの編集・commit を、
    # feature worktree へ B への外部の commit と未 commit の変更を加える
    agent = fx.scenario(
        "a",
        run_tests.done(),
        steps=[
            run_tests.WRITE_A,
            run_tests.COMMIT,
            {"kind": "outside", "path": str(fx.main / "stray.json")},
            {"kind": "outside", "path": str(fx.main / "docs/x.md")},
            {"kind": "git", "args": ["-C", str(fx.main), "add", "-A"]},
            {"kind": "git", "args": ["-C", str(fx.main), "commit", "-qm", "external main"]},
            {"kind": "outside", "path": str(fx.feature / "external.txt")},
            {"kind": "git", "args": ["-C", str(fx.feature), "add", "external.txt"]},
            {"kind": "git", "args": ["-C", str(fx.feature), "commit", "-qm", "external"]},
            {"kind": "outside", "path": str(fx.feature / "docs/x.md")},
            {"kind": "outside", "path": str(fx.feature / "uncommitted.txt")},
        ],
    )

    summary = mod.run(fx.config(agent), fx.request(branch=BRANCH), run_dir, adapter_loader=run_tests.FakeAdapter())

    assert summary["verdict"] == "importable"
    external_tip = git(fx.feature, "rev-parse", "HEAD")

    accepted = mod.accept(run_dir)
    assert accepted["isolation"]["isolated"] is True
    mod.cleanup(run_dir)

    # 採用した SHA は accepted の記録の連鎖の先端。隔離した worktree でずれ無く続く
    code = mod.main(["isolate", "--implement-session", str(session), "--git-root", str(fx.main)])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    adopted = payload["adopted"]
    assert adopted == accepted["commit"]
    assert payload["isolated"] is False
    assert payload["worktree"] == accepted["worktree"]
    git(Path(payload["worktree"]), "push", "-q", "origin", f"{adopted}:refs/heads/{BRANCH}")

    # PR の HEAD を push した SHA にして finalize を呼ぶ（GitHub は fake gh だけ）
    registry_root = tmp_path / "registry"
    registry_root.mkdir()
    git(registry_root, "init", "-q", "-b", "main")
    registry_path = write_registry(registry_root / "projects.toml", workspace_repo=finalize_tests.REPO)
    value, evidence = finalize_tests.record(), finalize_tests.checks()
    value["reviewed_head"] = adopted
    value["seats"][0]["file_head"] = adopted[:12]
    evidence["head"] = adopted
    gh = finalize_tests.FakeGh()
    gh.view["headRefOid"] = adopted

    result = finalize_mod.finalize(
        value, "検証済み。追加修正なし。最終化を開始。", evidence, runner=gh, registry_path=registry_path
    )

    assert result["merged"] is True
    assert result["outcome"] == "no_fix_needed"
    # マージした branch の内容は Task の変更だけ。
    # main の変更・feature の外部の未 commit の変更・外部の commit は入らない
    assert git(bare, "diff", "--name-only", fx.revision, f"refs/heads/{BRANCH}").splitlines() == ["src/a.py"]
    # 外部の未 commit の変更は元の feature worktree に残り、外部の commit は保全の ref に残る
    assert (fx.feature / "docs/x.md").read_text(encoding="utf-8") == "outside\n"
    assert (fx.feature / "uncommitted.txt").read_text(encoding="utf-8") == "outside\n"
    refs = run_tests.external_refs(fx.main)
    assert any(ref.endswith("/branch") and commit == external_tip for ref, commit in refs.items())
