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
        "print(os.environ['GH_RESPONSE'])\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_CALL_LOG", str(tmp_path / "gh-calls.log"))
    set_response(monkeypatch, "usaturn/maatlog-poc")


def set_response(monkeypatch: pytest.MonkeyPatch, repo: str, *, state: str = "OPEN", url: str | None = None) -> None:
    monkeypatch.setenv("EXPECTED_REPO", repo)
    monkeypatch.setenv(
        "GH_RESPONSE",
        json.dumps(
            {
                "number": 42,
                "title": "Fix a regression",
                "body": "Keep unrelated work intact.",
                "state": state,
                "url": url if url is not None else f"https://github.com/{repo}/issues/42",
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


def set_origin(checkout: Path, url: str) -> None:
    subprocess.run(["git", "remote", "set-url", "origin", url], cwd=checkout, check=True)


@pytest.mark.parametrize(
    ("argument", "origin"),
    [
        # 参照の 3 つの経路: URL・owner/repo#N は書かれたリポジトリ、<name>#N は登録の名前、#N は checkout の origin
        ("https://github.com/usaturn/maatlog/issues/42", None),
        ("maatlog#42", None),
        ("#42", "https://github.com/usaturn/maatlog.git"),
    ],
)
def test_resolves_issue_in_the_referenced_repository(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    monkeypatch: pytest.MonkeyPatch,
    argument: str,
    origin: str | None,
) -> None:
    if origin:
        set_origin(checkout, origin)
    set_response(monkeypatch, "usaturn/maatlog")

    result = resolve(checkout, registry, argument)

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert (payload["repo"], payload["name"], payload["number"]) == ("usaturn/maatlog", "maatlog", 42)
    # --merge・--implement を書かなければ、ループ・マージにも担当の置き換えにも進まない
    assert payload["merge"] is None
    assert payload["implement"] is None
    # --spec-review を書かなければ、設定に担当があっても Spec レビューに進まない
    assert payload["spec_review"] is None


@pytest.mark.parametrize(
    ("argument", "origin"),
    [
        ("https://github.com/other/repo/issues/42", None),
        ("unknown#42", None),
        ("#42", "https://github.com/other/repo.git"),
    ],
)
def test_unregistered_reference_is_not_looked_up_in_another_repository(
    checkout: Path, registry: Path, gh_stub: None, tmp_path: Path, argument: str, origin: str | None
) -> None:
    if origin:
        set_origin(checkout, origin)

    result = resolve(checkout, registry, argument)

    assert result.returncode != 0
    assert not (tmp_path / "gh-calls.log").exists()


@pytest.mark.parametrize(
    ("state", "url"),
    [
        ("CLOSED", "https://github.com/usaturn/maatlog-poc/issues/42"),
        # 番号が PR なら、gh issue view は PR を返す
        ("OPEN", "https://github.com/usaturn/maatlog-poc/pull/42"),
        # 移した Issue は、移した先のリポジトリの URL で返る
        ("OPEN", "https://github.com/usaturn/maatlog/issues/42"),
    ],
)
def test_rejects_response_other_than_the_open_issue(
    checkout: Path, registry: Path, gh_stub: None, monkeypatch: pytest.MonkeyPatch, state: str, url: str
) -> None:
    set_response(monkeypatch, "usaturn/maatlog-poc", state=state, url=url)

    assert resolve(checkout, registry, "#42").returncode != 0


def test_merge_arguments_are_passed_in_the_written_order(checkout: Path, registry: Path, gh_stub: None) -> None:
    loop_args = ["--max-cycles", "2", "--assign", "inspect=claude-opus,devin-swe", "--assign", "implement=self"]

    result = resolve(checkout, registry, " ".join(["#42", "--merge", *loop_args]))

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["merge"] == {"loop_args": loop_args}


def test_template_becomes_absolute_from_the_starting_directory(checkout: Path, registry: Path, gh_stub: None) -> None:
    result = resolve(checkout, registry, "#42 --merge --template sub/a.toml")

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["merge"]["loop_args"] == [
        "--template",
        str((checkout / "sub" / "a.toml").resolve()),
    ]


@pytest.mark.parametrize(
    "argument",
    [
        # --merge の無いループ用オプション（--merge を補ってループ・マージに進まない）
        "#42 --max-cycles 2",
        # --merge の前の自然文（INPUT に残った語を読み飛ばしてマージに進まない）
        "#42 extra --merge",
        # 値を付けた --merge を --merge として扱わない
        "#42 --merge=false",
        # どちらの担当かを黙って選ばない
        "#42 --implement a --implement b",
    ],
)
def test_rejects_arguments_whose_intent_is_unclear(
    checkout: Path, registry: Path, gh_stub: None, argument: str
) -> None:
    assert resolve(checkout, registry, argument).returncode != 0


@pytest.mark.parametrize(
    ("argument", "implement", "spec_review", "design_review", "plan_review", "merge"),
    [
        ("#42 --implement codex", "codex", None, None, None, None),
        # ループの --assign implement= はレビュー修正の担当で、Plan の実装の担当にはしない
        ("#42 --merge --assign implement=self", None, None, None, None, {"loop_args": ["--assign", "implement=self"]}),
        # --merge の後ろに書いた --spec-review は、ループ用オプションにも Plan の実装の担当にもならない
        ("#42 --merge --spec-review reviewer", None, "reviewer", None, None, {"loop_args": []}),
        # --merge の後ろに書いた --design-review も、spec_review・implement・ループ用オプションに混ざらない
        (
            "#42 --merge --design-review designer --spec-review reviewer",
            None,
            "reviewer",
            "designer",
            None,
            {"loop_args": []},
        ),
        # --merge の後ろに書いた --plan-review も、ほかの担当・ループ用オプションに混ざらない
        (
            "#42 --merge --plan-review planner --design-review designer",
            None,
            None,
            "designer",
            "planner",
            {"loop_args": []},
        ),
    ],
)
def test_agent_options_are_returned_separately_from_loop_args(
    checkout: Path,
    registry: Path,
    gh_stub: None,
    argument: str,
    implement: str | None,
    spec_review: str | None,
    design_review: str | None,
    plan_review: str | None,
    merge: dict[str, list[str]] | None,
) -> None:
    result = resolve(checkout, registry, argument)

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["implement"] == implement
    assert payload["spec_review"] == spec_review
    assert payload["design_review"] == design_review
    assert payload["plan_review"] == plan_review
    assert payload["merge"] == merge
