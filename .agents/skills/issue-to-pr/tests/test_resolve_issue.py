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
        "with open(os.environ['GH_CALL_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(' '.join(args) + '\\n')\n"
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
    monkeypatch.setenv("GH_CALL_LOG", str(tmp_path / "gh-calls.log"))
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
        [sys.executable, str(SCRIPT), "--registry", str(registry), "--", argument],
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
    assert payload["merge"] is None
    assert payload["implement"] is None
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


# --- --merge とループ用オプション（#678） ---------------------------------------------------------------------------

LOOP = SCRIPT.parents[2] / "pr-review-fix-loop" / "scripts" / "loop.py"
MAATLOG_URL = "https://github.com/usaturn/maatlog/issues/42"


def unchanged(checkout: Path, before: bytes) -> bool:
    return (
        subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout) == before
        and subprocess.check_output(["git", "for-each-ref"], cwd=checkout) == b""
    )


@pytest.mark.parametrize(
    ("argument", "repo", "loop_args"),
    [
        ("#42 --merge", "usaturn/maatlog-poc", []),
        (
            f"{MAATLOG_URL} --merge --max-cycles 2 --assign inspect=claude-opus,devin-swe --assign implement=self",
            "usaturn/maatlog",
            ["--max-cycles", "2", "--assign", "inspect=claude-opus,devin-swe", "--assign", "implement=self"],
        ),
        ("maatlog#42 --merge --hold-action fix", "usaturn/maatlog", ["--hold-action", "fix"]),
        ("--merge #42 --max-cycles=2", "usaturn/maatlog-poc", ["--max-cycles", "2"]),
        # start の argparse と同じく、繰り返しは書いた順のまま渡す（最後の値が効く）
        (
            "#42 --merge --max-cycles 2 --max-cycles 3",
            "usaturn/maatlog-poc",
            ["--max-cycles", "2", "--max-cycles", "3"],
        ),
        # 値の範囲は check-options が start と同じ関数で検査する（test_rejected_inputs_stop_at_one_of_the_two_checks）
        ("#42 --merge --max-cycles 0", "usaturn/maatlog-poc", ["--max-cycles", "0"]),
    ],
)
def test_merge_arguments_are_passed_in_the_written_order(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
    repo: str,
    loop_args: list[str],
) -> None:
    set_response(monkeypatch, repo)
    before = subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout)

    result = resolve(checkout, registry, argument)

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["repo"] == repo
    assert payload["number"] == 42
    assert payload["merge"] == {"loop_args": loop_args}
    assert unchanged(checkout, before)


def test_template_and_config_become_absolute_from_the_starting_directory(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """スラッシュコマンドの引数はシェルを通らないので、~ も helper が展開する。"""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))

    result = resolve(checkout, registry, "#42 --merge --template sub/a.toml --config '~/c d.toml'")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["merge"]["loop_args"] == [
        "--template",
        str((checkout / "sub" / "a.toml").resolve()),
        "--config",
        str((home / "c d.toml").resolve()),
    ]


@pytest.mark.parametrize(
    "argument",
    [
        "#42 --max-cycles 2",
        "#42 --hold-action fix",
        "#42 --merge --merge",
        "#42 --merge --fresh-review",
        "#42 --fresh-review",
        "#42 --foo",
        "#42 --merge --foo",
        "#42 --merge -x",
        "#42 --merge --",
        "#42 --merge=yes",
        "#42 --merge --template",
        "#42 --merge --assign",
        "#42 --merge --template --config x",
        "#41 #42 --merge",
        "#42 extra --merge",
        "--merge",
        "",
        "#42 --merge --template 'a",
        # --implement（#679）
        "#42 --implement",
        "#42 --implement --merge",
        "#42 --implement=",
        "#42 --implement a --implement b",
        "#42 --implement=a --merge --implement b",
    ],
)
def test_rejects_malformed_arguments_before_looking_up_issue(
    checkout: Path, registry: Path, gh_stub: None, tmp_path: Path, argument: str
) -> None:
    before = subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout)

    result = resolve(checkout, registry, argument)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("issue-to-pr:")
    assert not (tmp_path / "gh-calls.log").exists()
    assert unchanged(checkout, before)


# 統合の確認に使う agent-runner の雛形（Issue の実入力の担当名を定義する）
RUNNER_TEMPLATE = """
schema_version = 1

[agents.claude-opus]
runtime = "claude-code"
command = ["fake-claude"]
model = "claude-model"

[agents.devin-swe]
runtime = "devin"
command = ["fake-devin"]
model = "devin-model"

[roles.inspect]
writes = false
deadline_seconds = 60
result_shape = "json"

[roles.implement]
writes = true
deadline_seconds = 60
result_shape = "json"

[roles.self-review]
writes = false
deadline_seconds = 60
result_shape = "json"

[roles.fix-check]
writes = false
deadline_seconds = 60
result_shape = "json"

[workflows.review.assignments.inspect]
agents = ["claude-opus", "devin-swe"]

[workflows.fix.assignments.implement]
agents = ["claude-opus"]

[workflows.fix.assignments.self-review]
agents = ["self"]

[workflows.fix.assignments.fix-check]
agents = ["self"]
"""


