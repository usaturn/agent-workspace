from __future__ import annotations

from pathlib import Path

import pytest

from tools.public_sync.safety import (
    ScannerUnavailableError,
    SecretLeakError,
    scan_generated_tree,
)


def test_scan_uses_redacted_directory_mode(tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []

    def runner(args: tuple[str, ...]) -> int:
        calls.append(args)
        return 0

    scan_generated_tree(tmp_path, runner=runner)
    assert calls == [("gitleaks", "dir", "--redact", str(tmp_path.resolve()))]


def test_scan_rejects_a_secret_result(tmp_path: Path) -> None:
    with pytest.raises(SecretLeakError):
        scan_generated_tree(tmp_path, runner=lambda _args: 1)


def test_scan_missing_executable_raises_unavailable(tmp_path: Path) -> None:
    def runner(_args: tuple[str, ...]) -> int:
        raise FileNotFoundError("gitleaks")

    with pytest.raises(ScannerUnavailableError):
        scan_generated_tree(tmp_path, runner=runner)


def test_scan_unexpected_exit_raises_unavailable(tmp_path: Path) -> None:
    with pytest.raises(ScannerUnavailableError):
        scan_generated_tree(tmp_path, runner=lambda _args: 2)
