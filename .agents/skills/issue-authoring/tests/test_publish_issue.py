"""Issue #871・#1170: publish_issue.py が、取り消せない投稿の前に止まるガード。

実在の GitHub・Gitleaks・ネットワークは使わない。`gh` は偽の Runner、Gitleaks は `tmp_path` に書いた偽のスクリプト。
テストを実行する環境の変数に結果が左右されないよう、非対話の判定に使う環境は `publish` の引数で渡す。
"""

import importlib.util
import itertools
import json
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish_issue.py"
REPO = "usaturn/agent-workspace"
ISSUE = 871
FAKE_VERSION = "0.0.0-test"

# 偽の Gitleaks 本体。検出される形の文字列をソースに書かないよう、見本の目印は実行時に連結して作る
FAKE_GITLEAKS = """
import json
import sys
from pathlib import Path

args = sys.argv[1:]
if args[:1] == ["version"]:
    print({version!r})
    raise SystemExit(0)
source = Path(args[1])
report = Path(args[args.index("--report-path") + 1])
silent = {silent!r}
marker = "gh" + "p_"
items = []
if not silent:
    for path in sorted(source.iterdir()):
        if marker in path.read_text(encoding="utf-8"):
            items.append({{"File": str(path.resolve()), "RuleID": "github-pat", "StartLine": 1}})
report.write_text(json.dumps(items), encoding="utf-8")
raise SystemExit(0 if silent else 99)
"""


@pytest.fixture(scope="module")
def pub() -> Any:
    spec = importlib.util.spec_from_file_location("publish_issue", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["publish_issue"] = module
    spec.loader.exec_module(module)
    return module


def fake_gitleaks(pub: Any, directory: Path, *, silent: bool) -> Any:
    """`silent=True` は、見本（canary）を検出せず終了コード 0 で空のレポートを書く偽の Gitleaks。"""
    directory.mkdir(parents=True)
    body = directory / "gitleaks_body.py"
    body.write_text(FAKE_GITLEAKS.format(version=FAKE_VERSION, silent=silent), encoding="utf-8")
    # shebang の長さの上限を避けるため、短い sh のラッパーから実行する
    wrapper = directory / "gitleaks"
    wrapper.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(body))} "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    pin = directory / "install-gitleaks.bash"
    pin.write_text(f'readonly GITLEAKS_VERSION="{FAKE_VERSION}"\n', encoding="utf-8")
    return pub.Scanner(binary=str(wrapper), pin_file=pin)


def issue_json(number: int, *, title: str, body: str | None, labels: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "number": number,
        "id": 900000 + number,
        "title": title,
        "body": body,
        "labels": [{"name": name} for name in labels],
        "updated_at": "2026-11-09T00:00:00Z",
        "html_url": f"https://github.com/{REPO}/issues/{number}",
    }


class FakeGh:
    """`gh api` の呼び出しに答える偽の Runner。書き込み（`GET` 以外）の呼び出しも `calls` に残す。"""

    def __init__(self) -> None:
        self.issues: dict[tuple[str, int], dict[str, Any]] = {}
        self.labels: dict[str, list[str]] = {}
        self.comments: dict[tuple[str, int], dict[str, Any]] = {}
        self.pulls: dict[tuple[str, int], dict[str, Any]] = {}
        self.fail_posts_to: set[str] = set()
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        argv = list(args)
        self.calls.append(argv)
        assert argv[:3] == ["gh", "api", "--method"], argv
        method = argv[3]
        endpoint = next(arg for arg in argv[4:] if arg.startswith("repos/"))
        parts = endpoint.split("/")
        repo = f"{parts[1]}/{parts[2]}"
        tail = parts[3:]
        if method != "GET":
            if endpoint in self.fail_posts_to:
                return self._reply(argv, 1, "", "gh: Bad Gateway (HTTP 502)")
            return self._write(argv, method, repo, tail, input_text)
        if tail == ["labels"]:
            return self._reply(argv, 0, "\n".join(self.labels.get(repo, [])))
        found = self._lookup(repo, tail)
        if found is not None:
            return self._reply(argv, 0, json.dumps(found))
        if len(tail) == 2 and tail[0] == "issues":
            issue = self.issues.get((repo, int(tail[1])))
            if issue is None:
                return self._reply(argv, 1, '{"message": "Not Found"}', "gh: Not Found (HTTP 404)")
            return self._reply(argv, 0, json.dumps(issue))
        if tail[2:] == ["parent"]:
            return self._reply(argv, 1, '{"message": "No parent issue found"}', "gh: Not Found (HTTP 404)")
        if tail[2:] == ["dependencies", "blocked_by"]:
            return self._reply(argv, 0, "")
        return self._reply(argv, 1, "", f"unexpected gh args: {argv}")

    def _lookup(self, repo: str, tail: list[str]) -> dict[str, Any] | None:
        """`issues/comments/<id>` と `pulls/<n>` の GET。無ければ `None`（呼び出し側が 404 などを返す）。"""
        if len(tail) == 3 and tail[:2] == ["issues", "comments"]:
            return self.comments.get((repo, int(tail[2])))
        if len(tail) == 2 and tail[0] == "pulls":
            return self.pulls.get((repo, int(tail[1])))
        return None

    def _write(
        self, argv: list[str], method: str, repo: str, tail: list[str], input_text: str | None
    ) -> subprocess.CompletedProcess[str]:
        payload: dict[str, Any] = json.loads(input_text) if input_text else {}
        if tail[0] == "issues" and tail[2:] == ["comments"]:
            number = int(tail[1])
            url = f"https://github.com/{repo}/issues/{number}#issuecomment-1"
            return self._reply(argv, 0, json.dumps({"id": 1, "html_url": url}))
        if method == "POST" and tail == ["issues"]:
            number = 9000 + len(self.writes())
            url = f"https://github.com/{repo}/issues/{number}"
            return self._reply(argv, 0, json.dumps({"id": 800000 + number, "number": number, "html_url": url}))
        if method == "PATCH" and tail[0] == "issues" and len(tail) == 2:
            issue = self.issues[(repo, int(tail[1]))]
            issue.update(payload)
            return self._reply(argv, 0, json.dumps(issue))
        return self._reply(argv, 0, "{}")

    @staticmethod
    def _reply(argv: list[str], code: int, stdout: str, stderr: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, code, stdout, stderr)

    def writes(self) -> list[list[str]]:
        return [call for call in self.calls if call[3] != "GET"]

    def writes_to(self, method: str, suffix: str) -> list[list[str]]:
        return [call for call in self.writes() if call[3] == method and call[4].endswith(suffix)]


