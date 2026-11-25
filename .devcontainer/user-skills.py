#!/usr/bin/env python3
"""Dev Container のユーザーレベルスキル導入ヘルパー（Issue #856・#921）。

サブコマンドはこの 3 つだけ（汎用のスキル管理には広げない）:
- install-yomiyasu: skills CLI で nanaism/yomiyasu から yomiyasu を取得して導入・更新する
- install-modern-web-guidance: skills CLI で GoogleChrome/modern-web-guidance から
  modern-web-guidance を取得して導入・更新する
- guard <NAME> -- <COMMAND...>: 既存の skills add（herdr・find-skills）を事前確認と
  導入記録の保護で包んで実行する

install-* は MANAGED_SKILLS の固定の定義にあるスキルだけを導入・更新する（任意のスキル名は受け付けない）。

共有の導入記録（~/.agents/.skill-lock.json）は CLI に直接書かせず、一時 XDG_STATE_HOME の下に
CLI が書いた記録を確かめてから、ほかのスキルの記録が保たれている場合だけ共有の記録へ反映する。
python3 の標準ライブラリだけで動く。終了コード: 0 成功 / 1 失敗 / 2 使い方の誤り。
出力の文面は英語（install_beforehand.bash の fail/warn に合わせる）。
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import cast

type Json = dict[str, Json] | list[Json] | str | int | float | bool | None

# スキル名と導入元の固定の対応表。
SKILL_SOURCES: dict[str, str] = {
    "herdr": "herdrdev/herdr",
    "find-skills": "vercel-labs/skills",
    "yomiyasu": "nanaism/yomiyasu",
}


@dataclass(frozen=True)
class ManagedSkill:
    """install-<name> で導入・更新するスキルの固定の定義（任意のスキルは受け付けない）。"""

    name: str
    source: str
    # 事後確認で、在って中身を一覧できる（1 件以上ある）ことを確かめるサブディレクトリ。
    required_dirs: tuple[str, ...]
    warn_leftover_plugin: bool


MANAGED_SKILLS: dict[str, ManagedSkill] = {
    "yomiyasu": ManagedSkill("yomiyasu", SKILL_SOURCES["yomiyasu"], ("scripts", "references"), True),
    "modern-web-guidance": ManagedSkill("modern-web-guidance", "GoogleChrome/modern-web-guidance", ("guides",), False),
}


def _install_command(skill: ManagedSkill) -> list[str]:
    # 版は固定しない（skills CLI も取得元も、その時点の最新を使う）。-a devin は付けない（~/.agents/skills を読む）。
    return [
        "npx", "-y", "skills@latest", "add", skill.source, "--skill", skill.name, "-g", "-y",
        "-a", "pi", "-a", "codex", "-a", "cursor", "-a", "claude-code", "--json",
    ]  # fmt: skip


def _install_retry(skill: ManagedSkill) -> str:
    return f"user-skills install-{skill.name}"


# プラグイン一覧の確認が対話待ちなどで止まらないための上限。警告だけなので終了コードは変えない。
PLUGIN_LIST_TIMEOUT_SECONDS = 30

GUARD_RETRY = "fix the cause, then re-run the setup or the original command"


def _info(message: str) -> None:
    print(f"[user-skills] {message}")


def _warn(message: str) -> None:
    print(f"[user-skills] WARN: {message}", file=sys.stderr)


def _error(message: str) -> int:
    print(f"[user-skills] ERROR: {message}", file=sys.stderr)
    return 1


def _failure(source: str, action: str, path: object, detail: str, retry: str) -> int:
    return _error(f"{action} failed: {detail} (source: {source}, path: {path}). Retry with: {retry}")


def _usage(message: str) -> int:
    print(f"[user-skills] ERROR: {message}", file=sys.stderr)
    print("[user-skills] usage: user-skills install-yomiyasu", file=sys.stderr)
    print("[user-skills] usage: user-skills install-modern-web-guidance", file=sys.stderr)
    print("[user-skills] usage: user-skills guard <NAME> -- <COMMAND...>", file=sys.stderr)
    return 2


@dataclass(frozen=True)
class SkillPaths:
    """HOME とスキル名から決まるパス（実体・Claude Code 向け・共有の導入記録）。"""

    body: Path
    claude: Path
    lock: Path


def _paths(home: Path, name: str) -> SkillPaths:
    return SkillPaths(
        body=home / ".agents" / "skills" / name,
        claude=home / ".claude" / "skills" / name,
        lock=home / ".agents" / ".skill-lock.json",
    )


@dataclass(frozen=True)
class LockSnapshot:
    """事前確認で 1 度だけ読んだ共有の導入記録。raw が None なら記録は無い。"""

    raw: bytes | None
    skills: dict[str, Json]


class _CheckFailed(Exception):
    """事前・事後確認の失敗。理由を終了コード 1 で報告する。"""


def _read_lock(paths: SkillPaths) -> LockSnapshot:
    """共有の導入記録を読む。無ければ空。読めない・形が違う・通常ファイルでないときは ValueError。"""
    if not os.path.lexists(paths.lock):
        return LockSnapshot(raw=None, skills={})
    # 壊れたリンクやリンク先のある symlink を「記録無し」と扱わない（反映でリンクを置き換えない）。
    if paths.lock.is_symlink() or not paths.lock.is_file():
        raise ValueError(f"{paths.lock} is not a regular file")
    try:
        raw = paths.lock.read_bytes()
        value = cast(Json, json.loads(raw))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read {paths.lock} as JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{paths.lock} is not a JSON object")
    skills = value.get("skills")
    if not isinstance(skills, dict):
        raise ValueError(f"{paths.lock} has no 'skills' object")
    return LockSnapshot(raw=raw, skills=skills)


def _precheck(paths: SkillPaths, name: str, source: str) -> LockSnapshot:
    """共通の事前確認（Spec 5.2 の 1〜4）。置き換えを始められないときは _CheckFailed。"""
    try:
        snapshot = _read_lock(paths)
    except ValueError as exc:
        raise _CheckFailed(
            f"cannot use the install record {paths.lock}: {exc}. The skills CLI would treat it as empty "
            "and overwrite the records of other skills; inspect the file by hand (move it away if needed) "
            "before retrying"
        ) from exc
    if os.path.lexists(paths.body):
        if paths.body.is_symlink() or not paths.body.is_dir():
            raise _CheckFailed(
                f"{paths.body} is a symlink or a file, not a real directory; inspect its contents by hand "
                "and move it away before retrying"
            )
        record = snapshot.skills.get(name)
        record_source = record.get("source") if isinstance(record, dict) else None
        if record_source != source:
            raise _CheckFailed(
                f"{paths.body} exists but its install record source is {record_source!r}, expected {source}; "
                "cannot verify who manages it, so it will not be overwritten. Inspect its contents by hand "
                "and move it away before retrying"
            )
    if os.path.lexists(paths.claude):
        if not paths.claude.is_symlink():
            raise _CheckFailed(
                f"{paths.claude} is not a symlink (a real directory or file); inspect its contents by hand "
                "and move it away before retrying"
            )
        target = os.path.realpath(os.path.join(os.path.dirname(paths.claude), os.readlink(paths.claude)))
        if target != os.path.realpath(paths.body):
            raise _CheckFailed(
                f"{paths.claude} points to a different location ({target}); inspect its contents by hand "
                "and move it away before retrying"
            )
    # 実体が無く記録だけ残る状態、実体を指すリンクだけが残る状態は続けてよい。
    return snapshot


def _protect_lock(paths: SkillPaths, name: str, snapshot: LockSnapshot, temp_bytes: bytes | None) -> str | None:
    """共通の導入記録の保護（Spec 5.2 の 1〜7）。CLI が書いた記録を共有の記録へ反映する。

    失敗の理由を返し、成功（反映するものが無い場合を含む）は None。
    反映の判定はコマンドの終了コードと独立に行う。
    """
    current: bytes | None
    if os.path.lexists(paths.lock):
        try:
            current = paths.lock.read_bytes()
        except OSError as exc:
            return (
                f"cannot read the shared install record {paths.lock}: {exc}; "
                "records may have been lost, inspect them by hand"
            )
    else:
        current = None
    if current != snapshot.raw:
        return (
            f"the shared install record {paths.lock} changed while the command ran; the CLI may have written "
            "to it directly instead of using the temporary directory (or another writer touched it). "
            "Records may have been lost; inspect the installed skills and the record contents by hand"
        )
    if temp_bytes is None:
        return None
    if snapshot.raw is not None and temp_bytes == snapshot.raw:
        return None
    try:
        value = cast(Json, json.loads(temp_bytes))
    except ValueError as exc:
        return f"the record written by the CLI is not readable as JSON: {exc}; the shared record is left unchanged"
    if not isinstance(value, dict):
        return "the record written by the CLI is not a JSON object; the shared record is left unchanged"
    new_skills = value.get("skills")
    if not isinstance(new_skills, dict):
        return "the record written by the CLI has no 'skills' object; the shared record is left unchanged"
    # 元の記録は事前確認で解析済みのものを使う（読めない記録を空とみなして比較を飛ばさない）。
    for key, original_record in snapshot.skills.items():
        if key == name:
            continue
        lost = key not in new_skills
        if not lost:
            new_record = new_skills[key]
            if isinstance(original_record, dict):
                lost = not isinstance(new_record, dict) or any(
                    k not in new_record or new_record[k] != v for k, v in original_record.items()
                )
            else:
                lost = new_record != original_record
        if lost:
            return (
                f"the CLI did not carry over the original install record: {key!r} was removed or changed; "
                "the shared record is left unchanged. Check the skills installed on the host and migrate "
                "lost records by hand (for example by re-running skills add)"
            )
    try:
        paths.lock.parent.mkdir(parents=True, exist_ok=True)
        # 反映でパーミッションを黙って変えない: 元の記録のモードを写す。新規なら CLI と同じく umask に従う。
        if snapshot.raw is not None:
            mode = stat.S_IMODE(paths.lock.stat().st_mode)
        else:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        fd, temp_name = tempfile.mkstemp(dir=paths.lock.parent, prefix=".skill-lock.", suffix=".tmp")
        temp_file = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                os.fchmod(handle.fileno(), mode)
                handle.write(temp_bytes)
            os.replace(temp_file, paths.lock)
        except OSError:
            temp_file.unlink(missing_ok=True)
            raise
    except OSError as exc:
        return (
            f"could not apply the install record to {paths.lock}: {exc}; "
            "inspect the shared record and the installed skills by hand"
        )
    return None


def _shared_record(paths: SkillPaths, name: str) -> dict[str, Json] | None:
    try:
        value = cast(Json, json.loads(paths.lock.read_bytes()))
    except OSError, ValueError:
        return None
    if not isinstance(value, dict):
        return None
    skills = value.get("skills")
    if not isinstance(skills, dict):
        return None
    record = skills.get(name)
    return record if isinstance(record, dict) else None


def _postcheck(
    paths: SkillPaths,
    name: str,
    source: str,
    required_dirs: tuple[str, ...],
    snapshot: LockSnapshot,
    temp_bytes: bytes | None,
) -> str:
    """install-<name> の事後確認（Spec 5.2 の 4）。導入した commit を返す。

    どれかを満たさなければ _CheckFailed（CLI の 0 と installed だけを成功の根拠にしない）。
    """
    if paths.body.is_symlink() or not paths.body.is_dir():
        raise _CheckFailed(f"{paths.body} is not a real directory (symlink or file)")
    skill_md = paths.body / "SKILL.md"
    if not skill_md.is_file():
        raise _CheckFailed(f"{skill_md} does not exist as a readable regular file")
    try:
        with skill_md.open("rb"):
            pass
    except OSError as exc:
        raise _CheckFailed(f"cannot read {skill_md}: {exc}") from exc
    for required in required_dirs:
        directory = paths.body / required
        if not directory.is_dir():
            raise _CheckFailed(f"{directory} is missing")
        try:
            entries = os.listdir(directory)
        except OSError as exc:
            raise _CheckFailed(f"cannot list {directory}: {exc}") from exc
        if not entries:
            raise _CheckFailed(f"{directory} is empty")
    if not paths.claude.is_symlink():
        raise _CheckFailed(f"{paths.claude} is not a symlink (a copy would not follow updates of the skill)")
    link_value = os.readlink(paths.claude)
    if link_value.startswith("/"):
        raise _CheckFailed(f"the link value of {paths.claude} is an absolute path ({link_value})")
    resolved = os.path.realpath(os.path.join(os.path.dirname(paths.claude), link_value))
    if resolved != os.path.realpath(paths.body):
        raise _CheckFailed(f"{paths.claude} resolves to {resolved}, not the skill directory")
    if temp_bytes is None:
        raise _CheckFailed("the CLI did not write an install record into the temporary XDG_STATE_HOME")
    if snapshot.raw is not None and temp_bytes == snapshot.raw:
        raise _CheckFailed("the CLI did not update the install record (identical to the copied bytes)")
    try:
        value = cast(Json, json.loads(temp_bytes))
    except ValueError as exc:
        raise _CheckFailed(f"the record written by the CLI is not readable as JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise _CheckFailed("the record written by the CLI is not a JSON object")
    skills = value.get("skills")
    if not isinstance(skills, dict) or name not in skills:
        raise _CheckFailed(f"the record written by the CLI has no skills.{name}")
    record = _shared_record(paths, name)
    if record is None:
        raise _CheckFailed(f"cannot read skills.{name} from the shared install record {paths.lock} after applying it")
    if record.get("source") != source:
        raise _CheckFailed(f"skills.{name}.source in the shared install record is not {source}")
    commit = record.get("commit")
    if not isinstance(commit, str) or commit == "":
        raise _CheckFailed(f"skills.{name}.commit in the shared install record is empty or not a string")
    return commit


@dataclass(frozen=True)
class ProtectedRun:
    """保護付き実行の結果。proc は起動に失敗すると None、temp_bytes は CLI が書いた記録（無ければ None）。"""

    proc: subprocess.CompletedProcess[bytes] | None
    run_error: str | None
    protect_error: str | None
    temp_bytes: bytes | None


def _run_with_lock_protection(
    paths: SkillPaths,
    name: str,
    snapshot: LockSnapshot,
    command: list[str],
    *,
    drop_env: frozenset[str],
    empty_cwd: bool,
    capture_stdout: bool,
) -> ProtectedRun:
    """skills CLI を導入記録の保護付きで 1 回実行する（guard と install-yomiyasu の共通部分）。

    共有の記録の写しを一時 XDG_STATE_HOME に置いてコマンドを実行し、終了後（起動の失敗・
    作業ディレクトリの片付けの失敗を含む）に必ず CLI の書いた記録を検査して反映する。
    """
    with tempfile.TemporaryDirectory(prefix="user-skills-state-") as state_dir:
        temp_state = Path(state_dir)
        if snapshot.raw is not None:
            (temp_state / "skills").mkdir(parents=True)
            (temp_state / "skills" / ".skill-lock.json").write_bytes(snapshot.raw)
        env = {k: v for k, v in os.environ.items() if k not in drop_env}
        env["XDG_STATE_HOME"] = state_dir
        proc: subprocess.CompletedProcess[bytes] | None = None
        run_error: str | None = None
        protect_error: str | None = None
        temp_bytes: bytes | None = None
        # 呼び出し元の作業ディレクトリのファイルを読ませないため、空の一時ディレクトリで実行する。
        cwd_ctx = tempfile.TemporaryDirectory(prefix="user-skills-cwd-") if empty_cwd else None
        try:
            try:
                proc = subprocess.run(
                    command,
                    env=env,
                    cwd=cwd_ctx.name if cwd_ctx is not None else None,
                    stdout=subprocess.PIPE if capture_stdout else None,
                    stdin=subprocess.DEVNULL if capture_stdout else None,
                )
            except FileNotFoundError:
                run_error = f"command not found: {command[0]}"
            except OSError as exc:
                run_error = str(exc)
        finally:
            temp_lock = temp_state / "skills" / ".skill-lock.json"
            temp_bytes = temp_lock.read_bytes() if temp_lock.exists() else None
            # 反映の判定は終了コードと独立。CLI が途中で失敗しても、記録が保たれていれば反映する。
            protect_error = _protect_lock(paths, name, snapshot, temp_bytes)
            if cwd_ctx is not None:
                cwd_ctx.cleanup()
        return ProtectedRun(proc=proc, run_error=run_error, protect_error=protect_error, temp_bytes=temp_bytes)


def _warn_leftover_plugin() -> None:
    """残っている yomiyasu プラグインの警告（止めない。どの場合も終了コードは変えない）。"""
    claude = shutil.which("claude")
    if claude is None:
        _warn("claude is not on PATH; could not check for a leftover yomiyasu plugin")
        return
    try:
        proc = subprocess.run(
            [claude, "plugin", "list", "--json"],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=PLUGIN_LIST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        _warn("claude plugin list timed out; could not check for a leftover yomiyasu plugin")
        return
    except OSError:
        _warn("could not run claude plugin list; could not check for a leftover yomiyasu plugin")
        return
    if proc.returncode != 0:
        _warn("claude plugin list failed; could not check for a leftover yomiyasu plugin")
        return
    try:
        # バイト列で受けて読む（デコードの失敗も ValueError として警告に落とす）。
        plugins = cast(Json, json.loads(proc.stdout))
    except ValueError:
        _warn("could not read the output of claude plugin list; could not check for a leftover yomiyasu plugin")
        return
    if not isinstance(plugins, list):
        _warn("could not read the output of claude plugin list; could not check for a leftover yomiyasu plugin")
        return
    for plugin in plugins:
        if not isinstance(plugin, dict):
            continue
        plugin_id = plugin.get("id")
        if isinstance(plugin_id, str) and plugin_id.split("@", 1)[0] == "yomiyasu":
            _warn(
                f"plugin {plugin_id} is still installed; remove it with: claude plugin uninstall {plugin_id} "
                "(to also remove the marketplace: claude plugin marketplace remove yomiyasu)"
            )


def _install(home: Path, skill: ManagedSkill) -> int:
    name = skill.name
    source = skill.source
    retry = _install_retry(skill)
    paths = _paths(home, name)
    try:
        snapshot = _precheck(paths, name, source)
    except _CheckFailed as exc:
        return _failure(source, "Precheck", paths.body, str(exc), retry)
    # Claude Code・Codex の配置先を通常の場所に固定する（任意の HOME・XDG への対応は対象外）。
    run = _run_with_lock_protection(
        paths,
        name,
        snapshot,
        _install_command(skill),
        drop_env=frozenset({"CLAUDE_CONFIG_DIR", "CODEX_HOME"}),
        empty_cwd=True,
        capture_stdout=True,
    )
    if run.protect_error is not None:
        return _failure(source, "Lock protection", paths.lock, run.protect_error, retry)
    if run.run_error is not None:
        return _failure(source, "Running the skills CLI", "npx", run.run_error, retry)
    proc = run.proc
    if proc is None:
        return _failure(source, "Running the skills CLI", "npx", "the command did not run", retry)
    if proc.returncode != 0:
        return _failure(source, "Running the skills CLI", "npx", f"exit code {proc.returncode}", retry)
    try:
        # バイト列で受けて読む（デコードの失敗で反映が飛ばされないように、保護は実行後に必ず通る）。
        result = cast(Json, json.loads(proc.stdout))
    except ValueError as exc:
        return _failure(source, "Checking the CLI result", "npx stdout", f"not readable as JSON: {exc}", retry)
    if not isinstance(result, list):
        return _failure(source, "Checking the CLI result", "npx stdout", "not a JSON array", retry)
    if not any(isinstance(entry, dict) and entry.get("name") == name for entry in result):
        return _failure(source, "Checking the CLI result", "npx stdout", f"no entry with name {name}", retry)
    for entry in result:
        if not isinstance(entry, dict):
            return _failure(source, "Checking the CLI result", "npx stdout", "an entry is not an object", retry)
        if entry.get("status") != "installed":
            return _failure(
                source,
                "Checking the CLI result",
                "npx stdout",
                f"status={entry.get('status')!r} error={entry.get('error')!r}",
                retry,
            )
    try:
        commit = _postcheck(paths, name, source, skill.required_dirs, snapshot, run.temp_bytes)
    except _CheckFailed as exc:
        return _failure(source, "Post-install check", paths.body, str(exc), retry)
    # 付属の検査（scripts/ の Python）は実行しない。
    if skill.warn_leftover_plugin:
        _warn_leftover_plugin()
    _info(f"Installed {name} from {source} at commit {commit}")
    return 0


def _guard(home: Path, name: str, command: list[str]) -> int:
    source = SKILL_SOURCES[name]
    paths = _paths(home, name)
    try:
        snapshot = _precheck(paths, name, source)
    except _CheckFailed as exc:
        return _failure(source, "Precheck", paths.body, str(exc), GUARD_RETRY)
    # 作業ディレクトリは呼び出し元のまま。環境は XDG_STATE_HOME だけ一時ディレクトリへ向ける。
    run = _run_with_lock_protection(
        paths, name, snapshot, command, drop_env=frozenset[str](), empty_cwd=False, capture_stdout=False
    )
    if run.protect_error is not None:
        return _failure(source, "Lock protection", paths.lock, run.protect_error, GUARD_RETRY)
    if run.run_error is not None:
        return _failure(source, "Running the guarded command", command[0], run.run_error, GUARD_RETRY)
    if run.proc is None:
        return _failure(source, "Running the guarded command", command[0], "the command did not run", GUARD_RETRY)
    if run.proc.returncode != 0:
        return _failure(
            source, "Running the guarded command", command[0], f"exit code {run.proc.returncode}", GUARD_RETRY
        )
    return 0


def main(argv: list[str]) -> int:
    # 引数の解析を先に行い、使い方の誤りは HOME の状態に関わらず 2 で返す。
    if not argv:
        return _usage("missing subcommand")
    sub = argv[0]
    name = ""
    command: list[str] = []
    managed = MANAGED_SKILLS.get(sub.removeprefix("install-")) if sub.startswith("install-") else None
    if managed is not None:
        if len(argv) != 1:
            return _usage(f"{sub} takes no arguments")
        name = managed.name
    elif sub == "guard":
        rest = argv[1:]
        if "--" not in rest:
            return _usage("guard requires '--': guard <NAME> -- <COMMAND...>")
        separator = rest.index("--")
        names = rest[:separator]
        command = rest[separator + 1 :]
        if len(names) != 1:
            return _usage("guard takes exactly one NAME before '--'")
        name = names[0]
        if name not in SKILL_SOURCES:
            return _usage(f"unknown NAME: {name}")
        if not command:
            return _usage("the command after '--' is empty")
    else:
        return _usage(f"unknown subcommand: {sub}")
    source = managed.source if managed is not None else SKILL_SOURCES[name]
    retry = _install_retry(managed) if managed is not None else GUARD_RETRY
    home_value = os.environ.get("HOME", "")
    if not os.path.isabs(home_value):
        return _failure(source, "Checking HOME", "HOME", f"not an absolute path (got: {home_value!r})", retry)
    home = Path(home_value)
    try:
        if managed is not None:
            return _install(home, managed)
        return _guard(home, name, command)
    except (OSError, ValueError) as exc:
        return _failure(source, sub, home, f"unexpected error: {exc}", retry)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
