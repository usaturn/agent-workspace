"""公開先の branch を削除に変える入力を拒否する。"""

import subprocess
import sys
from pathlib import Path

import pytest

from tools.test_support.repos import create_workspace

SCRIPT = Path(__file__).resolve().parents[1] / "push_verified_sha.py"


def test_null_sha_cannot_delete_an_existing_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = create_workspace(tmp_path, projects=())
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    branch = "fix/keep-existing"
    ref = f"refs/heads/{branch}"
    remote = ["git", "-C", str(workspace.origin)]
    original = subprocess.check_output([*remote, "rev-parse", "refs/heads/main"], text=True).strip()
    subprocess.run([*remote, "update-ref", ref, original], check=True)

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--checkout", str(workspace.root), "--sha", "0" * 40, "--branch", branch],
        check=False,
        capture_output=True,
        text=True,
    )

    observed = subprocess.run([*remote, "rev-parse", "--verify", ref], check=False, capture_output=True, text=True)
    assert observed.returncode == 0 and observed.stdout.strip() == original
    assert result.returncode != 0
