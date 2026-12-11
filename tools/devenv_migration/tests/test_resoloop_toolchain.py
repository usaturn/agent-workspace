"""Flux の系列が合わないときに、導入済みの ResoLoop を保つ。"""

import json
import os
import shlex
import subprocess
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[3] / ".devcontainer/install-resoloop-toolchain.bash"


def test_incompatible_flux_preserves_resoloop(tmp_path: Path) -> None:
    source = tmp_path / "repo"
    series = "1.9"
    actual = "1.11.0"
    flux = source / "src/RLoop.Flux/FluxCompatibility.cs"
    cli = source / "src/RLoop.Cli/RLoop.Cli.csproj"
    flux.parent.mkdir(parents=True)
    cli.parent.mkdir(parents=True)
    flux.write_text(f'public const string SupportedSeries = "{series}";\n')
    cli.write_text("<Version>0.2.0</Version>\n")
    for args in (["init", "-qb", "main"], ["add", "src"], ["commit", "-qm", "fixture"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=source,
            check=True,
        )

    home = tmp_path / "home"
    record = home / ".local/state/resoloop-toolchain/resoloop"
    record.parent.mkdir(parents=True)
    previous = "source=git\npackage_version=0.2.0\ncli_version=0.2.0\n"
    record.write_text(previous)
    tools = home / ".dotnet/tools"
    tools.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fixture = tmp_path / INSTALLER.name
    fixture.write_text(
        INSTALLER.read_text().replace(
            "readonly BIN_DIR=/usr/local/bin", f"readonly BIN_DIR={shlex.quote(str(bin_dir))}"
        )
    )
    index = json.dumps({"resources": [{"@type": "SearchQueryService/3.5.0", "@id": "https://local.invalid/query"}]})
    response = json.dumps({"data": [{"id": "Papaltine.FluxSDK", "version": actual}]})
    commands = {
        tools / "flux-sdk": f'echo "Flux SDK Version: {actual}+fixture"\nexit 2',
        bin_dir / "curl": f"""case "$*" in
    *index.json*) echo {shlex.quote(index)} ;;
    *) echo {shlex.quote(response)} ;;
esac""",
        bin_dir / "sudo": 'exec "$@"',
        bin_dir / "blender": 'if [ "$1" = --version ]; then echo "Blender fixture"; fi',
        bin_dir / "dotnet": """case "$*" in
    --list-sdks) printf '%s\\n' '10.0.204 [sdk]' '10.0.405 [sdk]' '11.0.101 [sdk]' ;;
    --list-runtimes) echo 'Microsoft.NETCore.App 11.0.1 [runtime]' ;;
    'tool list --global') echo "Papaltine.FluxSDK $FAKE_FLUX_VERSION flux-sdk" ;;
    'tool update --global ResoLoop '*) touch "$HOME/resoloop-replaced" ;;
esac""",
    }
    for path, body in commands.items():
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    result = subprocess.run(
        ["bash", str(fixture)],
        cwd=tmp_path,
        env={
            "HOME": str(home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_FLUX_VERSION": actual,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{source.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/usaturn/resoloop.git",
            "GIT_CONFIG_NOSYSTEM": "1",
        },
        capture_output=True,
        text=True,
    )
    assert not (home / "resoloop-replaced").exists()
    assert record.read_text() == previous
    assert result.returncode != 0
    assert series in result.stdout and actual in result.stdout
