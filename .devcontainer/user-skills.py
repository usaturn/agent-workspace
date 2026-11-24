#!/usr/bin/env python3
"""Dev Container のユーザーレベルスキル導入ヘルパー（Issue #856）。

サブコマンドはこの 2 つだけ（汎用のスキル管理には広げない）:
- install-yomiyasu: skills CLI で nanaism/yomiyasu から yomiyasu を取得して導入・更新する
- guard <NAME> -- <COMMAND...>: 既存の skills add（herdr・find-skills）を事前確認と
  導入記録の保護で包んで実行する

共有の導入記録（~/.agents/.skill-lock.json）は CLI に直接書かせず、一時 XDG_STATE_HOME の下に
CLI が書いた記録を確かめてから、ほかのスキルの記録が保たれている場合だけ共有の記録へ反映する。
python3 の標準ライブラリだけで動く。終了コード: 0 成功 / 1 失敗 / 2 使い方の誤り。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

type Json = dict[str, Json] | list[Json] | str | int | float | bool | None

# スキル名と導入元の固定の対応表。
SKILL_SOURCES: dict[str, str] = {
    "herdr": "herdrdev/herdr",
    "find-skills": "vercel-labs/skills",
    "yomiyasu": "nanaism/yomiyasu",
}

YOMIYASU_COMMAND: list[str] = [
    "npx",
    "-y",
    "skills@latest",
    "add",
    "nanaism/yomiyasu",
    "--skill",
    "yomiyasu",
    "-g",
    "-y",
    "-a",
    "pi",
    "-a",
    "codex",
    "-a",
    "cursor",
    "-a",
    "claude-code",
    "--json",
]


def _info(message: str) -> None:
    print(f"[user-skills] {message}")


def _warn(message: str) -> None:
    print(f"[user-skills] WARN: {message}", file=sys.stderr)


def _error(message: str) -> int:
    print(f"[user-skills] ERROR: {message}", file=sys.stderr)
    return 1


def _failure(source: str, action: str, path: object, detail: str, retry: str) -> int:
    return _error(f"{action}に失敗: {detail}（取得元: {source}、対象: {path}）再実行: {retry}")


def _usage(message: str) -> int:
    print(f"[user-skills] ERROR: {message}", file=sys.stderr)
    print("[user-skills] usage: user-skills install-yomiyasu", file=sys.stderr)
    print("[user-skills] usage: user-skills guard <NAME> -- <COMMAND...>", file=sys.stderr)
    return 2


def _load_lock(path: Path) -> dict[str, Json] | None:
    """導入記録を読む。無ければ None。読めない・JSON でない・形が違うときは ValueError。"""
    if not path.exists():
        return None
    try:
        value = cast(Json, json.loads(path.read_bytes()))
    except (OSError, ValueError) as exc:
        raise ValueError(f"JSON として読めない: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("JSON の object でない")
    if not isinstance(value.get("skills"), dict):
        raise ValueError("skills が object でない")
    return value


def _precheck(home: Path, name: str, source: str) -> str | None:
    """共通の事前確認（Spec 5.2 の 1〜4）。失敗の理由を返し、続けてよいときは None。"""
    body = home / ".agents" / "skills" / name
    claude = home / ".claude" / "skills" / name
    lock_path = home / ".agents" / ".skill-lock.json"
    try:
        lock = _load_lock(lock_path)
    except ValueError as exc:
        return (
            f"導入記録 {lock_path}: {exc}。このまま CLI を実行するとほかのスキルの記録を空として"
            "書き戻すので、手で中身を確かめてから再実行する"
        )
    skills: dict[str, Json] = {}
    if lock is not None:
        raw_skills = lock.get("skills")
        if isinstance(raw_skills, dict):
            skills = raw_skills
    if os.path.lexists(body):
        if body.is_symlink() or not body.is_dir():
            return f"{body} が symlink かファイルで、実ディレクトリでない。中身を手で確かめて退かしてから再実行する"
        record = skills.get(name)
        record_source = record.get("source") if isinstance(record, dict) else None
        if record_source != source:
            return (
                f"{body} があるが導入記録の source が {source} と一致しない（記録: {record_source!r}）。"
                "管理元を確かめられないので上書きしない。中身を手で確かめて退かしてから再実行する"
            )
    if os.path.lexists(claude):
        if not claude.is_symlink():
            return f"{claude} が symlink でない（実ディレクトリかファイル）。中身を手で確かめて退かしてから再実行する"
        target = os.path.realpath(os.path.join(os.path.dirname(claude), os.readlink(claude)))
        if target != os.path.realpath(body):
            return f"{claude} が別の場所を指している（{target}）。中身を手で確かめて退かしてから再実行する"
    # 実体が無く記録だけ残る状態、実体を指すリンクだけが残る状態は続けてよい。
    return None


def _protect_lock(home: Path, name: str, temp_state: Path, original: bytes | None) -> str | None:
    """共通の導入記録の保護（Spec 5.2 の 1〜7）。CLI の結果を共有の記録へ反映する。

    失敗の理由を返し、成功（反映するものが無い場合を含む）は None。
    反映の判定はコマンドの終了コードと独立に行う。
    """
    shared = home / ".agents" / ".skill-lock.json"
    temp_lock = temp_state / "skills" / ".skill-lock.json"
    current: bytes | None
    if shared.exists():
        try:
            current = shared.read_bytes()
        except OSError as exc:
            return f"共有の導入記録 {shared} を読めない: {exc}。記録が失われたかもしれないので中身を手で確かめる"
    else:
        current = None
    if current != original:
        return (
            f"実行中に共有の導入記録 {shared} のバイト列が変わった。CLI が一時ディレクトリを使わずに"
            "共有の記録へ直接書いた（または別の書き手がいた）可能性がある。記録が失われたかもしれないので、"
            "導入されているスキルと記録の中身を手で確かめる"
        )
    if not temp_lock.exists():
        return None
    new_bytes = temp_lock.read_bytes()
    if original is not None and new_bytes == original:
        return None
    try:
        value = cast(Json, json.loads(new_bytes))
    except ValueError as exc:
        return f"CLI が書いた記録が JSON として読めない: {exc}。共有の記録は変えずに止まる"
    if not isinstance(value, dict):
        return "CLI が書いた記録が JSON の object でない。共有の記録は変えずに止まる"
    raw_new_skills = value.get("skills")
    if not isinstance(raw_new_skills, dict):
        return "CLI が書いた記録の skills が object でない。共有の記録は変えずに止まる"
    new_skills = raw_new_skills
    original_skills: dict[str, Json] = {}
    if original is not None:
        try:
            original_value = cast(Json, json.loads(original))
        except ValueError:
            original_value = None
        if isinstance(original_value, dict):
            raw_original_skills = original_value.get("skills")
            if isinstance(raw_original_skills, dict):
                original_skills = raw_original_skills
    for key, original_record in original_skills.items():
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
                f"CLI が元の導入記録を引き継げなかった: 記録 {key!r} が消えたか変わった。"
                "共有の記録は変えずに止まる。ホスト側で導入されているスキルを確かめ、"
                "失われた記録は skills add の再実行などで手で移行する"
            )
    agents_dir = home / ".agents"
    try:
        agents_dir.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=agents_dir, prefix=".skill-lock.", suffix=".tmp")
        temp_file = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(new_bytes)
            os.replace(temp_file, shared)
        except OSError:
            temp_file.unlink(missing_ok=True)
            raise
    except OSError as exc:
        return f"導入記録を {shared} へ反映できなかった: {exc}。共有の記録と実体の状態を手で確かめる"
    return None


def _shared_record(shared: Path, name: str) -> dict[str, Json] | None:
    try:
        value = cast(Json, json.loads(shared.read_bytes()))
    except OSError, ValueError:
        return None
    if not isinstance(value, dict):
        return None
    skills = value.get("skills")
    if not isinstance(skills, dict):
        return None
    record = skills.get(name)
    return record if isinstance(record, dict) else None


def _postcheck(home: Path, name: str, source: str, temp_state: Path, original: bytes | None) -> str | None:
    """install-yomiyasu の事後確認（Spec 5.2 の 4）。失敗の理由を返し、すべて満たせば None。"""
    body = home / ".agents" / "skills" / name
    claude = home / ".claude" / "skills" / name
    shared = home / ".agents" / ".skill-lock.json"
    if body.is_symlink() or not body.is_dir():
        return f"{body} が実ディレクトリでない（symlink かファイル）"
    skill_md = body / "SKILL.md"
    if not skill_md.is_file():
        return f"{skill_md} が読める通常ファイルとして存在しない"
    try:
        with skill_md.open("rb"):
            pass
    except OSError as exc:
        return f"{skill_md} を読めない: {exc}"
    for required in ("scripts", "references"):
        if not (body / required).is_dir():
            return f"{body / required} が無い"
    if not claude.is_symlink():
        return f"{claude} が symlink でない（コピーは実体の更新を追わない）"
    link_value = os.readlink(claude)
    if link_value.startswith("/"):
        return f"{claude} のリンクが絶対パス（{link_value}）"
    resolved = os.path.realpath(os.path.join(os.path.dirname(claude), link_value))
    if resolved != os.path.realpath(body):
        return f"{claude} の解決先（{resolved}）が実体と一致しない"
    temp_lock = temp_state / "skills" / ".skill-lock.json"
    if not temp_lock.exists():
        return "CLI が導入記録を書いていない（XDG_STATE_HOME の一時ディレクトリに記録が無い）"
    new_bytes = temp_lock.read_bytes()
    if original is not None and new_bytes == original:
        return "CLI が導入記録を更新していない（写したバイト列のまま）"
    try:
        value = cast(Json, json.loads(new_bytes))
    except ValueError:
        return "CLI が書いた記録が JSON として読めない"
    if not isinstance(value, dict):
        return "CLI が書いた記録が JSON の object でない"
    skills = value.get("skills")
    if not isinstance(skills, dict) or name not in skills:
        return f"CLI が書いた記録に skills.{name} が無い"
    record = _shared_record(shared, name)
    if record is None:
        return f"反映後の共有の導入記録 {shared} から skills.{name} を読めない"
    if record.get("source") != source:
        return f"反映後の共有の導入記録の skills.{name}.source が {source} でない"
    commit = record.get("commit")
    if not isinstance(commit, str) or commit == "":
        return f"反映後の共有の導入記録の skills.{name}.commit が空か、文字列でない"
    return None


def _warn_leftover_plugin() -> None:
    """残っている yomiyasu プラグインの警告（止めない。終了コードは変えない）。"""
    claude = shutil.which("claude")
    if claude is None:
        _warn("PATH に claude が無く、yomiyasu プラグインの残存を確認できなかった")
        return
    try:
        proc = subprocess.run([claude, "plugin", "list", "--json"], stdout=subprocess.PIPE, text=True)
    except OSError:
        _warn("claude plugin list を実行できず、yomiyasu プラグインの残存を確認できなかった")
        return
    if proc.returncode != 0:
        _warn("claude plugin list が失敗し、yomiyasu プラグインの残存を確認できなかった")
        return
    try:
        plugins = cast(Json, json.loads(proc.stdout))
    except ValueError:
        _warn("claude plugin list の出力を読めず、yomiyasu プラグインの残存を確認できなかった")
        return
    if not isinstance(plugins, list):
        _warn("claude plugin list の出力を読めず、yomiyasu プラグインの残存を確認できなかった")
        return
    for plugin in plugins:
        if not isinstance(plugin, dict):
            continue
        plugin_id = plugin.get("id")
        if isinstance(plugin_id, str) and plugin_id.split("@", 1)[0] == "yomiyasu":
            _warn(
                f"プラグイン {plugin_id} が残っている。claude plugin uninstall {plugin_id} で外す"
                "（マーケットプレイスも消すなら claude plugin marketplace remove yomiyasu）"
            )


def _install_yomiyasu(home: Path) -> int:
    name = "yomiyasu"
    source = SKILL_SOURCES[name]
    retry = "user-skills install-yomiyasu"
    body = home / ".agents" / "skills" / name
    shared = home / ".agents" / ".skill-lock.json"
    detail = _precheck(home, name, source)
    if detail is not None:
        return _failure(source, "事前確認", body, detail, retry)
    original = shared.read_bytes() if shared.exists() else None
    with tempfile.TemporaryDirectory(prefix="user-skills-state-") as state_dir:
        temp_state = Path(state_dir)
        if original is not None:
            (temp_state / "skills").mkdir(parents=True)
            (temp_state / "skills" / ".skill-lock.json").write_bytes(original)
        # Claude Code・Codex の配置先を通常の場所に固定する（任意の HOME・XDG への対応は対象外）。
        env = {k: v for k, v in os.environ.items() if k not in {"CLAUDE_CONFIG_DIR", "CODEX_HOME"}}
        env["XDG_STATE_HOME"] = state_dir
        # 呼び出し元の作業ディレクトリのファイルを読ませないため、空の一時ディレクトリで実行する。
        with tempfile.TemporaryDirectory(prefix="user-skills-cwd-") as cwd_dir:
            try:
                proc = subprocess.run(YOMIYASU_COMMAND, env=env, cwd=cwd_dir, stdout=subprocess.PIPE, text=True)
            except FileNotFoundError:
                return _failure(source, "skills CLI の実行", "npx", "PATH に npx が無い", retry)
            except OSError as exc:
                return _failure(source, "skills CLI の実行", "npx", str(exc), retry)
        # 反映の判定は終了コードと独立。CLI が途中で失敗しても、記録が保たれていれば反映する。
        detail = _protect_lock(home, name, temp_state, original)
        if detail is not None:
            return _failure(source, "導入記録の保護", shared, detail, retry)
        if proc.returncode != 0:
            return _failure(source, "skills CLI の実行", "npx", f"終了コード {proc.returncode}", retry)
        try:
            result = cast(Json, json.loads(proc.stdout))
        except ValueError:
            return _failure(source, "結果の確認", "npx の標準出力", "JSON として読めない", retry)
        if not isinstance(result, list):
            return _failure(source, "結果の確認", "npx の標準出力", "JSON の配列でない", retry)
        if not any(isinstance(entry, dict) and entry.get("name") == name for entry in result):
            return _failure(source, "結果の確認", "npx の標準出力", f"name が {name} の要素が無い", retry)
        for entry in result:
            if not isinstance(entry, dict):
                return _failure(source, "結果の確認", "npx の標準出力", "要素が object でない", retry)
            if entry.get("status") != "installed":
                return _failure(
                    source,
                    "結果の確認",
                    "npx の標準出力",
                    f"status={entry.get('status')!r} error={entry.get('error')!r}",
                    retry,
                )
        detail = _postcheck(home, name, source, temp_state, original)
        if detail is not None:
            return _failure(source, "事後確認", body, detail, retry)
        # 付属の検査（scripts/ の Python）は実行しない。
        _warn_leftover_plugin()
        record = _shared_record(shared, name)
        commit = record.get("commit") if record is not None else None
        if not isinstance(commit, str):
            return _failure(source, "事後確認", shared, "反映後の commit を読めなくなった", retry)
        _info(f"Installed yomiyasu from {source} at commit {commit}")
        return 0


def _guard(home: Path, name: str, command: list[str]) -> int:
    source = SKILL_SOURCES[name]
    retry = "原因を解消してからセットアップか元のコマンドを再実行する"
    detail = _precheck(home, name, source)
    if detail is not None:
        return _failure(source, "事前確認", home / ".agents" / "skills" / name, detail, retry)
    shared = home / ".agents" / ".skill-lock.json"
    original = shared.read_bytes() if shared.exists() else None
    with tempfile.TemporaryDirectory(prefix="user-skills-state-") as state_dir:
        temp_state = Path(state_dir)
        if original is not None:
            (temp_state / "skills").mkdir(parents=True)
            (temp_state / "skills" / ".skill-lock.json").write_bytes(original)
        # 作業ディレクトリは呼び出し元のまま。環境は XDG_STATE_HOME だけ一時ディレクトリへ向ける。
        env = {**os.environ, "XDG_STATE_HOME": state_dir}
        try:
            proc = subprocess.run(command, env=env)
        except FileNotFoundError:
            return _failure(source, "コマンドの実行", command[0], "コマンドが見つからない", retry)
        except OSError as exc:
            return _failure(source, "コマンドの実行", command[0], str(exc), retry)
        detail = _protect_lock(home, name, temp_state, original)
        if detail is not None:
            return _failure(source, "導入記録の保護", shared, detail, retry)
        if proc.returncode != 0:
            return _failure(source, "コマンドの実行", command[0], f"終了コード {proc.returncode}", retry)
        return 0


def main(argv: list[str]) -> int:
    if not argv:
        return _usage("サブコマンドが無い")
    sub = argv[0]
    home_value = os.environ.get("HOME", "")
    if not os.path.isabs(home_value):
        return _error(f"HOME が絶対パスでない（現在: {home_value!r}）")
    home = Path(home_value)
    if sub == "install-yomiyasu":
        if len(argv) != 1:
            return _usage("install-yomiyasu は引数を取らない")
        try:
            return _install_yomiyasu(home)
        except (OSError, ValueError) as exc:
            return _error(f"install-yomiyasu: 想定外のエラー: {exc}")
    if sub == "guard":
        rest = argv[1:]
        if "--" not in rest:
            return _usage("guard には -- が要る: guard <NAME> -- <COMMAND...>")
        separator = rest.index("--")
        names = rest[:separator]
        command = rest[separator + 1 :]
        if len(names) != 1:
            return _usage("guard の -- の前には NAME を 1 つだけ置く")
        name = names[0]
        if name not in SKILL_SOURCES:
            return _usage(f"対応表に無い NAME: {name}")
        if not command:
            return _usage("-- の後のコマンドが空")
        try:
            return _guard(home, name, command)
        except (OSError, ValueError) as exc:
            return _error(f"guard: 想定外のエラー: {exc}")
    return _usage(f"未知のサブコマンド: {sub}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
