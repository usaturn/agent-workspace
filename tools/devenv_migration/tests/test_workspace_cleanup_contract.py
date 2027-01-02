"""定期 cleanup が保護対象を残し、保存済み・停止確認済み未着手の helper session を reaper に渡すことを検証する。

- pr-review-* directory は経過日数・名前だけで削除しない。helper が保存済み、または停止確認済みで
  未着手の失敗 session と検証した場合のみ削除する。
- 追加ファイル、dirty/ignored worktree、loose pr-review-* file は残す（未保存の session は pr-review の
  `test_cleanup_refuses_before_save` が、削除の直前の検査で確かめる）。
- review-fix-planning.* は、使用中・作成から日が浅い・dirty または判定不能な worktree を含むものを残し、
  それ以外を worktree の登録の解除とともに消す。
- その中の一時 clone は、そこにしか無い commit があれば worktree ごと残し、無ければディレクトリごと消す。
- 動作中の Claude Code が使う中間出力は、待機が何日続いても残し、終了したセッションの分だけを消す。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tools.agent_runner.models import Attempt, Request
from tools.test_support.repos import SubmoduleState, create_owned_worktree, create_parent_repo, create_workspace

pytest_plugins = ("tools.test_support.plugin",)

pytestmark = pytest.mark.usefixtures("outside_codex")

ROOT = Path(__file__).resolve().parents[3]
CLEANUP_SCRIPT = ROOT / ".devcontainer/cleanup-workspace.bash"
HELPER_SCRIPT = ROOT / ".agents/skills/pr-review/scripts/pr_review_workspace.py"
HELPER_SPEC = importlib.util.spec_from_file_location("pr_review_workspace", HELPER_SCRIPT)
assert HELPER_SPEC is not None and HELPER_SPEC.loader is not None
pr_review_workspace = importlib.util.module_from_spec(HELPER_SPEC)
HELPER_SPEC.loader.exec_module(pr_review_workspace)
review_run = pr_review_workspace._load_script("cleanup_review_run", HELPER_SCRIPT.with_name("review_run.py"))


@pytest.fixture(autouse=True)
def _without_git_auto_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    """git の自動メンテナンスを止める。

    commit と fetch が裏で始めるメンテナンスは、コマンドが終わった後も .git の中を書き換える。
    _make_old の途中でファイルが消えたり、古くした後に新しい書き込みが増えたりする。
    """
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")


def _make_old(path: Path, days: float = 2) -> None:
    """path と中のすべてのエントリの更新日時を古くする（symlink はリンク自身）。"""
    old = time.time() - days * 24 * 60 * 60
    for entry in [*path.rglob("*"), path]:
        os.utime(entry, (old, old), follow_symlinks=False)


def _run_cleanup(env_overrides: Mapping[str, str | None], *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for name, value in env_overrides.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return subprocess.run(
        ["bash", str(CLEANUP_SCRIPT), *args],
        env=env,
        check=False,
        text=True,
        capture_output=True,
    )


@pytest.fixture
def isolated_root(tmp_path: Path) -> Path:
    root = tmp_path / "tmp-root"
    root.mkdir()
    return root


def _env_for(root: Path, yarn_cache: Path, min_age_days: int = 1) -> dict[str, str]:
    return {
        "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(root),
        "AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR": str(yarn_cache),
        "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": str(min_age_days),
    }


def _init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("hello\n")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=path, check=True)


def _create_helper_session(isolated_root: Path, tmp_path: Path) -> tuple[Path, Path, Path]:
    repo = tmp_path / "helper-main-repo"
    _init_repo(repo)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, text=True, capture_output=True
    ).stdout.strip()
    created = pr_review_workspace.create(
        argparse.Namespace(
            repo=str(repo),
            pr_number=999,
            commit=commit,
            head_branch="feature/periodic-cleanup",
            model_name="test-model",
            temp_root=str(isolated_root),
        )
    )
    session_dir = Path(created["state_file"]).parent
    state_file = Path(created["state_file"])
    Path(created["draft"]).write_text("saved review draft\n", encoding="utf-8")
    pr_review_workspace.save(argparse.Namespace(state=str(state_file)))
    _make_old(session_dir)
    return repo, session_dir, state_file


@pytest.fixture
def failed_session(
    isolated_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, dict[str, Any]]:
    workspace = create_workspace(tmp_path / "failed-workspace", projects=())
    repo = workspace.root
    (repo / ".git/info/exclude").write_text("/reviews/\n", encoding="utf-8")
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, text=True, capture_output=True
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(repo), "push", "origin", "HEAD:refs/pull/999/head"], check=True, capture_output=True
    )
    target = review_run.workspace.load_review_target()

    def live_pr(repository: str, number: int, *, runner: Any = None) -> Any:
        return target.PullRequest(
            repository,
            number,
            f"https://github.com/{repository}/pull/{number}",
            "feature/failed-cleanup",
            head,
            repository,
            "main",
            "closed",
            f"https://github.com/{repository}.git",
        )

    monkeypatch.setattr(target, "fetch_pull_request", live_pr)
    monkeypatch.setattr(target, "default_parent_root", lambda: repo)
    request = Request(
        run_id="cleanup-run",
        request_id="cleanup-request",
        agent_id="cleanup-reviewer",
        role="inspect",
        work_dir=Path.cwd(),
        prompt="review",
        deadline_seconds=600.0,
        result_shape="json",
    )
    request_path = tmp_path / "request.json"
    request_path.write_text(request.model_dump_json(), encoding="utf-8")
    comments = tmp_path / "comments.json"
    comments.write_text("[]", encoding="utf-8")
    result = review_run.prepare(
        review_run.parser().parse_args(
            [
                "prepare",
                "--pr",
                "999",
                "--runtime",
                "claude-code",
                "--model-name",
                "test-model",
                "--request",
                str(request_path),
                "--source-root",
                str(repo),
                "--records-comments",
                str(comments),
                "--temp-root",
                str(isolated_root),
            ]
        )
    )
    assert result["status"] == "prepared", result.get("reason")
    attempt = Attempt(
        agent_id=request.agent_id,
        state="awaiting_authentication",
        exit_code=0,
        elapsed_seconds=1.0,
        stop_confirmed=True,
    )

    def observed_runner(document: dict[str, Any]) -> dict[str, Any]:
        return {**document, "runner": review_run.record.runner_block(attempt)}

    review_run.record.update(repo, Path(result["run_record"]), observed_runner)
    _make_old(Path(result["state_file"]).parent)
    return repo, result


def _registered_worktrees(main_repo: Path) -> list[str]:
    completed = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        cwd=main_repo,
        check=True,
        text=True,
        capture_output=True,
    )
    return [line.removeprefix("worktree ") for line in completed.stdout.splitlines() if line.startswith("worktree ")]


def _init_submodule_in_worktree(worktree: Path) -> None:
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "submodule", "update", "--init", "--quiet"],
        cwd=worktree,
        check=True,
    )


def _old_review_fix_planning_worktree(
    isolated_root: Path, tmp_path: Path, name: str, *, submodule: bool = False
) -> tuple[Path, Path, Path]:
    """古い review-fix-planning.<name> の中に、登録済みのクリーンな worktree を作る。"""
    if submodule:
        main_repo = create_parent_repo(tmp_path / f"main-{name}", submodule_state=SubmoduleState.PINNED).root
    else:
        main_repo = tmp_path / f"main-{name}"
        _init_repo(main_repo)
    rfp_dir = isolated_root / f"review-fix-planning.{name}"
    worktree = create_owned_worktree(main_repo, rfp_dir)
    if submodule:
        _init_submodule_in_worktree(worktree)
    _make_old(worktree)
    _make_old(rfp_dir)
    return main_repo, rfp_dir, worktree


def test_installed_cleanup_launcher_reaps_saved_session_and_protects_unknown_files(
    isolated_root: Path, tmp_path: Path
) -> None:
    repo, session_dir, state_file = _create_helper_session(isolated_root, tmp_path)
    unknown_dir = isolated_root / "pr-review-999-session"
    unknown_dir.mkdir()
    unknown_file = unknown_dir / "unique-user-content.txt"
    unknown_file.write_text("keep this directory\n", encoding="utf-8")
    _make_old(unknown_dir)
    loose_file = isolated_root / "pr-review-999-session.env"
    loose_file.write_text("unique loose content\n", encoding="utf-8")
    _make_old(loose_file)

    home = tmp_path / "home-without-agents"
    launcher_dir = home / "bin"
    launcher_dir.mkdir(parents=True)
    launcher = launcher_dir / "cleanup-workspace.bash"
    launcher.symlink_to(CLEANUP_SCRIPT.resolve())
    assert launcher.is_symlink()
    assert launcher.resolve() == CLEANUP_SCRIPT.resolve()
    assert not (home / ".agents").exists()

    env = os.environ.copy()
    env.update(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
    env["HOME"] = str(home)
    dry = subprocess.run(
        [str(launcher)],
        env={**env, "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1"},
        check=False,
        text=True,
        capture_output=True,
        cwd=tmp_path,
    )

    assert dry.returncode == 0, dry.stderr
    assert session_dir.exists()
    assert state_file.exists()
    assert unknown_file.read_text(encoding="utf-8") == "keep this directory\n"
    assert loose_file.read_text(encoding="utf-8") == "unique loose content\n"

    live = subprocess.run(
        [str(launcher)],
        env=env,
        check=False,
        text=True,
        capture_output=True,
        cwd=tmp_path,
    )

    assert live.returncode == 0, live.stderr
    assert not session_dir.exists()
    assert not state_file.exists()
    assert unknown_file.read_text(encoding="utf-8") == "keep this directory\n"
    assert loose_file.read_text(encoding="utf-8") == "unique loose content\n"
    assert _registered_worktrees(repo) == [str(repo)]


def test_retires_stopped_pristine_failed_session_after_dry_run(
    failed_session: tuple[Path, dict[str, Any]], isolated_root: Path, tmp_path: Path
) -> None:
    # Omitting allow-failed at either helper call silently leaves the eligible session behind.
    repo, session = failed_session
    session_dir = Path(session["state_file"]).parent
    record = Path(session["run_record"])
    before = record.read_bytes()
    env = _env_for(isolated_root, tmp_path / "no-yarn-cache")

    dry = _run_cleanup({**env, "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1"})

    assert dry.returncode == 0, dry.stderr
    assert str(session_dir) in dry.stdout and "dry-run:" in dry.stdout
    assert session_dir.exists()
    assert session["worktree"] in _registered_worktrees(repo)

    live = _run_cleanup(env)

    assert live.returncode == 0, live.stderr
    assert not session_dir.exists(), live.stdout + live.stderr
    assert _registered_worktrees(repo) == [str(repo)]
    assert record.read_bytes() == before
    assert not (repo / session["destination"]).exists()
    assert not subprocess.run(
        ["git", "-C", str(repo), "for-each-ref", "refs/pr-review/999"],
        check=True,
        text=True,
        capture_output=True,
    ).stdout


@pytest.mark.parametrize("protection", ["unknown-content", "unconfirmed-stop"])
def test_keeps_failed_session_when_helper_refuses(
    failed_session: tuple[Path, dict[str, Any]], isolated_root: Path, tmp_path: Path, protection: str
) -> None:
    # A generic WT fallback or fabricated operator confirmation would destroy protected state.
    repo, session = failed_session
    session_dir = Path(session["state_file"]).parent
    retained = session_dir / "review-backup" / "unfinished-notes.txt"
    if protection == "unknown-content":
        retained.write_text("unfinished investigation\n", encoding="utf-8")
    else:
        record = Path(session["run_record"])
        document = json.loads(record.read_text(encoding="utf-8"))
        document["runner"]["attempt"]["stop_confirmed"] = False
        record.write_text(json.dumps(document), encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert str(session_dir) in result.stdout
    assert Path(session["state_file"]).exists()
    assert Path(session["findings_draft"]).exists()
    assert session["worktree"] in _registered_worktrees(repo)
    if protection == "unknown-content":
        assert retained.read_text(encoding="utf-8") == "unfinished investigation\n"


def test_keeps_saved_session_with_extra_file(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _ = _create_helper_session(isolated_root, tmp_path)
    extra = session_dir / "user-notes.txt"
    extra.write_text("unique note\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert extra.read_text(encoding="utf-8") == "unique note\n"


def test_keeps_helper_session_with_dirty_worktree(isolated_root: Path, tmp_path: Path) -> None:
    _, session_dir, _ = _create_helper_session(isolated_root, tmp_path)
    secret = session_dir / "worktree" / "untracked-secret.txt"
    secret.write_text("retain this\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert secret.read_text(encoding="utf-8") == "retain this\n"


def test_keeps_helper_session_with_ignored_worktree_file(isolated_root: Path, tmp_path: Path) -> None:
    repo, session_dir, _ = _create_helper_session(isolated_root, tmp_path)
    # 除外の出所は .gitignore だけではない。全体の除外ファイルで ignored にしたファイルも残す
    excludes = tmp_path / "git-excludes"
    excludes.write_text("ignored.log\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "config", "core.excludesFile", str(excludes)], check=True)
    ignored = session_dir / "worktree" / "ignored.log"
    ignored.write_text("retain ignored data\n", encoding="utf-8")
    _make_old(session_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert ignored.read_text(encoding="utf-8") == "retain ignored data\n"


def test_keeps_fresh_saved_pr_review_session(isolated_root: Path, tmp_path: Path) -> None:
    """保存済みで回収できる session でも、作成から日が浅ければ回収しない。"""
    _, session_dir, _ = _create_helper_session(isolated_root, tmp_path)
    now = time.time()
    os.utime(session_dir, (now, now))

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert session_dir.exists()


def test_keeps_directory_when_git_status_is_unverifiable(isolated_root: Path, tmp_path: Path) -> None:
    """status --porcelain が失敗する worktree は判定不能として残す（--force の前提）。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Status")
    (worktree / "secret.txt").write_text("uncommitted-secret\n")
    _make_old(rfp_dir)
    git_dir = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"],
        cwd=worktree,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    index = Path(git_dir) / "index"
    index.chmod(0o000)

    try:
        result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
    finally:
        index.chmod(0o644)

    assert result.returncode == 0, result.stderr
    assert (worktree / "secret.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_keeps_directory_with_uncommitted_changes_inside_submodule(isolated_root: Path, tmp_path: Path) -> None:
    """submodule 内の未追跡ファイルは親の porcelain で見え、親の worktree を --force で消さない。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "SubDty", submodule=True)
    (worktree / "public" / "secret.txt").write_text("dirty-in-submodule\n")
    _make_old(rfp_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert (worktree / "public" / "secret.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def test_keeps_directory_with_uncommitted_changes_in_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Dirty0")
    (worktree / "untracked.txt").write_text("dirty\n")
    _make_old(rfp_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert (worktree / "untracked.txt").exists()
    assert str(worktree) in _registered_worktrees(main_repo)


@pytest.mark.parametrize("kind", ["review-fix-planning", "pr-review"])
def test_skips_directory_currently_in_use_by_a_process(isolated_root: Path, tmp_path: Path, kind: str) -> None:
    if kind == "pr-review":
        # 保存済みで回収できる session。使用中でなければ回収される
        _, busy, _ = _create_helper_session(isolated_root, tmp_path)
        cwd = busy / "review-backup"
    else:
        busy = isolated_root / "review-fix-planning.InUse0"
        busy.mkdir()
        _make_old(busy)
        cwd = busy

    proc = subprocess.Popen(["sleep", "20"], cwd=cwd)
    try:
        time.sleep(0.3)
        result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))
        assert result.returncode == 0, result.stderr
        assert busy.exists()
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_keeps_fresh_review_fix_planning_directory(isolated_root: Path, tmp_path: Path) -> None:
    fresh = isolated_root / "review-fix-planning.Fresh0"
    fresh.mkdir()

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert fresh.exists()


def test_releases_registered_review_fix_planning_worktree(isolated_root: Path, tmp_path: Path) -> None:
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "Wt0001")
    assert str(worktree) in _registered_worktrees(main_repo)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not rfp_dir.exists()
    assert not worktree.exists()
    assert _registered_worktrees(main_repo) == [str(main_repo)]


def test_dry_run_does_not_remove_review_fix_planning_directory(isolated_root: Path, tmp_path: Path) -> None:
    """dry-run では、ディレクトリも中の登録済み worktree も消さない。"""
    main_repo, rfp_dir, worktree = _old_review_fix_planning_worktree(isolated_root, tmp_path, "DryRun")
    env = {**_env_for(isolated_root, tmp_path / "no-yarn-cache"), "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "1"}

    result = _run_cleanup(env)

    assert result.returncode == 0, result.stderr
    assert rfp_dir.exists()
    assert worktree.exists()
    assert str(worktree) in _registered_worktrees(main_repo)


def _temporary_clone(tmp_path: Path, debris: Path, name: str, *options: str) -> tuple[Path, Path]:
    """debris の中に一時 clone と、そこから作った linked worktree を並べる。"""
    source = tmp_path / f"source-{debris.name}"
    _init_repo(source)
    clone = debris / name
    subprocess.run(["git", "clone", "-q", *options, str(source), str(clone)], check=True)
    worktree = debris / "worktree"
    subprocess.run(["git", "-C", str(clone), "worktree", "add", "-q", "--detach", str(worktree), "HEAD"], check=True)
    return clone, worktree


def test_removes_temporary_clones_together_with_their_worktrees(isolated_root: Path, tmp_path: Path) -> None:
    fix, verify = (isolated_root / f"review-fix-planning.{name}" for name in ("Clone0", "Repo00"))
    _temporary_clone(tmp_path, fix, "clone")
    _temporary_clone(tmp_path, verify, "repo", "--no-checkout")
    _make_old(fix)
    _make_old(verify)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert not fix.exists(), result.stdout
    assert not verify.exists(), result.stdout


def test_keeps_temporary_clone_and_its_worktree_when_a_commit_exists_only_there(
    isolated_root: Path, tmp_path: Path
) -> None:
    debris = isolated_root / "review-fix-planning.Local0"
    clone, worktree = _temporary_clone(tmp_path, debris, "clone")
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "local"],
        cwd=worktree,
        check=True,
    )
    _make_old(debris)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert (worktree / "README.md").exists()
    assert set(_registered_worktrees(clone)) == {str(clone), str(worktree)}
    assert str(debris) in result.stdout


def test_keeps_directory_whose_contents_were_written_recently(isolated_root: Path, tmp_path: Path) -> None:
    debris = isolated_root / "review-fix-planning.Fresh1"
    note = debris / "logs" / "run.log"
    note.parent.mkdir(parents=True)
    _make_old(debris)
    note.write_text("still running\n", encoding="utf-8")
    old = time.time() - 2 * 24 * 60 * 60
    for entry in (note.parent, debris):
        os.utime(entry, (old, old))

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert note.read_text(encoding="utf-8") == "still running\n"


def test_keeps_directories_of_waiting_claude_code_and_removes_finished_ones(
    isolated_root: Path, tmp_path: Path
) -> None:
    """起動時のセッションの tasks を開いたまま /clear した待機中のプロセスを、仮の HOME と実行ファイルで作る。"""
    home = tmp_path / "home"
    root = isolated_root / f"claude-{os.getuid()}"
    first, current, finished = (str(uuid.UUID(int=number)) for number in (1, 2, 3))
    used = [root / "-work" / first, root / "-work" / current, root / "s" / "111"]
    done = [root / "-work" / finished, root / "s" / "222"]
    for directory in (*used, *done):
        (directory / "tasks").mkdir(parents=True)
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/bash\nexec 3< "$1"\necho ready\nread -r _\n', encoding="utf-8")
    fake.chmod(0o755)
    _make_old(root, days=30)

    environment = {name: value for name, value in os.environ.items() if name != "CLAUDE_CONFIG_DIR"}
    proc = subprocess.Popen(
        [str(fake), str(used[0] / "tasks")],
        cwd="/",
        env={**environment, "HOME": str(home)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdout.readline() == "ready\n"
        started = Path(f"/proc/{proc.pid}/stat").read_text(encoding="utf-8").rpartition(") ")[2].split()[19]
        now = int(time.time() * 1000)
        day = 24 * 60 * 60 * 1000
        sessions = home / ".claude" / "sessions"
        sessions.mkdir(parents=True)
        (sessions / f"{proc.pid}.json").write_text(
            json.dumps(
                {
                    "pid": proc.pid,
                    "sessionId": current,
                    "procStart": started,
                    "startedAt": now - 40 * day,
                    "sessionSince": now - 35 * day,
                }
            ),
            encoding="utf-8",
        )
        transcript = home / ".claude" / "projects" / "-work" / f"{current}.jsonl"
        transcript.parent.mkdir(parents=True)
        snapshot = {"scratchpadDirectory": str(used[2] / "scratchpad")}
        written = datetime.fromtimestamp((now - 34 * day) / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        transcript.write_text(
            json.dumps(
                {
                    "type": "attachment",
                    "timestamp": written,
                    "attachment": {"type": "environment", "snapshot": snapshot},
                }
            )
            + "\n",
            encoding="utf-8",
        )

        # 片付けは機械全体のプロセスを見るので、並行するほかのテストの仮の claude や、起動した直後で記録の
        # 無い実物の Claude Code と重なった回は何も消さない。何度実行してもよいので、消えるまで繰り返す。
        for _ in range(3):
            result = _run_cleanup(
                {**_env_for(isolated_root, tmp_path / "no-yarn-cache"), "HOME": str(home), "CLAUDE_CONFIG_DIR": None}
            )
            if not any(directory.exists() for directory in done):
                break
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    assert result.returncode == 0, result.stderr
    assert [directory for directory in used if not directory.exists()] == [], result.stdout
    assert [directory for directory in done if directory.exists()] == [], result.stdout


def test_ignores_hyphenated_review_fix_planning_names(isolated_root: Path, tmp_path: Path) -> None:
    hyphen_dir = isolated_root / "review-fix-planning-wt"
    hyphen_dir.mkdir()
    _make_old(hyphen_dir)

    result = _run_cleanup(_env_for(isolated_root, tmp_path / "no-yarn-cache"))

    assert result.returncode == 0, result.stderr
    assert hyphen_dir.exists()


def test_yarn_cache_cleanup_preserves_home_and_allows_valid_targets(isolated_root: Path, tmp_path: Path) -> None:
    sandbox = tmp_path / "yarn-sandbox"
    home = sandbox / "home\n" / "user"
    default_cache = home / ".cache" / "yarn"
    default_cache.mkdir(parents=True)
    (default_cache / "cache-entry").write_text("default cache\n", encoding="utf-8")
    user_marker = home / "user-marker.txt"
    user_marker.write_text("keep home\n", encoding="utf-8")
    parent_marker = sandbox / "parent-marker.txt"
    parent_marker.write_text("keep parent\n", encoding="utf-8")

    def cleanup_env(cache: str | None) -> dict[str, str | None]:
        return {
            "HOME": str(home),
            "AGENT_WORKSPACE_CLEANUP_TMP_ROOT": str(isolated_root),
            "AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS": "1",
            "AGENT_WORKSPACE_CLEANUP_DRY_RUN": "0",
            "AGENT_WORKSPACE_CLEANUP_YARN_CACHE_DIR": cache,
        }

    default = _run_cleanup(cleanup_env(None))
    assert default.returncode == 0, default.stderr
    assert not default_cache.exists()
    assert user_marker.read_text(encoding="utf-8") == "keep home\n"
    assert parent_marker.exists()

    override_cache = sandbox / "home-cache" / "yarn"
    override_cache.mkdir(parents=True)
    (override_cache / "cache-entry").write_text("override cache\n", encoding="utf-8")
    override = _run_cleanup(cleanup_env(str(override_cache)))
    assert override.returncode == 0, override.stderr
    assert not override_cache.exists()
    assert user_marker.read_text(encoding="utf-8") == "keep home\n"
    assert parent_marker.exists()

    redirect = tmp_path / "redirect"
    redirect.symlink_to(sandbox, target_is_directory=True)
    (sandbox / "alias").symlink_to("home\n", target_is_directory=True)
    dangerous_cache = f"{redirect}/alias/"
    dangerous = _run_cleanup(cleanup_env(dangerous_cache))
    assert dangerous.returncode != 0
    assert str(redirect / "alias") in dangerous.stderr
    assert sandbox.is_dir()
    assert home.is_dir()
    assert user_marker.read_text(encoding="utf-8") == "keep home\n"
    assert parent_marker.read_text(encoding="utf-8") == "keep parent\n"


def _fstype(path: Path) -> str:
    return subprocess.run(
        ["findmnt", "-n", "-o", "FSTYPE", "-T", str(path)], check=True, text=True, capture_output=True
    ).stdout.strip()


def _age_registration_metadata(repo: Path) -> None:
    """管理側の <common-dir>/worktrees/<id>/ の中身をすべて、今のコンテナの起動より前の時刻にする。"""
    common = Path(
        subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()
    )
    old = 946_684_800  # 2000-01-01T00:00:00Z
    for admin in (common / "worktrees").iterdir():
        for entry in [*admin.rglob("*"), admin]:
            os.utime(entry, (old, old), follow_symlinks=False)


def test_after_create_removes_only_tmp_registrations_lost_with_the_container(
    isolated_root: Path, tmp_path: Path
) -> None:
    if _fstype(isolated_root) not in {"overlay", "tmpfs"}:
        pytest.skip("TMP_ROOT が overlay・tmpfs でないと、作り直しで消えることを前提にできない")
    workspace = create_workspace(tmp_path / "ws", projects=("demo", "foreign"))
    clone = workspace.projects["demo"].path
    foreign_clone = workspace.projects["foreign"].path
    # 登録先のパスに、一覧に無いリポジトリの checkout がある状態を作る
    subprocess.run(
        [
            "git",
            "-C",
            str(foreign_clone),
            "remote",
            "set-url",
            "origin",
            "https://github.com/unregistered/example.git",
        ],
        check=True,
    )
    create_owned_worktree(workspace.root, isolated_root / "lost-ws")
    create_owned_worktree(clone, isolated_root / "lost-project")
    lost_foreign = create_owned_worktree(foreign_clone, isolated_root / "lost-foreign")
    inside = create_owned_worktree(workspace.root, workspace.root / ".claude" / "worktrees", name="inside")
    moved_from = create_owned_worktree(workspace.root, isolated_root / "moved")
    moved_to = moved_from.with_name("moved-here")
    shutil.rmtree(isolated_root / "lost-ws")
    shutil.rmtree(isolated_root / "lost-project")
    shutil.rmtree(isolated_root / "lost-foreign")
    shutil.rmtree(inside)
    moved_from.rename(moved_to)
    _age_registration_metadata(workspace.root)
    _age_registration_metadata(clone)
    _age_registration_metadata(foreign_clone)

    result = _run_cleanup(
        {
            **_env_for(isolated_root, tmp_path / "no-yarn-cache"),
            "AGENT_WORKSPACE_CLEANUP_REGISTRY": str(workspace.registry),
        },
        "--after-create",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert set(_registered_worktrees(workspace.root)) == {str(workspace.root), str(inside), str(moved_from)}
    assert _registered_worktrees(clone) == [str(clone)]
    assert str(lost_foreign) in _registered_worktrees(foreign_clone)
    subprocess.run(["git", "-C", str(workspace.root), "worktree", "repair", str(moved_to)], check=True)
    assert str(moved_to) in _registered_worktrees(workspace.root)
