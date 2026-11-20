"""危険な最小再現の前準備（fake kit）を作り、実行前に解決先を検査する guard helper（Issue #903）。

レビュー検証で「fake のつもりで実 gh が解決される」偶発的な誤経路を対象にする。
前準備が不成立なら外部操作へ進む前に止まり、kit dir が無いときはディレクトリ生成も
preflight.json の書き込みも行わない（パスの打ち間違い後に stray ディレクトリを残さない）。

使い方（worktree root から）:
    uv run --project tools/devenv --locked python .agents/scripts/fake_preflight.py prepare --kit-dir NEW_DIR
    uv run --project tools/devenv --locked python .agents/scripts/fake_preflight.py check --kit-dir DIR
    uv run --project tools/devenv --locked python .agents/scripts/fake_preflight.py run --kit-dir DIR -- ARGV...

runner 経路の確認は CLI の check ではなく check_runner_child_env() を run_workflow と
同じプロセスから import して呼ぶ（別プロセスの起動時環境は呼び出し元と食い違い得るため）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.agent_runner.config import ConfigError, check_depth  # noqa: E402
from tools.agent_runner.environ import literal_environ  # noqa: E402
from tools.agent_runner.models import Config  # noqa: E402
from tools.agent_runner.runner import agent_environment  # noqa: E402

# runner の secret_values() と同じ規則（大文字小文字を区別しない）。
CREDENTIAL_PATTERN = re.compile(r"SECRET|TOKEN|CREDENTIAL|PASSWORD|API_KEY", re.IGNORECASE)
# credential 様名に加えて除去・検査する名前。
STRIPPED_NAMES = frozenset({"SSH_AUTH_SOCK", "GH_CONFIG_DIR", "XDG_CONFIG_HOME"})

# kit の bin/fake-gh の実体。__PYTHON__ を絶対パスの Python に置換して書き出す。
# 呼出し記録はスクリプト自身の解決パスから kit の位置を求める（argv[0] の表記に依存しない）。
# method/action の分類は document 6 節の規則（明示 method・api の暗黙 POST・非 api の書込み動詞）に従う。
# ネットワーク・実 credential は使わず、synthetic な応答だけを返す。
FAKE_GH_SOURCE = r"""#!__PYTHON__
import fcntl
import json
import os
import sys
from pathlib import Path


# 非 api サブコマンドの書込み動詞（第 2 トークン）。これ以外は読取りとして扱う。
# 一般形に対する best-effort であり、列挙外の動詞は read になる（document 6 節の限界）。
WRITE_VERBS = {
    "create", "comment", "edit", "delete", "close", "reopen", "merge",
    "review", "rerun", "run", "set", "ready", "pin", "unpin", "transfer",
    "rename", "upload", "lock", "unlock", "dismiss", "develop", "restore",
}
# gh api のフィールド指定。明示 method が無いときは暗黙 POST を意味する。
FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
# method 指定フラグ。値は method そのもの。
METHOD_FLAGS = ("-X", "--method")
# 次のトークンを値として取るフラグ。値は分類の対象にしない
# （--body -XGET や -H -Foo を method / field 指定と誤解釈しないため）。
VALUE_FLAGS = METHOD_FLAGS + FIELD_FLAGS + (
    "-H", "--header", "-q", "--jq", "-t", "--template", "-b", "--body",
    "-R", "--repo", "--hostname", "--title", "--assignee", "--label",
    "--milestone", "--reviewer", "--base", "--head",
)


def _scan(argv: list[str]) -> tuple[str, bool]:
    # 索引付きで走査し、値トークンを除外して (明示 method, field 指定の有無) を返す。
    # 結合形（-XPOST / -X=POST / -fKEY=VALUE / --method= など）は現行どおり受理する。
    # method 指定が複数あるときはトークン順で最初のものを優先する。
    method = ""
    has_field = False
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in METHOD_FLAGS:
            if not method and index + 1 < len(argv):
                method = argv[index + 1].upper()
            index += 2  # 値トークンをスキップする。
            continue
        if token.startswith("--method="):
            if not method:
                method = token.split("=", 1)[1].upper()
        elif token.startswith("-X") and len(token) > 2:
            # 結合形（-XPOST / -X=POST）。
            if not method:
                method = token[2:].lstrip("=").upper()
        elif token in FIELD_FLAGS:
            has_field = True
            index += 2  # 値トークンをスキップする。
            continue
        elif token.startswith(("--field=", "--raw-field=", "--input=")):
            has_field = True
        elif len(token) > 2 and token[0] == "-" and token[1] in "fF":
            # 短縮形の結合（-fKEY=VALUE / -FKEY=VALUE）。
            has_field = True
        elif token in VALUE_FLAGS:
            index += 2  # 値トークンをスキップする。
            continue
        index += 1
    return method, has_field


