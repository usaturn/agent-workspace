"""テスト用の projects.toml と、origin を GitHub の URL に向ける fixture。"""

import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

RegistryValue = str | bool | Sequence[Sequence[str]]


def _toml_value(value: RegistryValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    # setup の argv の配列。JSON の文字列の配列の配列は TOML としても正しい
    return json.dumps([list(argv) for argv in value])


def write_registry(
    path: Path, *, workspace_repo: str, projects: Mapping[str, Mapping[str, RegistryValue]] | None = None
) -> Path:
    """ワークスペース（CI 免除）と `projects` の一覧を TOML で書く。値は str・bool・文字列の配列の配列（setup）。"""
    lines = [
        "schema_version = 1",
        "",
        "[workspace]",
        f"repo = {json.dumps(workspace_repo)}",
        'verify = "./scripts/ci/verify-devenv.sh"',
        "ci_required = false",
    ]
    for name, fields in (projects or {}).items():
        lines += ["", f"[projects.{name}]"]
        for key, value in fields.items():
            lines.append(f"{key} = {_toml_value(value)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def point_origin(checkout: Path, *, github_repo: str) -> None:
    """origin を GitHub の URL にし、insteadOf で fetch・push を元の origin（ローカルの bare remote）へ向ける。

    `tools.workspace` は insteadOf を展開しない `remote.origin.url` で判定するので、GitHub の URL で
    登録先を判定しながら、ネットワークを使わずに fetch できる。
    """
    original = _git(checkout, "config", "--get", "remote.origin.url")
    base = original if "://" in original else Path(original).resolve().as_uri()
    url = f"https://github.com/{github_repo}.git"
    _git(checkout, "config", f"url.{base}.insteadOf", url)
    _git(checkout, "remote", "set-url", "origin", url)
