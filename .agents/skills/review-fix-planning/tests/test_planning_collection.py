"""review-fix-planning の投稿の後に、判断の記録が仮想記録として残ることを確かめる（shim 経由の subprocess）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from tools.review_eval.store import Store
from tools.test_support.review_eval import write_collection_config, write_projects_toml

pytest_plugins = ("tools.test_support.plugin",)
pytestmark = pytest.mark.usefixtures("outside_runner")

UPSERT_TESTS = Path(__file__).with_name("test_upsert_pr_comment.py")


def _upsert_tests() -> Any:
    spec = importlib.util.spec_from_file_location("planning_collection_upsert_tests", UPSERT_TESTS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_round_record_is_kept_after_upsert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    helpers = _upsert_tests()
    workspace = tmp_path / "workspace"
    write_projects_toml(workspace, [helpers.REPO])
    store = Store.init(tmp_path / "store")
    config = write_collection_config(
        tmp_path / "review-eval.toml", store=store.root, workspace_root=workspace, repos=[helpers.REPO]
    )
    monkeypatch.setenv("REVIEW_EVAL_CONFIG", str(config))
    gh = helpers.FakeGh(pr_view=helpers.pr_view(), comments=[])
    monkeypatch.setattr(helpers.mod, "GhRunner", lambda: gh)
    record_file = tmp_path / "round.json"
    record_file.write_text(json.dumps(helpers.awaiting_record(), ensure_ascii=False, indent=2), encoding="utf-8")
    body_file = tmp_path / "body.md"
    body_file.write_text(helpers.BODY, encoding="utf-8")

    code = helpers.mod.main(
        [
            *("--pr", str(helpers.PR), "--repo", helpers.REPO, "--model-name", helpers.MODEL),
            *("--body-file", str(body_file), "--records-file", str(record_file)),
        ]
    )

    assert code == 0
    assert json.loads(capsys.readouterr().out)["action"] == "created"
    (observation,) = [
        o for o in store.observations(helpers.REPO, helpers.PR) if o.path == "@pr-comment/round-1/record.json"
    ]
    assert store.read_blob(observation.sha256) == record_file.read_bytes()
