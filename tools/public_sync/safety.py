from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath

Runner = Callable[[tuple[str, ...], Mapping[str, str]], int]

# Parent-owned scanner configuration, relative to the parent repository root.
CONFIG_RELATIVE_PATH = PurePosixPath("sync/gitleaks.toml")

# Gitleaks resolves config as --config -> $GITLEAKS_CONFIG -> .gitleaks.toml at
# the scan root -> embedded default. The scan root is attacker-controlled for
# export, so the config is pinned explicitly and this variable is dropped from
# the child environment.
_CONFIG_ENV_VAR = "GITLEAKS_CONFIG"


class SecretLeakError(RuntimeError):
    """Gitleaks found a secret in a generated tree."""


class ScannerUnavailableError(RuntimeError):
    """The pinned Gitleaks executable cannot be run."""


def config_path(parent: Path) -> Path:
    """Return the parent-owned Gitleaks configuration path for *parent*."""
    return parent.joinpath(*CONFIG_RELATIVE_PATH.parts)


def scanner_environment(environ: Mapping[str, str] | None = None) -> Mapping[str, str]:
    """Return *environ* without the variable that could override --config."""
    source = os.environ if environ is None else environ
    return {key: value for key, value in source.items() if key != _CONFIG_ENV_VAR}


def subprocess_runner(args: tuple[str, ...], env: Mapping[str, str]) -> int:
    """Run *args* with *env* and return the process exit code.

    Raises ``ScannerUnavailableError`` when the executable cannot be started.
    """
    try:
        result = subprocess.run(
            list(args),
            check=False,
            capture_output=True,
            env=dict(env),
        )
    except FileNotFoundError as error:
        raise ScannerUnavailableError(f"gitleaks executable not found: {args[0]!r}") from error
    except OSError as error:
        raise ScannerUnavailableError(f"failed to run gitleaks: {error}") from error
    return int(result.returncode)


def scan_generated_tree(
    path: Path,
    config: Path,
    runner: Runner = subprocess_runner,
) -> None:
    """Scan a generated tree with redacted Gitleaks directory mode.

    *config* is the parent-owned Gitleaks configuration; it is passed with
    ``--config`` and ``GITLEAKS_CONFIG`` is removed from the child environment
    so neither the scanned tree nor the ambient environment can weaken the
    ruleset. A missing configuration fails closed.

    Succeeds on exit code 0. Exit code 1 raises ``SecretLeakError``. Missing
    or otherwise unusable scanners raise ``ScannerUnavailableError``.
    """
    target = path.resolve()
    config_abs = config.resolve()
    if not config_abs.is_file():
        raise ScannerUnavailableError(f"gitleaks configuration missing: {config_abs}")

    args = ("gitleaks", "dir", "--redact", "--config", str(config_abs), str(target))
    try:
        code = runner(args, scanner_environment())
    except ScannerUnavailableError:
        raise
    except FileNotFoundError as error:
        raise ScannerUnavailableError(f"gitleaks executable not found while scanning {target}") from error
    except OSError as error:
        raise ScannerUnavailableError(f"failed to run gitleaks while scanning {target}: {error}") from error

    if code == 0:
        return
    if code == 1:
        raise SecretLeakError(f"gitleaks found a secret in {target}")
    raise ScannerUnavailableError(f"gitleaks exited with status {code} while scanning {target}")