def saved_comment(pub: Any, tmp_path: Path, fake: FakeGh) -> tuple[Path, str]:
    """動く偽の Gitleaks で `comment` の案を保存し、案のディレクトリと承認する `sha256` を返す。"""
    fake.issues[(REPO, ISSUE)] = issue_json(ISSUE, title="対象の Issue", body="本文")
    out_dir = tmp_path / "draft"
    out_dir.mkdir()
    saved = pub.draft_comment(
        repo=REPO,
        issue=ISSUE,
        body="評価の結果を記録する。",
        out_dir=out_dir,
        runner=fake,
        scanner=fake_gitleaks(pub, tmp_path / "working-scanner", silent=False),
    )
    assert saved["status"] == "draft_saved"
    return out_dir, saved["sha256"]


def conforming_update(pub: Any, summary: str = "該当なし（このテストでは指標を扱わない）") -> tuple[list[str], str]:
    """登録規則を満たす、必須の 5 系統のラベルと、必須の節・機械可読ブロックを持つ本文。``summary`` は最初の節。"""
    fmt = pub.fmt
    rules = fmt.load_rules(REPO)
    labels = [next(label.name for label in rules.labels if label.family == family) for family in fmt.REQUIRED_FAMILIES]
    required = [rule for rule in rules.sections if rule.required]
    sections = "\n".join(
        f"## {rule.heading}\n\n{summary if index == 0 else '該当なし（このテストでは指標を扱わない）'}\n"
        for index, rule in enumerate(required)
    )
    metadata = fmt.IssueMetadata.model_validate_json(
        json.dumps(
            {
                "filed_on": "2026-11-09",
                "bases": [{"repository": REPO, "branch": "main", "sha": "0" * 40}],
                "estimate": {"hours_low": 1, "hours_high": 2, "confidence": "high", "uncertainties": []},
                "baselines": [],
                "targets": [],
                "discovery": {"links": [], "note": "メモ"},
            }
        )
    )
    return labels, fmt.write_metadata(sections, metadata)


def test_publish_stops_when_scanner_finds_nothing(pub: Any, tmp_path: Path) -> None:
    fake = FakeGh()
    out_dir, sha256 = saved_comment(pub, tmp_path, fake)

    result = pub.publish(
        draft_dir=out_dir,
        sha256=sha256,
        runner=fake,
        scanner=fake_gitleaks(pub, tmp_path / "silent-scanner", silent=True),
        env={},
    )

    assert result["status"] == "scan_failed"
    assert fake.writes() == []


