"""公開前に commit 範囲または本文を検査する。"""

import argparse
import os
import re
import subprocess
import sys
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Never

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.review_eval.scanner import scan  # noqa: E402
from tools.workspace import WorkspaceError, load_registry  # noqa: E402
from tools.workspace.git import reject_git_location_overrides  # noqa: E402
from tools.workspace.locate import working_root  # noqa: E402

SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


class InvalidInput(Exception):
    pass


class ScanFailed(Exception):
    def __init__(self, status: int = 1) -> None:
        self.status = status


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse の通常の診断は不正な引数の内容をそのまま表示する。
        raise InvalidInput


def git(cwd: Path, *args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL)
    if result.returncode:
        raise InvalidInput
    return result.stdout


def commit_sha(cwd: Path, ref: str) -> str:
    sha = git(cwd, "rev-parse", "--verify", f"{ref}^{{commit}}").removesuffix(b"\n").decode("ascii")
    if not SHA.fullmatch(sha):
        raise InvalidInput
    return sha


def scan_base(cwd: Path, remote: str, branch: str) -> str:
    if any(not value or value.startswith("-") for value in (remote, branch)):
        raise InvalidInput
    git(cwd, "remote", "get-url", remote)
    ref = f"refs/heads/{branch}"
    git(cwd, "check-ref-format", ref)
    lines = git(cwd, "fetch", "--porcelain", "--no-tags", "--refmap=", "--write-fetch-head", remote, ref).splitlines()
    if len(lines) != 1:
        raise InvalidInput
    fields = lines[0].split()
    if len(fields) != 4 or fields[3] != b"FETCH_HEAD":
        raise InvalidInput
    sha = fields[2].decode("ascii")
    if not SHA.fullmatch(sha):
        raise InvalidInput
    return commit_sha(cwd, sha)


def scan_range(cwd: Path, base: str, head: str, extra: list[str]) -> None:
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise InvalidInput
    log_opts = ["--text", "--no-textconv", "--no-color", "--diff-merges=separate", f"{base}..{head}"]
    with TemporaryDirectory() as temp:
        ignore = Path(temp) / "ignore"
        ignore.touch()
        preflight = subprocess.run(
            ["git", "log", "-p", "-U0", *log_opts], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        if preflight.returncode or preflight.stderr:
            raise ScanFailed
        env = os.environ.copy()
        for key in ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML"):
            env.pop(key, None)
        command = [
            "gitleaks",
            "git",
            "--redact",
            "--ignore-gitleaks-allow",
            "--gitleaks-ignore-path",
            str(ignore),
            *extra,
            f"--log-opts={' '.join(log_opts)}",
            ".",
        ]
        print("Scanning commit range with Gitleaks", file=sys.stderr)
        try:
            result = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise ScanFailed from exc
        if result.returncode:
            raise ScanFailed(result.returncode if result.returncode > 0 else 128 - result.returncode)
        print("Gitleaks completed the commit scan with no findings", file=sys.stderr)


def commit_scan(cwd: Path, name: str, remote: str, branch: str, policy: str) -> str:
    registry = load_registry(ROOT / "projects.toml")
    cwd = working_root(registry, cwd, name)
    if policy == "default" and (name != "blog" or not (entry := registry.find_name(name)) or entry.kind != "project"):
        raise InvalidInput
    forbidden = [".gitleaksignore"]
    if policy == "default":
        forbidden.append(".gitleaks.toml")
    if any(os.path.lexists(cwd / filename) for filename in forbidden):
        raise InvalidInput
    base = scan_base(cwd, remote, branch)
    head = commit_sha(cwd, "HEAD")
    with TemporaryDirectory() as temp:
        extra: list[str] = []
        if policy == "default":
            if git(cwd, "ls-tree", "-z", base, "--", ".gitleaks.toml"):
                raise InvalidInput
        else:
            config = Path(temp) / "config.toml"
            config.write_bytes(git(cwd, "show", f"{base}:.gitleaks.toml"))
            extra = ["--config", str(config)]
        scan_range(cwd, base, head, extra)
    return head


def body_scan(cwd: Path, body: Path) -> None:
    if not body.is_absolute() or not body.is_file() or cwd.stat().st_uid != os.geteuid():
        raise InvalidInput
    content = body.read_bytes()
    with TemporaryDirectory(dir=cwd) as temp, chdir(temp):
        result = scan([content], workdir=Path(temp), argv=None, timeout=120)
        if result.failed or result.flagged:
            raise ScanFailed


def main() -> int:
    parser = Parser(allow_abbrev=False, add_help=False)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("commit-scan", "body-scan", "scan-base", "scan-range"):
        cmd = modes.add_parser(mode, allow_abbrev=False, add_help=False)
        cmd.add_argument("--cwd", required=True, type=Path)
        if mode in ("commit-scan", "scan-base"):
            cmd.add_argument("--remote", required=True)
            cmd.add_argument("--branch", required=True)
        if mode == "commit-scan":
            cmd.add_argument("--name", required=True)
            cmd.add_argument("--policy", required=True, choices=("base-config", "default"))
        elif mode == "body-scan":
            cmd.add_argument("--body", type=Path, required=True)
        elif mode == "scan-range":
            cmd.add_argument("base")
            cmd.add_argument("head")
            cmd.add_argument("extra", nargs=argparse.REMAINDER)
    preserve_status = False
    try:
        args = parser.parse_args()
        if Path.cwd() != ROOT or not args.cwd.is_absolute() or not args.cwd.is_dir():
            raise InvalidInput
        if args.mode == "body-scan":
            body_scan(args.cwd, args.body)
        else:
            reject_git_location_overrides()
            if args.mode == "scan-base":
                print(scan_base(args.cwd, args.remote, args.branch))
            elif args.mode == "scan-range":
                preserve_status = True
                scan_range(args.cwd, args.base, args.head, args.extra)
            else:
                print(commit_scan(args.cwd, args.name, args.remote, args.branch, args.policy))
    except InvalidInput, WorkspaceError, UnicodeError:
        print("Invalid scan input or base", file=sys.stderr)
        return 2
    except OSError:
        print("Cannot access scan input or tool", file=sys.stderr)
        return 2
    except ScanFailed as exc:
        print("Secret scan failed or found a secret", file=sys.stderr)
        return exc.status if preserve_status else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
