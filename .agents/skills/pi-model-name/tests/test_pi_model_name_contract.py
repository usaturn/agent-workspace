from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT = REPO_ROOT / ".agents/skills/pi-model-name/scripts/print-pi-model.sh"


def run_script(args: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    # DSH_SHELL はこのテスト自身が DSH 配下で走るときに継承される。ランタイム
    # ごとの分岐を固定するため、pi / DSH のどちらの変数も明示された分だけにする。
    for key in (
        "PI_PROVIDER",
        "PI_MODEL",
        "PI_SESSION_ID",
        "PI_SESSION_FILE",
        "PI_SUBAGENT_SESSION",
        "PI_REASONING_LEVEL",
        "DSH_SHELL",
        "DSH_PROVIDER",
        "DSH_MODEL",
        "DSH_REASONING_EFFORT",
        "DSH_SESSION_ID",
        "DSH_PROFILE",
    ):
        env.pop(key, None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def legacy_dsh_env(**extra: str) -> dict[str, str]:
    return {
        "DSH_SHELL": "1",
        "DSH_PROVIDER": "opencode-go",
        "DSH_MODEL": "deepseek-v4.1-flash",
        "DSH_SESSION_ID": "dsh-session",
        "DSH_REASONING_EFFORT": "max",
        **extra,
    }


def write_session(path: Path, entries: list[dict[str, object]]) -> Path:
    header = {
        "type": "session",
        "version": 3,
        "id": "current",
        "timestamp": "2026-09-22T12:00:00.000Z",
        "cwd": str(path.parent),
    }
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in [header, *entries]),
        encoding="utf-8",
    )
    return path


def model_change(
    entry_id: str,
    parent_id: str | None,
    provider: str = "opencode-go",
    model: str = "model-a",
) -> dict[str, object]:
    return {
        "type": "model_change",
        "id": entry_id,
        "parentId": parent_id,
        "timestamp": "2026-09-22T12:01:00.000Z",
        "provider": provider,
        "modelId": model,
    }


def assistant(
    entry_id: str,
    parent_id: str,
    provider: str = "opencode-go",
    model: str = "model-a",
) -> dict[str, object]:
    return {
        "type": "message",
        "id": entry_id,
        "parentId": parent_id,
        "timestamp": "2026-09-22T12:02:00.000Z",
        "message": {"role": "assistant", "provider": provider, "model": model},
    }


def runtime_env(path: Path) -> dict[str, str]:
    return {
        "PI_PROVIDER": "opencode-go",
        "PI_MODEL": "model-a",
        "PI_SESSION_ID": "current",
        "PI_SESSION_FILE": str(path),
    }


def test_dsh_model_variables_do_not_establish_identity() -> None:
    proc = run_script([], legacy_dsh_env())
    assert proc.returncode != 0
    assert proc.stdout == ""


def test_pi_runtime_wins_over_dsh_facts() -> None:
    # Pi の値と DSH の値は、互いの部分文字列にならないようにする。
    env = legacy_dsh_env(PI_PROVIDER="pi-provider", PI_MODEL="pi-runtime-model")
    proc = run_script([], env)
    assert proc.returncode == 0, proc.stderr
    assert env["PI_PROVIDER"] in proc.stdout and env["PI_MODEL"] in proc.stdout
    assert env["DSH_PROVIDER"] not in proc.stdout and env["DSH_MODEL"] not in proc.stdout


def test_dsh_rejects_pi_session_history_even_with_flag(tmp_path: Path) -> None:
    session = write_session(tmp_path / "sess.jsonl", [model_change("m1", None, model="model-b")])
    proc = run_script(
        ["--allow-session-history", "--model", "--session-file", str(session)],
        {"DSH_SHELL": "1"},
    )
    assert proc.returncode != 0
    assert proc.stdout == ""


def test_history_allowed_only_with_flag(tmp_path: Path) -> None:
    session = write_session(tmp_path / "sess.jsonl", [model_change("m1", None)])
    strict = run_script([], {"PI_SESSION_FILE": str(session)})
    assert strict.returncode != 0
    assert strict.stdout == ""
    # 同じファイルが履歴として読めること（strict の失敗が入力の誤りでないこと）
    allowed = run_script(["--allow-session-history"], {"PI_SESSION_FILE": str(session)})
    assert allowed.returncode == 0, allowed.stderr


def test_runtime_env_stays_required_with_explicit_session_file(tmp_path: Path) -> None:
    # 明示したセッションファイルは、履歴を読む許可の代わりにならない。
    session = write_session(tmp_path / "sess.jsonl", [model_change("m1", None)])
    strict = run_script(["--session-file", str(session)])
    assert strict.returncode != 0
    assert strict.stdout == ""
    # 同じファイルが履歴として読めること（strict の失敗が入力の誤りでないこと）
    allowed = run_script(["--allow-session-history", "--session-file", str(session)])
    assert allowed.returncode == 0, allowed.stderr


def test_runtime_and_selected_conflict_suppresses_text_answer(tmp_path: Path) -> None:
    # provider だけが食い違う。model だけを比べる誤りも見逃さない。
    path = write_session(tmp_path / "current.jsonl", [model_change("m1", None, provider="other-provider")])
    result = run_script([], runtime_env(path))
    assert result.returncode != 0
    assert result.stdout == ""


# provider だけ・model だけが食い違う応答。片方だけを比べる誤りをどちらも見逃さない。
@pytest.mark.parametrize("observed", [("other-provider", "model-a"), ("opencode-go", "model-b")])
def test_newer_observed_identity_conflicts(tmp_path: Path, observed: tuple[str, str]) -> None:
    path = write_session(
        tmp_path / "current.jsonl",
        [model_change("m1", None), assistant("a1", "m1", *observed)],
    )
    result = run_script(["--json"], runtime_env(path))
    assert result.returncode != 0
    assert json.loads(result.stdout)["ok"] is False


def test_crosscheck_ignores_abandoned_branch(tmp_path: Path) -> None:
    # 現在の枝（m1 → current-leaf）の選択は model-b で、実行中の model-a と食い違う。捨てた枝だけが model-a。
    path = write_session(
        tmp_path / "current.jsonl",
        [
            model_change("m1", None, model="model-b"),
            model_change("abandoned", "m1"),
            assistant("current-leaf", "m1"),
        ],
    )
    result = run_script(["--json"], runtime_env(path))
    assert result.returncode != 0
    assert json.loads(result.stdout)["ok"] is False


def test_unreadable_session_paths_follow_source_policy(tmp_path: Path) -> None:
    # 明示したファイルが読めなければ、照合を省いて成功扱いにせず止める。
    missing = tmp_path / "missing.jsonl"
    result = run_script(["--session-file", str(missing), "--json"], runtime_env(missing))
    assert result.returncode != 0
    assert json.loads(result.stdout)["ok"] is False