def _method(argv: list[str]) -> str:
    explicit, has_field = _scan(argv)
    if explicit:
        return explicit
    if argv and argv[0] == "api":
        return "POST" if has_field else "GET"
    if len(argv) > 1 and argv[1] in WRITE_VERBS:
        return "POST"
    return "GET"


def main() -> int:
    argv = sys.argv[1:]
    method = _method(argv)
    write = method not in {"GET", "HEAD", "OPTIONS"}
    record = {
        "fake": True,
        "method": method,
        "action": "write" if write else "read",
        "argv": argv,
        "pid": os.getpid(),
    }
    log = Path(__file__).resolve().parent.parent / "fake-gh-calls.jsonl"
    with log.open("a", encoding="utf-8") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    response = {
        "fake": True,
        "method": method,
        "action": "write" if write else "read",
        "synthetic_update": write,
        "items": [] if write else ["synthetic-comment"],
    }
    print(json.dumps(response, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


class EnvCheck(BaseModel):
    """子 env 1 つ分の検査結果。failures は短いコードのみで、秘密値や環境変数の値は書かない。"""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    ok: bool
    failures: list[str]
    gh_resolved: str | None
    gh_target: str | None
    child_path: str
    child_home: str | None
    child_env_names: list[str]


class CheckResult(BaseModel):
    """check / run / check_runner_child_env 共通の結果。kit dir が存在するときだけ preflight.json に書く。"""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    ok: bool
    mode: Literal["oneshot", "runner"]
    kit_dir: str
    checks: dict[str, EnvCheck]


class _InputError(Exception):
    """引数の形の不備（exit 2）。メッセージは短いコードで、値を含めない。"""


def prepare_kit(kit_dir: Path) -> dict[str, str]:
    """存在しない kit_dir に fake kit を作る。既存パス（symlink 含む）は拒否して上書きしない。

    kit_dir は呼び出し時の cwd で絶対化し、kit 内のパスと戻り値を cwd に依存しない絶対パスにする。
    """
    if os.path.lexists(kit_dir):
        raise _InputError("kit_exists")
    kit_dir = kit_dir.resolve()
    bin_dir = kit_dir / "bin"
    home = kit_dir / "home"
    # exist_ok なしの mkdir は既存ディレクトリと dangling symlink の両方を拒否する。
    bin_dir.mkdir(parents=True)
    home.mkdir()
    fake_gh = bin_dir / "fake-gh"
    python = str(Path(sys.executable).resolve())
    fake_gh.write_text(FAKE_GH_SOURCE.replace("__PYTHON__", python), encoding="utf-8")
    fake_gh.chmod(0o755)
    gh = bin_dir / "gh"
    # realpath 検査と gh 名の shadow のため symlink であること（copy では realpath 比較が失敗する）。
    gh.symlink_to("fake-gh")
    return {
        "kit_dir": str(kit_dir),
        "fake_gh": str(fake_gh),
        "gh": str(gh),
        "home": str(home),
        "calls_log": str(kit_dir / "fake-gh-calls.jsonl"),
    }


def build_oneshot_env(kit_dir: Path) -> dict[str, str]:
    """一般 fake 試験のワンショット env を構成する（check 既定・run 共通）。

    base は起動時環境（runner と同じ source）。kit bin を PATH 先頭に置いて gh を shadow し、
    HOME は kit の空 home に向ける。credential 様名と STRIPPED_NAMES は除去する。
    AGENT_RUNNER_DEPTH と LANG / LC_ALL は base の値を保持する。
    """
    base = literal_environ()
    env = {
        name: value
        for name, value in base.items()
        if not CREDENTIAL_PATTERN.search(name) and name not in STRIPPED_NAMES
    }
    env["PATH"] = str(kit_dir / "bin") + os.pathsep + base.get("PATH", os.defpath)
    env["HOME"] = str(kit_dir / "home")
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def check_env(child_env: Mapping[str, str], kit_dir: Path) -> EnvCheck:
    """子 env の解決先を検査する。kit dir が無いときは不成立とし、ディレクトリ生成・書き込みはしない。"""
    child_path = child_env.get("PATH", "")
    child_home = child_env.get("HOME")
    env_names = sorted(child_env)
    if not kit_dir.is_dir():
        return EnvCheck(
            ok=False,
            failures=["kit_missing"],
            gh_resolved=None,
            gh_target=None,
            child_path=child_path,
            child_home=child_home,
            child_env_names=env_names,
        )

    failures: list[str] = []
    fake_gh = kit_dir / "bin" / "fake-gh"
    expected_gh = kit_dir / "bin" / "gh"

    # gh が kit の bin/gh に解決され、その realpath が kit の bin/fake-gh と一致すること。
    resolved = shutil.which("gh", path=child_path)
    gh_target = os.path.realpath(resolved) if resolved is not None else None
    if resolved is None or Path(resolved).resolve() != expected_gh.resolve():
        failures.append("gh_resolution")
    elif gh_target != os.path.realpath(fake_gh):
        failures.append("gh_symlink")
    # import 経由の cwd 依存な相対解決を ok にしない防御（入口の kit 絶対化で保証される）。
    if resolved is not None and not Path(resolved).is_absolute():
        failures.append("gh_not_absolute")

    # fake-gh が実行可能で、shebang が絶対パスの Python であること。
    if not (fake_gh.is_file() and os.access(fake_gh, os.X_OK)):
        failures.append("fake_gh_exec")
    first_line = ""
    try:
        with fake_gh.open("r", encoding="utf-8") as stream:
            first_line = stream.readline()
    except OSError:
        pass
    interpreter = first_line[2:].strip().split(" ")[0] if first_line.startswith("#!") else ""
    if not interpreter or not Path(interpreter).is_absolute():
        failures.append("fake_gh_shebang")

    # 子 HOME が kit の空 home を指すこと。
    home = kit_dir / "home"
    if child_home != str(home) or not home.is_dir():
        failures.append("home")
    elif any(home.iterdir()):
        failures.append("home_not_empty")
    if child_home is not None and not Path(child_home).is_absolute():
        failures.append("home_not_absolute")

    # credential 様名・STRIPPED_NAMES が子 env に残っていないこと（名前の検査。値は出力しない）。
    if any(CREDENTIAL_PATTERN.search(name) or name in STRIPPED_NAMES for name in child_env):
        failures.append("credential_name")

    return EnvCheck(
        ok=not failures,
        failures=failures,
        gh_resolved=resolved,
        gh_target=gh_target,
        child_path=child_path,
        child_home=child_home,
        child_env_names=env_names,
    )


def _write_preflight(kit_dir: Path, result: CheckResult) -> None:
    """kit dir が存在するときだけ preflight.json に結果を書く（kit_missing で dir を作らない）。"""
    if kit_dir.is_dir():
        (kit_dir / "preflight.json").write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")


def check_runner_child_env(
    config: Config,
    workflow: str,
    kit_dir: Path,
    environment: Mapping[str, str] | None = None,
) -> CheckResult:
    """run_workflow を呼ぶのと同じプロセスから import して使う runner 子 env の確認。

    呼び出し元の起動時環境と run_workflow に渡すのと同じ Config・workflow・environment override を受け取り、
    workflow の全 assignment（全 role の一次担当 + fallback、self を除く）の子 env を runner の
    agent_environment で再構成して検査する。不成立なら呼び出し側は run_workflow を呼ばない。
    深度の検査に失敗した場合は、子の件数にかかわらず不成立になる。
    """
    # 呼び出し時の cwd で絶対化し、検査と preflight.json の kit_dir を cwd に依存しない絶対パスにする。
    kit_dir = kit_dir.resolve()
    depth = 0
    depth_failed = False
    try:
        # runner 自身の gate をそのまま使う（MAX_DEPTH 以上と不正値で失敗）。
        depth = check_depth()
    except ConfigError:
        depth_failed = True

    ambient = {**literal_environ(), **(environment or {})}
    assignments = config.workflows[workflow].assignments
    agent_ids = list(
        dict.fromkeys(
            agent_id
            for assignment in assignments.values()
            for agent_id in (*assignment.agents, *assignment.fallback)
            if agent_id != "self"
        )
    )

    checks: dict[str, EnvCheck] = {}
    for agent_id in agent_ids:
        # runner の agent_environment で子 env を作る（PATH は os.defpath 始まり・allowlist は
        # Config から・GIT_* 除外・runner を動かす venv の bin を PATH から外す）。
        # depth は runner と同じく呼び出し元 + 1 を足す。
        child = agent_environment(ambient, config.agents[agent_id])
        child["AGENT_RUNNER_DEPTH"] = str(depth + 1)
        if depth_failed:
            checks[agent_id] = EnvCheck(
                ok=False,
                failures=["depth"],
                gh_resolved=None,
                gh_target=None,
                child_path=child["PATH"],
                child_home=child.get("HOME"),
                child_env_names=sorted(child),
            )
        else:
            checks[agent_id] = check_env(child, kit_dir)

    result = CheckResult(
        ok=not depth_failed and all(check.ok for check in checks.values()),
        mode="runner",
        kit_dir=str(kit_dir),
        checks=checks,
    )
    _write_preflight(kit_dir, result)
    return result


def _check(kit_dir: Path) -> int:
    """CLI check: ワンショット env で検査し、結果 JSON を stdout へ。exit 0=ok / 1=不成立。"""
    child_env = build_oneshot_env(kit_dir)
    check = check_env(child_env, kit_dir)
    result = CheckResult(ok=check.ok, mode="oneshot", kit_dir=str(kit_dir), checks={"oneshot": check})
    print(result.model_dump_json())
    _write_preflight(kit_dir, result)
    return 0 if check.ok else 1


def _run(kit_dir: Path, command: list[str]) -> int:
    """CLI run: check が ok のときだけ ARGV をワンショット env で実行する（実 CLI へ fallback しない）。"""
    if not command:
        raise _InputError("missing_command")
    child_env = build_oneshot_env(kit_dir)
    check = check_env(child_env, kit_dir)
    result = CheckResult(ok=check.ok, mode="oneshot", kit_dir=str(kit_dir), checks={"oneshot": check})
    _write_preflight(kit_dir, result)
    if not check.ok:
        # 拒否時も結果 JSON を stdout に出す（ガードの停止と子の終了コードを区別するため）。
        print(json.dumps({"executed": False, "ok": False, "exit_code": None}))
        return 1
    # cwd・stdout・stderr は継承する。
    completed = subprocess.run(command, env=child_env, check=False)
    # 子出力が末尾改行なしでも行境界を保証する（改行で終われば空行を挟む）。最終行は常に結果 JSON。
    print()
    print(json.dumps({"executed": True, "ok": True, "exit_code": completed.returncode}))
    return completed.returncode


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fake_preflight",
        description="fake kit の準備と、実行前の解決先検査（Issue #903）",
    )
    sub = parser.add_subparsers(dest="command_name", required=True)
    prepare = sub.add_parser("prepare", help="存在しない kit dir に fake kit を作る")
    prepare.add_argument("--kit-dir", required=True, type=Path)
    check = sub.add_parser("check", help="ワンショット env の解決先を検査する")
    check.add_argument("--kit-dir", required=True, type=Path)
    run = sub.add_parser("run", help="検査が ok のときだけ ARGV をワンショット env で実行する")
    run.add_argument("--kit-dir", required=True, type=Path)
    run.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI の入口。exit 0=ok / 1=不成立 / 2=引数の形の不備・入出力エラー。"""
    args = _build_parser().parse_args(argv)
    try:
        kit_dir: Path = args.kit_dir
        if args.command_name == "prepare":
            print(json.dumps(prepare_kit(kit_dir), ensure_ascii=False))
            return 0
        # 相対 kit は呼び出し時の cwd で絶対化し、子へ渡す PATH/HOME を常に絶対パスにする。
        kit_dir = kit_dir.resolve()
        if args.command_name == "check":
            return _check(kit_dir)
        command: list[str] = list(args.command)
        # argparse.REMAINDER は先頭の -- を残すため取り除く。
        if command and command[0] == "--":
            command = command[1:]
        return _run(kit_dir, command)
    except _InputError:
        print("fake_preflight: input_error", file=sys.stderr)
        return 2
    except ValidationError:
        print("fake_preflight: validation_error", file=sys.stderr)
        return 2
    except OSError:
        # 例外の詳細（値を含み得る）は stderr に出さない。
        print("fake_preflight: io_error", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