def test_publish_does_not_overwrite_body_changed_after_reading(pub: Any, tmp_path: Path) -> None:
    fake = FakeGh()
    labels, new_body = conforming_update(pub)
    fake.labels[REPO] = list(labels)
    fake.issues[(REPO, ISSUE)] = issue_json(ISSUE, title="対象の Issue", body="古い本文", labels=labels)
    out_dir = tmp_path / "draft"
    out_dir.mkdir()
    scanner = fake_gitleaks(pub, tmp_path / "working-scanner", silent=False)
    saved = pub.draft_update(
        repo=REPO,
        issue=ISSUE,
        read_json=json.loads(json.dumps(fake.issues[(REPO, ISSUE)])),
        body=new_body,
        metadata=None,
        title=None,
        add_labels=[],
        remove_labels=[],
        out_dir=out_dir,
        runner=fake,
        scanner=scanner,
    )
    assert saved["status"] == "draft_saved"

    fake.issues[(REPO, ISSUE)]["body"] = "別のセッションが書いた本文"
    result = pub.publish(draft_dir=out_dir, sha256=saved["sha256"], runner=fake, scanner=scanner, env={})

    assert result["status"] == "conflict"
    assert [call for call in fake.calls if call[3] == "PATCH"] == []


def test_publish_refuses_non_interactive_run(pub: Any, tmp_path: Path) -> None:
    fake = FakeGh()
    out_dir, sha256 = saved_comment(pub, tmp_path, fake)

    result = pub.publish(
        draft_dir=out_dir,
        sha256=sha256,
        runner=fake,
        scanner=fake_gitleaks(pub, tmp_path / "second-scanner", silent=False),
        env={"CLAUDE_CODE_SESSION_ATTENDED": "0"},
    )

    assert result["status"] == "non_interactive"
    assert fake.writes() == []


def test_publish_refuses_draft_changed_after_approval(pub: Any, tmp_path: Path) -> None:
    fake = FakeGh()
    out_dir, sha256 = saved_comment(pub, tmp_path, fake)
    draft_path = out_dir / "draft.json"
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    draft["body"] = "承認していない本文"
    draft_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

    result = pub.publish(
        draft_dir=out_dir,
        sha256=sha256,
        runner=fake,
        scanner=fake_gitleaks(pub, tmp_path / "second-scanner", silent=False),
        env={},
    )

    assert result["status"] == "draft_changed"
    assert fake.writes() == []


def test_publish_does_not_resend_comment_after_lost_response(pub: Any, tmp_path: Path) -> None:
    fake = FakeGh()
    out_dir, sha256 = saved_comment(pub, tmp_path, fake)
    scanner = fake_gitleaks(pub, tmp_path / "second-scanner", silent=False)
    fake.fail_posts_to.add(f"repos/{REPO}/issues/{ISSUE}/comments")

    first = pub.publish(draft_dir=out_dir, sha256=sha256, runner=fake, scanner=scanner, env={})
    fake.fail_posts_to.clear()
    second = pub.publish(draft_dir=out_dir, sha256=sha256, runner=fake, scanner=scanner, env={})

    assert first["status"] == "gh_failed"
    assert second["status"] == "uncertain"
    assert len(fake.writes_to("POST", "/comments")) == 1


MERGED_PR = 1900
RECORD_COMMENT = 5100


def git_checkout(path: Path, origin: str) -> Path:
    """`origin` を設定しただけの git の checkout（ネットワークを使わない）。"""
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "remote.origin.url", origin], check=True)
    return path


