"""Issue #981 の worktree 準備失敗を、実モデルを使わない隔離 Git 実験で比較する。

``uv run --project tools/devenv --no-sync python -m tools.agent_runner.evals.issue_981_probe``
で実行する。一時 repository（linked worktree を含む）と実 ``prepare_worktree`` / ``run_workflow`` を通し、
ケースごとに終了コード、state、``preparation_diagnostic``、秘密カナリア非混入だけを JSON で出す。
生ログ・パス実体・秘密値は出力しない。実モデル・実 API・ネットワークは使わない。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from tools.agent_runner import environ
from tools.agent_runner.adapters import AdapterContext, AdapterOutcome, Capabilities, LaunchSpec
from tools.agent_runner.diagnostics import classify_worktree_exception, diagnose_preparation_worktree
from tools.agent_runner.models import Agent, Assignment, Attempt, Config, Identity, Receipt, Role, Workflow
from tools.agent_runner.runner import run_workflow
from tools.agent_runner.workspace import WorkspaceError, prepare_worktree, resolve_revision
from tools.test_support.repos import create_owned_worktree, create_workspace

_CLI_SCRIPT = """
import json, pathlib, sys
incoming = json.loads(sys.stdin.read())
request = incoming['request']
options = incoming['options']
if options.get('stderr'):
    sys.stderr.write(options['stderr'])
if not options.get('skip_receipt'):
    receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
    receipt.update(status='success', payload={'ok': True})
    pathlib.Path(sys.argv[1]).write_text(json.dumps(receipt), encoding='utf-8')
