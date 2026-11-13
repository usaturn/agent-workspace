"""一時 HOME・ローカル repository と agy fake の実プロセス検証。"""

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.agent_runner.models import Agent, Assignment, Attempt, Config, Role, Workflow
from tools.agent_runner.runner import run_workflow
from tools.test_support.agy import write_agy_cli
from tools.test_support.repos import create_workspace


@dataclass
class AgyRun:
    config: Config
    repository: Path
    directory: Path
    home: Path
    cli: Path

    def scenario(self, name: str = "success", **values: object) -> None:
        self.cli.with_name("scenario.json").write_text(json.dumps({"scenario": name, **values}), encoding="utf-8")

    def run(self, prompt: str = "依頼", *, environment: dict[str, str] | None = None) -> Attempt:
        batch = run_workflow(
            self.config,
            "audit",
            prompt,
            self.repository,
            output_dir=self.directory / "artifacts",
            environment={"HOME": str(self.home), **(environment or {})},
        )
        return batch.results[0].attempts[0]


@pytest.fixture
def agy_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AgyRun:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    workspace = create_workspace(tmp_path / "repository", projects=())
    cli = write_agy_cli(tmp_path / "cli")
    config = Config(
        agents={
            "agy-test": Agent(
                runtime="agy", command=[sys.executable, str(cli)], model="test-observed-model", env=["HOME", "PATH"]
            )
        },
        roles={"inspect": Role(writes=False, deadline_seconds=30.0, result_shape="json")},
        workflows={"audit": Workflow(assignments={"inspect": Assignment(agents=["agy-test"])})},
    )
    return AgyRun(config, workspace.root, tmp_path, home, cli)