def merged_run(pub: Any, tmp_path: Path, fake: FakeGh) -> tuple[Path, dict[str, Any]]:
    """issue-to-pr の `--merge` で PR をマージして終えた run の記録（ローカルと公開）と、例外の資料を作る。

    返すのは、記録の session を置いた `tmp/agents` と、`--post-merge-context` の内容。
    """
    agents_dir = tmp_path / "agents"
    session = agents_dir / f"issue-{ISSUE}-run-record.abcd1234"
    output = session / "record" / "attempt-1"
    output.mkdir(parents=True)
    pr_url = f"https://github.com/{REPO}/pull/{MERGED_PR}"
    comment_url = f"https://github.com/{REPO}/issues/{ISSUE}#issuecomment-{RECORD_COMMENT}"
    started, ended = "2026-11-20T01:00:00+00:00", "2026-11-20T02:30:00+00:00"
    ledger = session / "budget.jsonl"
    ledger.write_text(
        json.dumps({"event": "start", "at": started, "budget_minutes": 120.0, "retry_limit": 1})
        + "\n"
        + json.dumps({"event": "end", "at": ended, "reason": "マージした"})
        + "\n",
        encoding="utf-8",
    )
    (session / "request.json").write_text(
        json.dumps(
            {
                "target": str(session / "target.json"),
                "repository": REPO,
                "number": ISSUE,
                "ledger": str(ledger),
                "runtime": "claude-code",
                "model": "claude-opus-5-5",
                "session": "session-1",
                "outcome": "merged",
                "tasks": [],
                "stops": [{"reason": "Issue の更新に失敗した\n（後続処理）", "kind": "unexpected"}],
                "resumes": 0,
                "review_cycles": 1,
                "pr": pr_url,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    result = output / "result.json"
    result.write_text(
        json.dumps(
            {
                "status": "posted",
                "outcome": "merged",
                "url": comment_url,
                "error": None,
                "paths": {"record": None, "comment": None, "result": str(result)},
            }
        ),
        encoding="utf-8",
    )
    record = pub.fmt.RunRecord.model_validate_json(
        json.dumps(
            {
                "issue": {"repository": REPO, "number": ISSUE},
                "skill": "issue-to-pr",
                "session": "session-1",
                "runtime": "claude-code",
                "model": "claude-opus-5-5",
                "started_at": started,
                "ended_at": ended,
                "outcome": "merged",
                "active_minutes": 80.0,
                "user_wait_minutes": 0.0,
                "tasks": [],
                "actual_size": "M",
                "stops": [{"reason": "Issue の更新に失敗した\n（後続処理）", "kind": "unexpected"}],
                "resumes": 0,
                "review_cycles": 1,
                "pr": pr_url,
            },
            ensure_ascii=False,
        )
    )
    fake.comments[(REPO, RECORD_COMMENT)] = {
        "id": RECORD_COMMENT,
        "html_url": comment_url,
        "issue_url": f"https://api.github.com/repos/{REPO}/issues/{ISSUE}",
        "author_association": "OWNER",
        "body": pub.fmt.compose_comment("## issue-to-pr の実行記録\n\n- 結果: PR をマージした", record),
    }
    fake.pulls[(REPO, MERGED_PR)] = {
        "number": MERGED_PR,
        "html_url": pr_url,
        "merged": True,
        "base": {"ref": "main"},
    }
    context = {
        "version": 1,
        "route": "merge",
        "interactive": False,
        "pr": pr_url,
        "checkout": str(git_checkout(tmp_path / "checkout", f"https://github.com/{REPO}.git")),
        "run_record": str(result),
    }
    return agents_dir, context


def test_post_merge_publish_writes_only_after_evidence_environment_and_destination_agree(
    pub: Any, tmp_path: Path
) -> None:
    fake = FakeGh()
    agents_dir, context = merged_run(pub, tmp_path, fake)
    labels, body = conforming_update(
        pub,
        summary=f"出典の PR: {context['pr']}\n実行記録: https://github.com/{REPO}/issues/{ISSUE}"
        f"#issuecomment-{RECORD_COMMENT}\nマージ後の選別で、個別の承認なしに起票した。",
    )
    fake.labels[REPO] = list(labels)
    scanner = fake_gitleaks(pub, tmp_path / "working-scanner", silent=False)
    out_dir = tmp_path / "draft"
    out_dir.mkdir()
    saved = pub.draft_create(
        repo=REPO,
        title="マージ後の選別で見つけた問題を直す",
        body=body,
        metadata=None,
        labels=labels,
        parent=None,
        blocked_by=[],
        out_dir=out_dir,
        runner=fake,
        scanner=scanner,
    )
    assert saved["status"] == "draft_saved"
    other_checkout = git_checkout(tmp_path / "other-checkout", "https://github.com/usaturn/maatlog.git")
    attempts = itertools.count()

    def attempt(values: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
        path = tmp_path / f"context-{next(attempts)}.json"
        path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        return pub.publish(
            draft_dir=out_dir,
            sha256=saved["sha256"],
            runner=fake,
            scanner=scanner,
            env=env,
            post_merge_context=path,
            agents_dir=agents_dir,
        )

    # 公開された実行記録の作者が信頼できない（記録が今回の run のものと示せない）
    fake.comments[(REPO, RECORD_COMMENT)]["author_association"] = "NONE"
    untrusted_record = attempt(context, {})
    fake.comments[(REPO, RECORD_COMMENT)]["author_association"] = "OWNER"
    # 資料がそろっていても、agent-runner の担当は書き込まない
    in_runner = attempt(context, {"AGENT_RUNNER_DEPTH": "1", "CLAUDE_CODE_SESSION_ATTENDED": "0"})
    # 候補のファイルの checkout が、案の宛先と別の登録先
    other_destination = attempt({**context, "checkout": str(other_checkout)}, {})

    assert {untrusted_record["status"], in_runner["status"], other_destination["status"]}.isdisjoint(
        {"published", "already_published"}
    )
    assert fake.writes() == []

    # すべてがそろえば、Claude Code の無人実行の印があっても、マージ後の経路として 1 回だけ作る
    published = attempt(context, {"CLAUDE_CODE_SESSION_ATTENDED": "0"})

    assert published["status"] == "published"
    assert len(fake.writes_to("POST", f"repos/{REPO}/issues")) == 1
