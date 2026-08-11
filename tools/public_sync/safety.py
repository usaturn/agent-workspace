from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

Runner = Callable[[tuple[str, ...]], int]


class SecretLeakError(RuntimeError):
    """Gitleaks found a secret in a generated tree."""


class ScannerUnavailableError(RuntimeError):
    """The pinned Gitleaks executable cannot be run."""


def subprocess_runner(args: tuple[str, ...]) -> int:
    """Run *args* and return the process exit code.

    Raises ``ScannerUnavailableError`` when the executable cannot be started.
    """
    try:
        result = subprocess.run(
            list(args),
            check=False,
            capture_output=True,
        )
    except FileNotFoundError as error:
        raise ScannerUnavailableError(f"gitleaks executable not found: {args[0]!r}") from error
    except OSError as error:
        raise ScannerUnavailableError(f"failed to run gitleaks: {error}") from error
    return int(result.returncode)


def scan_generated_tree(path: Path, runner: Runner = subprocess_runner) -> None:
    """Scan a generated tree with redacted Gitleaks directory mode.

    Succeeds on exit code 0. Exit code 1 raises ``SecretLeakError``. Missing
    or otherwise unusable scanners raise ``ScannerUnavailableError``.
    """
    target = path.resolve()
    args = ("gitleaks", "dir", "--redact", str(target))
    try:
        code = runner(args)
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
