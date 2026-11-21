import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.test_support.repos import create_workspace

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "create_repo.py"
SPEC = importlib.util.spec_from_file_location("create_repo", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
create_repo = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = create_repo
SPEC.loader.exec_module(create_repo)


class FakeGh:
    """ローカルで API の呼び出しとリポジトリの状態を記録する。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.responses: dict[tuple[str, str], tuple[int, dict[str, object]]] = {}
        self.repo: dict[str, object] | None = None
        self.actions_enabled = True

    def __call__(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        self.calls.append(tuple(args))
        assert args[0] == "api"
        method = next((args[i + 1] for i, arg in enumerate(args) if arg in {"--method", "-X"}), "GET")
        path = next(
            path for arg in args if (path := arg.lstrip("/")) in {"user", "user/repos"} or path.startswith("repos/")
        )
        override = self.responses.get((method, path))
        if override is None:
            body: dict[str, object] = json.loads(input_text) if input_text is not None else {}
            status, payload = self.respond(method, path, body)
        else:
            status, payload = override
        return subprocess.CompletedProcess(
            args, int(status >= 400), json.dumps(payload), f"gh: HTTP {status}" if status >= 400 else ""
        )

    def respond(self, method: str, path: str, body: dict[str, object]) -> tuple[int, dict[str, object]]:
        if method == "GET" and path == "user":
            return 200, {"login": "usaturn"}
        if method == "POST" and path == "user/repos":
            slug = f"usaturn/{body['name']}"
            self.repo = {
                "id": 123,
                "owner": {"login": "usaturn"},
                "full_name": slug,
                "name": body["name"],
                "private": body["private"],
                "description": body["description"],
                "html_url": f"https://github.com/{slug}",
                "created_at": "2026-11-21T00:00:00Z",
            }
            return 201, self.repo
        if self.repo is not None:
            repo_path = f"repos/{self.repo['full_name']}"
            if path == repo_path:
                if method == "PATCH":
                    self.repo["description"] = body["description"]
                if method in {"GET", "PATCH"}:
                    return 200, self.repo
            if path == f"{repo_path}/actions/permissions":
                if method == "PUT":
                    self.actions_enabled = bool(body["enabled"])
                    return 204, {}
                if method == "GET":
                    return 200, {"enabled": self.actions_enabled}
        if method == "GET" and path.startswith("repos/"):
            return 404, {"message": "Not Found"}
        raise AssertionError(f"予期しない API 呼び出し: {method} {path}")


def work_dir(tmp_path: Path) -> Path:
    path = tmp_path / "work"
    path.mkdir()
    return path


def bare_remote(tmp_path: Path) -> Path:
    path = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--quiet", "--bare", str(path)], check=True)
    return path


def workspace(tmp_path: Path) -> Path:
    return create_workspace(tmp_path / "workspace", projects=()).root


def test_other_owner_never_calls_the_create_api(tmp_path: Path) -> None:
    gh = FakeGh()
    code, out = create_repo.execute(
        ["--name", "example-org/new-repo", "--visibility", "private", "--work-dir", str(work_dir(tmp_path))],
        gh=gh,
        push_url=str(bare_remote(tmp_path)),
        workspace_root=workspace(tmp_path),
    )
    assert code == 2 and out["status"] == "rejected"
    assert [call for call in gh.calls if "POST" in call] == []
