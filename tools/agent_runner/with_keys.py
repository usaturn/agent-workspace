"""ランチャー起動セッションで runner の agent が使う key を補ってから、後ろのコマンドを起動する wrapper。

ランチャー（ccdd など）は ``cc_launcher_unsets`` の key を外してセッションを起動するため、その
セッションから runner を起動すると agent に key が届かない。この wrapper は runner の実効設定
（雛形 + 個人設定）の全 agent の ``env`` から補う名前を決め、未設定・空のものだけを読み元から
補ってから、``--`` の後ろのコマンドを ``os.execvpe`` で起動する。

読み元は shell として実行しない。1 行ずつ静的に解析し、``$`` 展開・コマンド置換・制御構文は
解釈しない。補った名前と読み元だけを stderr に出し、値は出さない。
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / ".devcontainer/agent-runner.toml"
USAGE = "usage: with_keys.py -- <command> [args...]"
# 通常のシェルから起動したときと同じ値を使う名前と、runner が自分で決める名前は補わない。
_SKIPPED_NAMES = frozenset({"HOME", "PATH"})
_PROFILE_NAME = ".zshrc"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner.config import ConfigError, load_config, resolve_config_path  # noqa: E402

# 受け付けるのは NAME=VALUE の形だけ。値は次のどれか。
# - 展開になる $・`・\ を含まない二重引用符の文字列
# - 単一引用符の文字列（shell が展開しないので中身をそのまま使う）
# - 空白・引用符・$・`・\・;・|・&・<・>・(・) を含まない裸の語
# 後ろは空白と # コメントだけを許す。これ以外の行（展開・コマンド置換・複数行など）は無視する。
_ASSIGNMENT = re.compile(
    r"""
    ^[ \t]*
    (?P<export>export[ \t]+)?
    (?P<name>[A-Za-z_][A-Za-z0-9_]*)=
    (?P<value>
        "[^"$`\\]*"
        | '[^']*'
        | [^\s"'$`\\;|&<>()]+
    )
    (?:[ \t]+\#[^\n]*)?
    [ \t]*$
    """,
    re.VERBOSE,
)


def needed_names(template: Path, config: Path) -> set[str]:
    """runner の実効設定の全 agent の env から、HOME・PATH・GIT_* を除いた名前を返す。"""
    loaded = load_config(template, config if config.exists() else None)
    names = {name for agent in loaded.agents.values() for name in agent.env}
    return {name for name in names if name not in _SKIPPED_NAMES and not name.startswith("GIT_")}


def parse_assignments(text: str, *, require_export: bool) -> dict[str, str]:
    """1 行ずつの静的な解析。同じ名前が複数あれば最後の行を使う。"""
    assignments: dict[str, str] = {}
    for line in text.splitlines():
        match = _ASSIGNMENT.match(line)
        if match is None or (require_export and match.group("export") is None):
            continue
        value = match.group("value")
        if value[:1] in {'"', "'"}:
            value = value[1:-1]
        assignments[match.group("name")] = value
    return assignments


def fill_environment(
    environ: Mapping[str, str],
    names: set[str],
    sources: Sequence[Path],
) -> tuple[dict[str, str], list[tuple[str, Path]]]:
    """未設定・空の名前だけを、先の読み元を優先して補う。

    戻り値は補った後の環境と、（補った名前, 読み元）の一覧。読めない読み元はパスだけを
    stderr に出して次へ進む。
    """
    environment = dict(environ)
    origins: list[tuple[str, Path]] = []
    pending = {name for name in names if not environment.get(name)}
    for source in sources:
        if not pending:
            break
        try:
            text = source.read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        except OSError, UnicodeDecodeError:
            print(f"with_keys: cannot read {source}", file=sys.stderr)
            continue
        # keys.env は export の有無を問わない。~/.zshrc は通常のシェルの子にも渡る export だけを読む。
        assignments = parse_assignments(text, require_export=source.name == _PROFILE_NAME)
        for name, value in assignments.items():
            # 値が空の行は補ったことにしない。次の読み元の値を使えるようにする。
            if name in pending and value:
                environment[name] = value
                origins.append((name, source))
                pending.discard(name)
    return environment, origins


def _report(origins: Sequence[tuple[str, Path]]) -> None:
    """補った名前と読み元だけを 1 行で出す（値は出さない）。"""
    grouped: dict[Path, list[str]] = {}
    for name, source in origins:
        grouped.setdefault(source, []).append(name)
    details = "; ".join(f"{', '.join(names)} from {source}" for source, names in grouped.items())
    print(f"with_keys: filled {details}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--" not in arguments:
        print(USAGE, file=sys.stderr)
        return 2
    command = arguments[arguments.index("--") + 1 :]
    if not command:
        print(USAGE, file=sys.stderr)
        return 2
    config = resolve_config_path()
    try:
        names = needed_names(TEMPLATE, config)
    except ConfigError as error:
        print(error, file=sys.stderr)
        return 2
    environment, origins = fill_environment(
        os.environ,
        names,
        (config.parent / "keys.env", Path.home() / _PROFILE_NAME),
    )
    if origins:
        _report(origins)
    os.execvpe(command[0], command, environment)


if __name__ == "__main__":
    raise SystemExit(main())
