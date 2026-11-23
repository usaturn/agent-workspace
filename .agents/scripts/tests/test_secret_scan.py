"""本文検査が、呼び出し元の設定で検査を省略しないことを確かめる。"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_body_scanner_checks_all_bytes_in_private_scratch(tmp_path: Path) -> None:
    body = tmp_path / "引用' と改行\n.md"
    body.write_bytes("冒頭\n本文の末尾".encode())
    scanner = tmp_path / "gitleaks"
    scanner.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "cwd = Path.cwd()\n"
        "source = Path(sys.argv[2])\n"
        "report = Path(sys.argv[sys.argv.index('--report-path') + 1])\n"
        "if cwd.parent == Path(os.environ['SCRATCH']) and cwd in source.parents:\n"
        "    for file in source.iterdir():\n"
        "        if file.read_bytes() == Path(os.environ['BODY']).read_bytes():\n"
        "            (cwd.parent / 'inspected').touch()\n"
        "            report.write_text(json.dumps([{'File': str(file)}]))\n"
        "            sys.exit(99)\n"
        "report.write_text('[]')\n"
    )
    scanner.chmod(0o700)
    result = subprocess.run(
        [sys.executable, ROOT / ".agents/scripts/secret_scan.py", "body-scan", "--cwd", tmp_path, "--body", body],
        cwd=ROOT,
        capture_output=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "SCRATCH": str(tmp_path), "BODY": str(body)},
    )
    assert result.returncode == 1
    assert (tmp_path / "inspected").is_file()
    assert not result.stdout
    assert body.read_bytes() not in result.stderr


def test_body_scan_rejects_help_without_scanning() -> None:
    result = subprocess.run(
        [sys.executable, ROOT / ".agents/scripts/secret_scan.py", "body-scan", "--help"],
        cwd=ROOT,
        capture_output=True,
    )
    assert result.returncode == 2
    assert not result.stdout
