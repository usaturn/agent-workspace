"""Exercise the read-only Issue resolver against real Git checkouts and a gh boundary double."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.test_support.registry import write_registry

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "resolve_issue.py"


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    root = tmp_path / "checkout"
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    subprocess.run(
        ["git", "-C", str(root), "remote", "add", "origin", "https://github.com/usaturn/maatlog-poc.git"],
        check=True,
    )
    return root


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    return write_registry(
        root / "projects.toml",
        workspace_repo="usaturn/maatlog-poc",
        projects={"maatlog": {"repo": "usaturn/maatlog", "path": "public", "verify": "./scripts/ci/verify.sh"}},
    )


@pytest.fixture
def gh_stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "if args[:3] != ['issue', 'view', '42'] or '--repo' not in args:\n"
        "    sys.exit(64)\n"
        "repo = args[args.index('--repo') + 1]\n"
        "if repo != os.environ['EXPECTED_REPO']:\n"
        "    sys.exit(65)\n"
        "if os.environ.get('GH_FAIL'):\n"
        "    print('HTTP 404: not found', file=sys.stderr)\n"
        "    sys.exit(1)\n"
        "print(os.environ['GH_RESPONSE'])\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    set_response(monkeypatch, "usaturn/maatlog-poc")


def set_response(
    monkeypatch: pytest.MonkeyPatch,
    repo: str,
    *,
    state: str = "OPEN",
    kind: str = "issues",
    number: int = 42,
    url: str | None = None,
) -> None:
    monkeypatch.setenv("EXPECTED_REPO", repo)
    monkeypatch.setenv(
        "GH_RESPONSE",
        json.dumps(
            {
                "number": number,
                "title": "Fix a regression",
                "body": "Keep unrelated work intact.",
                "state": state,
                "url": url if url is not None else f"https://github.com/{repo}/{kind}/{number}",
            }
        ),
    )


def resolve(checkout: Path, registry: Path, argument: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--registry", str(registry), argument],
        cwd=checkout,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("argument", "repo", "name", "remote"),
    [
        ("https://github.com/usaturn/maatlog-poc/issues/42", "usaturn/maatlog-poc", "maatlog-poc", None),
        ("https://github.com/usaturn/maatlog/issues/42", "usaturn/maatlog", "maatlog", None),
        ("#42", "usaturn/maatlog-poc", "maatlog-poc", None),
        ("#42", "usaturn/maatlog", "maatlog", "https://github.com/usaturn/maatlog.git"),
        ("#42", "usaturn/maatlog", "maatlog", "git@github.com:usaturn/maatlog.git"),
        ("usaturn/maatlog#42", "usaturn/maatlog", "maatlog", None),
        ("Usaturn/MaatLog#42", "usaturn/maatlog", "maatlog", None),
        ("https://github.com/Usaturn/MaatLog/issues/42", "usaturn/maatlog", "maatlog", None),
        ("maatlog#42", "usaturn/maatlog", "maatlog", None),
        ("maatlog-poc#42", "usaturn/maatlog-poc", "maatlog-poc", None),
        ("#42", "usaturn/maatlog", "maatlog", "https://github.com/Usaturn/MaatLog"),
    ],
)
@pytest.mark.parametrize("mixed_case_registry", [False, True])
def test_resolves_issue_in_selected_repository_without_changing_git(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
    repo: str,
    name: str,
    remote: str | None,
    mixed_case_registry: bool,
) -> None:
    configured_repo = repo
    if mixed_case_registry:
        write_registry(
            registry,
            workspace_repo="USATURN/maatlog-poc",
            projects={"maatlog": {"repo": "Usaturn/MaatLog", "verify": "./scripts/ci/verify.sh"}},
        )
        configured_repo = "USATURN/maatlog-poc" if name == "maatlog-poc" else "Usaturn/MaatLog"
    if remote:
        subprocess.run(["git", "remote", "set-url", "origin", remote], cwd=checkout, check=True)
    set_response(monkeypatch, configured_repo, url=f"https://github.com/{repo}/issues/42")
    before = subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout)
    result = resolve(checkout, registry, argument)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["repo"] == configured_repo
    assert payload["name"] == name
    assert payload["number"] == 42
    assert payload["url"] == f"https://github.com/{repo}/issues/42"
    assert payload["title"] == "Fix a regression"
    assert payload["body"] == "Keep unrelated work intact."
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout) == before
    assert subprocess.check_output(["git", "for-each-ref"], cwd=checkout) == b""


@pytest.mark.parametrize(
    ("argument", "repo", "url"),
    [
        ("#42", "usaturn/maatlog-poc", "https://github.com/USATURN/MAATLOG-POC/issues/42"),
        ("maatlog#42", "usaturn/maatlog", "https://github.com/Usaturn/MaatLog/issues/42"),
    ],
)
def test_resolves_mixed_case_response_url(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
    repo: str,
    url: str,
) -> None:
    set_response(monkeypatch, repo, url=url)
    result = resolve(checkout, registry, argument)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["repo"] == repo
    assert payload["url"] == url


@pytest.mark.parametrize(
    ("url", "number"),
    [
        ("https://github.com/other/maatlog-poc/issues/42", 42),
        ("https://github.com/usaturn/maatlog/issues/42", 42),
        ("https://github.com.evil.test/usaturn/maatlog-poc/issues/42", 42),
        ("http://github.com/usaturn/maatlog-poc/issues/42", 42),
        ("HTTPS://github.com/usaturn/maatlog-poc/issues/42", 42),
        ("https://GITHUB.COM/usaturn/maatlog-poc/issues/42", 42),
        ("https://github.com/usaturn/maatlog-poc/ISSUES/42", 42),
        ("https://github.com/usaturn/maatlog-poc/pull/42", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/43", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/42", 99),
        ("https://github.com/usaturn/maatlog-poc/issues/42/", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/42?foo=bar", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/42#comment", 42),
        ("https://github.com/usaturn/maatlog-poc.git/issues/42", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/042", 42),
        ("https://github.com/usaturn/maatlog-poc/issues/42/extra", 42),
    ],
)
def test_rejects_response_url_other_than_repo_casing(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    number: int,
) -> None:
    write_registry(registry, workspace_repo="USATURN/maatlog-poc")
    set_response(monkeypatch, "USATURN/maatlog-poc", url=url, number=number)
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")


@pytest.mark.parametrize(
    "argument",
    [
        "https://github.com/usaturn/maatlog-poc/pull/42",
        "https://github.com/other/repo/issues/42",
        "https://github.com/usaturn/maatlog/issues/42?foo=bar",
        "https://github.com/usaturn/maatlog/issues/42#comment",
        "https://github.com.evil.test/usaturn/maatlog/issues/42",
        "#0",
        "#-42",
        "42",
        "#42; touch injected",
        "other/repo#42",
        "unknown#42",
        "maatlog#0",
        "usaturn/maatlog#42#43",
    ],
)
def test_rejects_invalid_input_before_looking_up_issue(checkout: Path, registry: Path, argument: str) -> None:
    result = resolve(checkout, registry, argument)
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")
    assert not (checkout / "injected").exists()


@pytest.mark.parametrize("state,kind,number", [("CLOSED", "issues", 42), ("OPEN", "pull", 42), ("OPEN", "issues", 99)])
def test_rejects_closed_pr_or_mismatched_response(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch, state: str, kind: str, number: int
) -> None:
    set_response(monkeypatch, "usaturn/maatlog-poc", state=state, kind=kind, number=number)
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")


def test_merged_pr_is_reported_as_pr_not_as_malformed_issue(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_response(monkeypatch, "usaturn/maatlog-poc", state="MERGED", kind="pull")
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "PR" in result.stderr


@pytest.mark.parametrize("response", ["not JSON", "[]", "{}", '{"number": "42"}'])
def test_rejects_malformed_response(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch, response: str
) -> None:
    monkeypatch.setenv("GH_RESPONSE", response)
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")


def test_reports_missing_issue_without_trying_another_repository(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GH_FAIL", "1")
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")
    assert "404" in result.stderr


def test_unknown_remote_does_not_fall_back_to_parent(checkout: Path, registry: Path, gh_stub: None) -> None:
    subprocess.run(
        ["git", "remote", "set-url", "origin", "https://github.com/other/repo.git"], cwd=checkout, check=True
    )
    result = resolve(checkout, registry, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")


def test_surrounding_whitespace_is_ignored(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_response(monkeypatch, "usaturn/maatlog-poc")
    result = resolve(checkout, registry, "  #42 \n")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["repo"] == "usaturn/maatlog-poc"


def test_invalid_registry_stops_before_looking_up_issue(checkout: Path, tmp_path: Path, gh_stub: None) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text("schema_version = 2\n", encoding="utf-8")
    result = resolve(checkout, bad, "#42")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")