def resolve_then_check(
    checkout: Path, registry: Path, template: Path, personal: Path, argument: str
) -> tuple[int, int | None]:
    """issue-to-pr が worktree を作る前に行う 2 段（resolve_issue → check-options）を実際につなぐ。"""
    resolved = resolve(checkout, registry, argument)
    if resolved.returncode != 0:
        return resolved.returncode, None
    loop_args = json.loads(resolved.stdout)["merge"]["loop_args"]
    checked = subprocess.run(
        [sys.executable, str(LOOP), "check-options", "--template", str(template), *loop_args],
        cwd=checkout,
        capture_output=True,
        text=True,
        env={**os.environ, "AGENT_RUNNER_CONFIG": str(personal)},
    )
    if checked.returncode == 2 and checked.stdout:
        assert json.loads(checked.stdout)["status"] == "error"
    return resolved.returncode, checked.returncode


@pytest.mark.parametrize(
    ("argument", "repo", "expected"),
    [
        ("#42 --merge", "usaturn/maatlog-poc", (0, 0)),
        (
            f"{MAATLOG_URL} --merge --max-cycles 2 --assign inspect=claude-opus,devin-swe --assign implement=self",
            "usaturn/maatlog",
            (0, 0),
        ),
        ("maatlog#42 --merge --hold-action fix", "usaturn/maatlog", (0, 0)),
        ("#42 --max-cycles 2", "usaturn/maatlog-poc", (2, None)),
        ("#42 --merge --max-cycles 0", "usaturn/maatlog-poc", (0, 2)),
        ("#42 --merge --merge", "usaturn/maatlog-poc", (2, None)),
        ("#42 --merge --fresh-review", "usaturn/maatlog-poc", (2, None)),
        ("#42 --foo", "usaturn/maatlog-poc", (2, None)),
        ("#42 --merge --assign inspect", "usaturn/maatlog-poc", (0, 2)),
        ("#42 --merge --assign inspect=nobody", "usaturn/maatlog-poc", (0, 2)),
    ],
)
def test_rejected_inputs_stop_at_one_of_the_two_checks(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argument: str,
    repo: str,
    expected: tuple[int, int | None],
) -> None:
    """Issue の受け入れ基準の実入力が、worktree を作る前の 2 段のどちらかで止まる・両方を通ることを確かめる。"""
    set_response(monkeypatch, repo)
    template = tmp_path / "agent-runner.toml"
    template.write_text(RUNNER_TEMPLATE, encoding="utf-8")

    assert resolve_then_check(checkout, registry, template, tmp_path / "no-personal.toml", argument) == expected


# --- --implement（#679） --------------------------------------------------------------------------------------------

IMPLEMENT = SCRIPT.parent / "implement_task.py"


@pytest.mark.parametrize(
    ("argument", "implement", "merge"),
    [
        ("#42 --implement codex", "codex", None),
        ("#42 --implement=codex", "codex", None),
        ("#42 --implement self", "self", None),
        ("--implement codex #42", "codex", None),
        ("#42 --implement claude-opus --merge --max-cycles 2", "claude-opus", {"loop_args": ["--max-cycles", "2"]}),
        # --merge の後ろに書いても、--implement はループ用オプションにならない
        ("#42 --merge --max-cycles 2 --implement codex", "codex", {"loop_args": ["--max-cycles", "2"]}),
        # ループの --assign implement= はレビュー修正の担当で、Plan の実装の担当にはしない
        ("#42 --merge --assign implement=self", None, {"loop_args": ["--assign", "implement=self"]}),
    ],
)
def test_implement_is_returned_separately_from_loop_args(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
    implement: str | None,
    merge: dict[str, list[str]] | None,
) -> None:
    set_response(monkeypatch, "usaturn/maatlog-poc")
    before = subprocess.check_output(["git", "status", "--porcelain"], cwd=checkout)

    result = resolve(checkout, registry, argument)

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["implement"] == implement
    assert payload["merge"] == merge
    assert unchanged(checkout, before)


IMPLEMENT_TEMPLATE = """
schema_version = 1

[agents.codex]
runtime = "codex"
command = ["fake-codex"]
model = "codex-model"

[roles.implement]
writes = true
deadline_seconds = 60
result_shape = "json"

[workflows.issue.assignments.implement]
agents = ["self"]
"""


@pytest.mark.parametrize(
    ("argument", "expected"),
    [
        ("#42", (0, 0)),
        ("#42 --implement codex", (0, 0)),
        ("#42 --implement self --merge", (0, 0)),
        ("#42 --implement nobody", (0, 2)),
        ("#42 --implement a --implement b", (2, None)),
        ("#42 --implement", (2, None)),
    ],
)
def test_resolve_then_implement_check(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    argument: str,
    expected: tuple[int, int | None],
) -> None:
    """worktree を作る前の 2 段（resolve_issue → implement_task.py check）を実際につなぐ。"""
    set_response(monkeypatch, "usaturn/maatlog-poc")
    template = tmp_path / "agent-runner.toml"
    template.write_text(IMPLEMENT_TEMPLATE, encoding="utf-8")

    resolved = resolve(checkout, registry, argument)
    if resolved.returncode != 0:
        assert (resolved.returncode, None) == expected
        return
    implement = json.loads(resolved.stdout)["implement"]
    checked = subprocess.run(
        [
            sys.executable,
            str(IMPLEMENT),
            "check",
            "--template",
            str(template),
            *(["--implement", implement] if implement is not None else []),
        ],
        cwd=checkout,
        capture_output=True,
        text=True,
        env={**os.environ, "AGENT_RUNNER_CONFIG": str(tmp_path / "no-personal.toml")},
    )
    assert (resolved.returncode, checked.returncode) == expected
    assert json.loads(checked.stdout)["status"] == ("ok" if checked.returncode == 0 else "error")
