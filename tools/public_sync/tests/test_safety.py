from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest

from tools.public_sync.safety import (
    ScannerUnavailableError,
    SecretLeakError,
    config_path,
    scan_generated_tree,
    scanner_environment,
)


def _config(tmp_path: Path) -> Path:
    path = tmp_path / "gitleaks.toml"
    path.write_text('title = "test"\n\n[extend]\nuseDefault = true\n')
    return path


def test_scan_uses_redacted_directory_mode_with_pinned_config(tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []
    config = _config(tmp_path)
    target = tmp_path / "tree"
    target.mkdir()

    def runner(args: tuple[str, ...], _env: Mapping[str, str]) -> int:
        calls.append(args)
        return 0

    scan_generated_tree(target, config, runner=runner)
    assert calls == [
        (
            "gitleaks",
            "dir",
            "--redact",
            "--config",
            str(config.resolve()),
            str(target.resolve()),
        )
    ]


def test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one(tmp_path: Path) -> None:
    """Regression: a .gitleaks.toml inside the scanned tree must not be consulted."""
    config = _config(tmp_path)
    target = tmp_path / "tree"
    target.mkdir()
    (target / ".gitleaks.toml").write_text('title = "tree-supplied"\n')
    seen: list[tuple[str, ...]] = []

    def runner(args: tuple[str, ...], _env: Mapping[str, str]) -> int:
        seen.append(args)
        return 0

    scan_generated_tree(target, config, runner=runner)
    args = seen[0]
    assert "--config" in args
    assert args[args.index("--config") + 1] == str(config.resolve())


def test_scan_drops_gitleaks_config_from_the_child_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITLEAKS_CONFIG", str(tmp_path / "permissive.toml"))
    monkeypatch.setenv("PATH_SENTINEL_FOR_TEST", "kept")
    config = _config(tmp_path)
    target = tmp_path / "tree"
    target.mkdir()
    seen: list[Mapping[str, str]] = []

    def runner(_args: tuple[str, ...], env: Mapping[str, str]) -> int:
        seen.append(env)
        return 0

    scan_generated_tree(target, config, runner=runner)
    assert "GITLEAKS_CONFIG" not in seen[0]
    assert seen[0]["PATH_SENTINEL_FOR_TEST"] == "kept"


def test_scanner_environment_removes_only_the_config_override() -> None:
    scrubbed = scanner_environment({"GITLEAKS_CONFIG": "/evil.toml", "HOME": "/home/test"})
    assert scrubbed == {"HOME": "/home/test"}


def test_config_path_points_at_the_parent_owned_file(tmp_path: Path) -> None:
    assert config_path(tmp_path) == tmp_path / "sync" / "gitleaks.toml"


def test_scan_missing_config_fails_closed(tmp_path: Path) -> None:
    target = tmp_path / "tree"
    target.mkdir()

    def runner(_args: tuple[str, ...], _env: Mapping[str, str]) -> int:  # pragma: no cover - must not run
        raise AssertionError("gitleaks must not be invoked without a configuration")

    with pytest.raises(ScannerUnavailableError, match="configuration missing"):
        scan_generated_tree(target, tmp_path / "absent.toml", runner=runner)


def test_scan_rejects_a_secret_result(tmp_path: Path) -> None:
    with pytest.raises(SecretLeakError):
        scan_generated_tree(tmp_path, _config(tmp_path), runner=lambda _args, _env: 1)


def test_scan_missing_executable_raises_unavailable(tmp_path: Path) -> None:
    def runner(_args: tuple[str, ...], _env: Mapping[str, str]) -> int:
        raise FileNotFoundError("gitleaks")

    with pytest.raises(ScannerUnavailableError):
        scan_generated_tree(tmp_path, _config(tmp_path), runner=runner)


def test_scan_unexpected_exit_raises_unavailable(tmp_path: Path) -> None:
    with pytest.raises(ScannerUnavailableError):
        scan_generated_tree(tmp_path, _config(tmp_path), runner=lambda _args, _env: 2)


def test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree(tmp_path: Path) -> None:
    """End-to-end: the real scanner must still exit 1 when the tree ships a permissive config."""
    if shutil.which("gitleaks") is None:
        pytest.skip("gitleaks is not installed")

    config = _config(tmp_path)
    target = tmp_path / "tree"
    target.mkdir()
    (target / "leak.py").write_text('AWS_KEY = "AKIAIMNOJVGFDXXXE4OA"\n')
    (target / ".gitleaks.toml").write_text(
        'title = "tree-supplied"\n\n[[rules]]\nid = "nothing"\ndescription = "matches nothing"\nregex = '
        "'''zzzzzzzznevermatchzzzzzzzz'''\n"
    )

    with pytest.raises(SecretLeakError):
        scan_generated_tree(target, config)