sys.exit(options.get('exit', 0))
"""


class _ProbeAdapter:
    capabilities = Capabilities()

    def __init__(
        self,
        options: dict[str, dict[str, object]] | None = None,
        *,
        before_prepare: Callable[[AdapterContext], None] | None = None,
    ) -> None:
        self.options = options or {}
        self.before_prepare = before_prepare

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        if self.before_prepare is not None:
            self.before_prepare(context)
        return LaunchSpec(
            argv=(*context.agent.command, str(context.receipt_path)),
            stdin=json.dumps(
                {
                    "request": context.request.model_dump(mode="json"),
                    "options": self.options.get(context.request.agent_id, {}),
                }
            ).encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        receipt = (
            Receipt.model_validate_json(context.receipt_path.read_bytes()) if context.receipt_path.exists() else None
        )
        return AdapterOutcome(receipt=receipt, identity=Identity(model=context.agent.model))


def _config(agents: list[str], *, env_names: list[str] | None = None) -> Config:
    return Config(
        agents={
            name: Agent(
                runtime="pi",
                command=[sys.executable, "-c", _CLI_SCRIPT],
                model=f"probe-{name}",
                env=env_names or [],
            )
            for name in agents
        },
        roles={"inspect": Role(writes=False, deadline_seconds=20.0, result_shape="json")},
        workflows={"audit": Workflow(assignments={"inspect": Assignment(agents=agents)})},
    )


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _summarize_attempt(name: str, description: str, attempt: Attempt, *, canary: str = "") -> dict[str, object]:
    diagnostic = attempt.preparation_diagnostic
    return {
        "scenario": name,
        "description": description,
        "state": attempt.state,
        "exit_code": attempt.exit_code,
        "stop_confirmed": attempt.stop_confirmed,
        "preparation_diagnostic": diagnostic.model_dump(mode="json") if diagnostic is not None else None,
        "canary_retained": bool(canary and canary in attempt.model_dump_json()),
    }


def _probe_direct_prepare(
    name: str,
    description: str,
    repository: Path,
    commit: str,
    destination: Path,
    output_dir: Path,
    *,
    env_override: dict[str, str] | None = None,
) -> dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = output_dir / "worktree.stdout.log"
    stderr_path = output_dir / "worktree.stderr.log"
    saved_literal = environ._literal  # pyright: ignore[reportPrivateUsage]
    if env_override is not None:
        environ._literal = env_override  # pyright: ignore[reportPrivateUsage]
    try:
        process = asyncio.run(
            prepare_worktree(
                repository,
                commit,
                destination,
                deadline_seconds=10.0,
                cancel=threading.Event(),
                stdout_path=stdout_path,
                stderr_path=stderr_path,
            )
        )
    except WorkspaceError as error:
        diagnostic = classify_worktree_exception(error)
        return {
            "scenario": name,
            "description": description,
            "state": "launch_failed",
            "exit_code": None,
            "stop_confirmed": True,
            "preparation_diagnostic": diagnostic.model_dump(mode="json"),
            "canary_retained": False,
        }
    finally:
        environ._literal = saved_literal  # pyright: ignore[reportPrivateUsage]

    if process.state is None and process.stop_confirmed and process.exit_code == 0:
        return {
            "scenario": name,
            "description": description,
            "state": "success",
            "exit_code": 0,
            "stop_confirmed": True,
            "preparation_diagnostic": None,
            "canary_retained": False,
        }
    attempt = Attempt(
        agent_id="probe",
        state=process.state or "response_failed",
        exit_code=process.exit_code,
        elapsed_seconds=process.elapsed_seconds,
        stop_confirmed=process.stop_confirmed,
        work_dir=destination,
        stdout_path=stdout_path,
        stderr_path=stderr_path,
    )
    diagnostic = diagnose_preparation_worktree(attempt, output_dir, process_state=process.state)
    return _summarize_attempt(name, description, attempt.model_copy(update={"preparation_diagnostic": diagnostic}))


def run_probe() -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="issue-981-probe-") as directory:
        base = Path(directory)
        ws = create_workspace(base / "ws")
        linked = create_owned_worktree(ws.root, base / "owned", name="feature")
        commit = resolve_revision(linked)

        # 1. Serial success control in linked worktree shape.
        serial = run_workflow(
            _config(["a"]),
            "audit",
            "probe",
            linked,
            concurrency=1,
            output_dir=base / "run-serial",
            adapter_loader=lambda _: _ProbeAdapter(),
        )
        results.append(
            _summarize_attempt(
                "serial_success_control", "linked worktree での直列成功対照", serial.results[0].attempts[0]
            )
        )

        # 2. Parallel same-basename worktree creation via run_workflow (concurrency=4).
        parallel_same = run_workflow(
            _config(["a", "b", "c", "d"]),
            "audit",
            "probe",
            linked,
            concurrency=4,
            output_dir=base / "run-parallel-same",
            adapter_loader=lambda _: _ProbeAdapter(),
        )
        results.append(
            {
                "scenario": "parallel_same_basename",
                "description": "同名 worktree の 4 並列実行",
                "batch_state": parallel_same.state,
                "exit_codes": [res.attempts[0].exit_code for res in parallel_same.results],
                "diagnostics": [
                    res.attempts[0].preparation_diagnostic.model_dump(mode="json")
                    if res.attempts[0].preparation_diagnostic is not None
                    else None
                    for res in parallel_same.results
                ],
            }
        )

        # 3. Parallel different-basename prepare_worktree control.
        async def _parallel_distinct() -> list[int | None]:
            out = base / "parallel-distinct"
            out.mkdir(parents=True)
            tasks = [
                prepare_worktree(
                    linked,
                    commit,
                    out / f"wt-{idx}",
                    deadline_seconds=10.0,
                    cancel=threading.Event(),
                    stdout_path=out / f"{idx}.out.log",
                    stderr_path=out / f"{idx}.err.log",
                )
                for idx in range(4)
            ]
            outcomes = await asyncio.gather(*tasks)
            return [item.exit_code for item in outcomes]

        results.append(
            {
                "scenario": "parallel_different_basename",
                "description": "別名 worktree の 4 並列対照",
                "exit_codes": asyncio.run(_parallel_distinct()),
            }
        )

        # 4. Stale registration (missing directory still registered).
        stale = create_owned_worktree(ws.root, base / "stale", name="worktree")
        shutil.rmtree(stale)
        results.append(
            _probe_direct_prepare(
                "stale_registration_missing_dir",
                "ディレクトリ削除後の残存登録",
                linked,
                commit,
                stale,
                base / "out-stale",
            )
        )

        # 5. Locked missing registration.
        locked_wt = create_owned_worktree(ws.root, base / "locked", name="worktree")
        _git(ws.root, "worktree", "lock", str(locked_wt))
        shutil.rmtree(locked_wt)
        results.append(
            _probe_direct_prepare(
                "stale_registration_locked",
                "lock 付きの残存登録",
                linked,
                commit,
                locked_wt,
                base / "out-locked",
            )
        )

        # 6. Static packed-refs.lock during prepare_worktree.
        packed_lock = ws.root / ".git" / "packed-refs.lock"
        packed_lock.write_text("", encoding="utf-8")
        try:
            lock_out = base / "out-packed-lock"
            results.append(
                _probe_direct_prepare(
                    "lockfile_packed_refs",
                    "packed-refs.lock 存在下の prepare_worktree",
                    linked,
                    commit,
                    lock_out / "worktree",
                    lock_out,
                )
            )
        finally:
            packed_lock.unlink(missing_ok=True)

        # 7. Read-only .git/worktrees via run_workflow.
        worktrees_admin = ws.root / ".git" / "worktrees"
        worktrees_admin.chmod(0o555)
        try:
            ro_wt_batch = run_workflow(
                _config(["a"]),
                "audit",
                "probe",
                linked,
                concurrency=1,
                output_dir=base / "run-ro-admin",
                adapter_loader=lambda _: _ProbeAdapter(),
            )
        finally:
            worktrees_admin.chmod(0o755)
        results.append(
            _summarize_attempt(
                "git_worktrees_readonly",
                ".git/worktrees が書き込み不可",
                ro_wt_batch.results[0].attempts[0],
            )
        )

        # 8. Destination already exists preflight.
        existing_dest = base / "existing-dest"
        existing_dest.mkdir()
        results.append(
            _probe_direct_prepare(
                "destination_exists_preflight",
                "作成先が既に存在する preflight 拒否",
                linked,
                commit,
                existing_dest,
                base / "out-existing",
            )
        )

        # 9. Read-only artifact_dir before attempt 2.
        ro_artifact = base / "run-ro-artifact"

        def _lock_artifact(_context: AdapterContext) -> None:
            ro_artifact.chmod(0o555)

        try:
            ro_dir_batch = run_workflow(
                _config(["a", "b"]),
                "audit",
                "probe",
                linked,
                concurrency=1,
                output_dir=ro_artifact,
                adapter_loader=lambda _: _ProbeAdapter(before_prepare=_lock_artifact),
            )
        finally:
            if ro_artifact.exists():
                ro_artifact.chmod(0o700)
        results.append(
            _summarize_attempt(
                "attempt_directory_permission_denied",
                "attempt 出力ディレクトリ作成時の権限拒否",
                ro_dir_batch.results[1].attempts[0],
            )
        )

        # 10. Invalid revision (tree SHA instead of commit SHA).
        tree_sha = _git(linked, "rev-parse", "HEAD^{tree}")
        results.append(
            _probe_direct_prepare(
                "revision_invalid_tree_sha",
                "commit ではない tree SHA 指定",
                linked,
                tree_sha,
                base / "out-tree" / "worktree",
                base / "out-tree",
            )
        )

        # 11. Missing git executable on PATH.
        results.append(
            _probe_direct_prepare(
                "missing_git_executable",
                "PATH に git が無い起動失敗",
                linked,
                commit,
                base / "out-nogit" / "worktree",
                base / "out-nogit",
                env_override={"PATH": ""},
            )
        )

        # 12. Unknown hook failure with auth-like path, non-ASCII, newline, and canary.
        canary = "probe-canary-" + uuid.uuid4().hex
        hook = ws.root / ".git" / "hooks" / "post-checkout"
        hook.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "token = os.environ.get('SERVICE_TOKEN', '')\n"
            'sys.stderr.write(f"unrecognized hook failure at {os.getcwd()} token={token}\\n")\n'
            "sys.exit(128)\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)
        auth_dir = base / "認証\nauthentication HTTP 401 Unauthorized"
        auth_dir.mkdir()
        hook_batch = run_workflow(
            _config(["a"], env_names=["SERVICE_TOKEN"]),
            "audit",
            "probe",
            linked,
            concurrency=1,
            output_dir=auth_dir / "run-hook",
            environment={"SERVICE_TOKEN": canary},
            adapter_loader=lambda _: _ProbeAdapter(),
        )
        hook.unlink()
        results.append(
            _summarize_attempt(
                "unknown_hook_with_auth_path_and_canary",
                "未知の終了128（認証風パス・非ASCII・改行・カナリア入り）",
                hook_batch.results[0].attempts[0],
                canary=canary,
            )
        )

        # 13. Control: healthy preparation followed by CLI exiting 128.
        cli_batch = run_workflow(
            _config(["a"]),
            "audit",
            "probe",
            linked,
            concurrency=1,
            output_dir=auth_dir / "run-cli-128",
            adapter_loader=lambda _: _ProbeAdapter({"a": {"exit": 128, "skip_receipt": True}}),
        )
        results.append(
            _summarize_attempt(
                "cli_exit_128_control",
                "正常準備後に CLI 自身が終了 128 を返す対照",
                cli_batch.results[0].attempts[0],
            )
        )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="結果 JSON の保存先（既定は標準出力）")
    args = parser.parse_args(argv)
    os.environ.pop("AGENT_RUNNER_DEPTH", None)
    payload = {
        "git_version": subprocess.run(["git", "--version"], check=True, capture_output=True, text=True).stdout.strip(),
        "scenarios": run_probe(),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output is None:
        print(text)
    else:
        args.output.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
