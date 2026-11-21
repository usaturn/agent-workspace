"""prepare（登録したプロジェクトの clone と setup）を、一時ディレクトリとローカルの bare remote で確かめる。

clone の URL は GitHub のまま、一時の GIT_CONFIG_GLOBAL の insteadOf でローカルの bare remote へ向ける。
"""

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.test_support.registry import write_registry
from tools.workspace import load_registry
from tools.workspace.cli import main
from tools.workspace.prepare import prepare_projects

REPO_ROOT = Path(__file__).resolve().parents[3]


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", str(cwd), *args],
        check=check,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@dataclass(frozen=True)
class Env:
    root: Path
    registry: Path
    log: Path
    remotes: dict[str, Path]


def _remote(base: Path, name: str) -> Path:
    src = base / f"{name}-src"
    _git(base, "init", "-q", "-b", "main", str(src))
    (src / "README.md").write_text(f"# {name}\n", encoding="utf-8")
    _git(src, "add", "README.md")
    _git(src, "commit", "-qm", "init")
    bare = base / f"{name}.git"
    _git(base, "clone", "-q", "--bare", str(src), str(bare))
    return bare


def _record(log: Path, label: str) -> list[str]:
    """setup の argv。呼ばれた順に「ラベル cwd」を log に追記する。"""
    return ["sh", "-c", f'printf "%s %s\\n" "$1" "$PWD" >> {log}', "setup", label]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Env:
    remotes = {name: _remote(tmp_path, name) for name in ("alpha", "beta")}
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "".join(
            f'[url "{bare.as_uri()}"]\n\tinsteadOf = https://github.com/usaturn/{name}.git\n'
            for name, bare in remotes.items()
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = tmp_path / "ws"
    _git(tmp_path, "init", "-q", "-b", "main", str(root))
    _git(root, "commit", "-q", "--allow-empty", "-m", "init")
    log = tmp_path / "setup.log"
    registry = write_registry(
        root / "projects.toml",
        workspace_repo="usaturn/ws",
        projects={
            "alpha": {
                "repo": "usaturn/alpha",
                "verify": "./v.sh",
                "setup": [_record(log, "alpha-1"), _record(log, "alpha-2")],
            },
            "beta": {"repo": "usaturn/beta", "verify": "./v.sh", "setup": [_record(log, "beta")]},
        },
    )
    return Env(root.resolve(), registry, log, remotes)


def _states(env: Env, names: list[str] | None = None) -> dict[str, str]:
    outcomes = prepare_projects(load_registry(env.registry), names, log=lambda _: None)
    return {outcome.name: outcome.state for outcome in outcomes}


def _setup_calls(env: Env) -> list[str]:
    return env.log.read_text(encoding="utf-8").splitlines() if env.log.exists() else []


def test_missing_clone_is_cloned_detached_and_set_up_in_the_clone(env: Env) -> None:
    _states(env)
    clone = env.root / "projects" / "alpha"
    assert _git(clone, "symbolic-ref", "-q", "--short", "HEAD", check=False) == ""  # detached HEAD
    assert _git(clone, "for-each-ref", "refs/heads") == ""  # local の branch が無い
    assert _setup_calls(env) == [f"alpha-1 {clone}", f"alpha-2 {clone}", f"beta {env.root / 'projects' / 'beta'}"]


def test_origin_mismatch_is_left_alone_without_setup(env: Env) -> None:
    clone = env.root / "projects" / "alpha"
    _git(env.root, "clone", "-q", str(env.remotes["beta"]), str(clone))
    _states(env, ["alpha"])
    assert _git(clone, "config", "--get", "remote.origin.url") == str(env.remotes["beta"])
    assert _setup_calls(env) == []


def test_uncommitted_changes_are_left_alone_without_setup(env: Env) -> None:
    _states(env, ["alpha"])
    env.log.unlink()
    note = env.root / "projects/alpha/local-note.txt"
    note.write_text("keep\n", encoding="utf-8")
    _states(env, ["alpha"])
    assert note.read_text(encoding="utf-8") == "keep\n"
    assert _setup_calls(env) == []


def test_non_checkout_directory_is_left_alone(env: Env) -> None:
    stray = env.root / "projects" / "alpha"
    stray.mkdir(parents=True)
    (stray / "file.txt").write_text("x\n", encoding="utf-8")
    _states(env, ["alpha"])
    assert sorted(path.name for path in stray.iterdir()) == ["file.txt"]


def test_cli_fails_when_a_setup_fails(env: Env) -> None:
    text = env.registry.read_text(encoding="utf-8").replace('"beta"]]', '"beta"], ["false"]]', 1)
    env.registry.write_text(text, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "tools.workspace", "--registry", str(env.registry), "prepare"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0


def test_setup_runs_outside_the_devenv_venv(env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """uv run --project tools/devenv から起動しても、setup はその venv の外として動く。"""
    venv = tmp_path / "devenv-venv"
    (venv / "bin").mkdir(parents=True)
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))
    monkeypatch.setenv("PATH", f"{venv / 'bin'}{os.pathsep}{os.environ['PATH']}")
    probe = ["sh", "-c", f'printf "%s|%s\\n" "${{VIRTUAL_ENV:-unset}}" "$PATH" >> {env.log}']
    write_registry(
        env.registry,
        workspace_repo="usaturn/ws",
        projects={"alpha": {"repo": "usaturn/alpha", "verify": "./v.sh", "setup": [probe]}},
    )
    assert _states(env) == {"alpha": "cloned"}
    virtual_env, path = _setup_calls(env)[0].split("|", 1)
    assert virtual_env == "unset"
    assert str(venv / "bin") not in path.split(os.pathsep)


def test_upstream_remote_pointing_elsewhere_is_not_rewritten_or_fetched(env: Env) -> None:
    """remote.upstream.url が複数あり、fetch に使われる先頭が宣言と違う clone では、何も取得せず失敗にする。"""
    write_registry(
        env.registry,
        workspace_repo="usaturn/ws",
        projects={
            "alpha": {
                "repo": "usaturn/alpha",
                "upstream": "upstream-owner/alpha",
                "verify": "./v.sh",
                "setup": [_record(env.log, "alpha")],
            }
        },
    )
    clone = env.root / "projects" / "alpha"
    _git(env.root, "clone", "-q", "https://github.com/usaturn/alpha.git", str(clone))
    # git config --get は最後の値（宣言どおり）を返すが、fetch は先頭の値（別のリポジトリ）を使う
    urls = ["https://github.com/usaturn/beta.git", "https://github.com/upstream-owner/alpha.git"]
    _git(clone, "remote", "add", "upstream", urls[0])
    _git(clone, "config", "--add", "remote.upstream.url", urls[1])

    assert main(["--registry", str(env.registry), "prepare", "alpha"]) != 0
    assert _git(clone, "config", "--get-all", "remote.upstream.url").splitlines() == urls
    assert _git(clone, "for-each-ref", "refs/remotes/upstream") == ""
    assert _setup_calls(env) == []


def test_prepare_without_names_leaves_on_demand_project_uncloned(env: Env) -> None:
    write_registry(
        env.registry,
        workspace_repo="usaturn/ws",
        projects={
            "alpha": {"repo": "usaturn/alpha", "verify": "./v.sh"},
            "beta": {"repo": "usaturn/beta", "verify": "./v.sh", "auto_prepare": False},
        },
    )
    assert main(["--registry", str(env.registry), "prepare"]) == 0
    assert (env.root / "projects" / "alpha" / ".git").exists()  # 対照: 既定の登録は clone される
    assert not (env.root / "projects" / "beta").exists()
