"""Exercise run_record.py with a real budget ledger and scripted GitHub/Gitleaks commands.

The request values are measurements and classifications: the helper must derive the active time and the size
from the ledger and the label rules, and it must not post before the target, duplicate, and secret checks pass.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_record.py"
ISSUE_FORMAT = ROOT / ".agents" / "scripts" / "issue_format.py"
ISSUE_BUDGET = ROOT / ".agents" / "scripts" / "issue_budget.py"
REPOSITORY = "usaturn/agent-workspace"

SPEC = importlib.util.spec_from_file_location("issue_format", ISSUE_FORMAT)
assert SPEC is not None and SPEC.loader is not None
fmt: Any = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = fmt
SPEC.loader.exec_module(fmt)

FAKE_GH = r"""#!/usr/bin/env python3
import json
import os
import pathlib
import sys

config = json.loads(pathlib.Path(os.environ["FAKE_GH_CONFIG"]).read_text(encoding="utf-8"))
args = sys.argv[1:]
endpoint = next((arg for arg in reversed(args) if arg.startswith("repos/")), "")
with pathlib.Path(config["log"]).open("a", encoding="utf-8") as stream:
    stream.write(json.dumps({"args": args}, ensure_ascii=False) + "\n")
if "--input" in args:
    pathlib.Path(config["input"]).write_text(sys.stdin.read(), encoding="utf-8")
if "--method" in args and args[args.index("--method") + 1] == "POST":
    count_path = pathlib.Path(config["post_count"])
    count = int(count_path.read_text(encoding="utf-8")) if count_path.exists() else 0
    count_path.write_text(str(count + 1), encoding="utf-8")
    if config.get("post_exit"):
        raise SystemExit(int(config["post_exit"]))
    sys.stdout.write(json.dumps(config["post_response"], ensure_ascii=False))
    raise SystemExit(0)
if endpoint.endswith("/comments"):
    sys.stdout.write(json.dumps(config.get("comment_pages", []), ensure_ascii=False))
    raise SystemExit(0)
if endpoint.startswith("repos/"):
    if config.get("issue_exit"):
        raise SystemExit(int(config["issue_exit"]))
    sys.stdout.write(json.dumps(config["issue"], ensure_ascii=False))
    raise SystemExit(0)
sys.stderr.write("unexpected fake gh invocation\n")
raise SystemExit(2)
"""

FAKE_GH_PR = r"""#!/usr/bin/env python3
import json
import os
import pathlib
import sys
from urllib.parse import unquote

state_path = pathlib.Path(os.environ["FAKE_GH_PR_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
args = sys.argv[1:]
if args[:2] == ["pr", "list"]:
    sys.stdout.write(json.dumps(state["prs"]))
    raise SystemExit(0)
if args[:1] == ["api"]:
    endpoint = next(arg for arg in args if arg.startswith("repos/"))
    branch = endpoint.partition("/git/ref/heads/")[2]
    if not branch:
        raise SystemExit(2)
    print(json.dumps({"ref": f"refs/heads/{unquote(branch)}", "object": {"sha": state["head_sha"]}}))
    raise SystemExit(0)
if args[:2] == ["pr", "create"]:
    output = pathlib.Path(os.environ["FAKE_GH_PR_OUTPUT"])
    checkpoint = json.loads(output.read_text(encoding="utf-8"))
    if not checkpoint["create_attempted"]:
        raise SystemExit(2)
    state["create_calls"] += 1
    number = 40 + state["create_calls"]
    repo = args[args.index("--repo") + 1].removeprefix("github.com/")
    owner, name = repo.split("/")
    state["prs"].append({
        "number": number, "url": f"https://github.com/{repo}/pull/{number}",
        "state": "OPEN", "baseRefName": args[args.index("--base") + 1],
        "headRefName": args[args.index("--head") + 1], "headRefOid": state["head_sha"],
        "headRepository": {"name": name}, "headRepositoryOwner": {"login": owner},
        "isCrossRepository": False,
    })
    state_path.write_text(json.dumps(state), encoding="utf-8")
    # The response is lost after GitHub created the pull request.
    raise SystemExit(1)
sys.stderr.write("unexpected fake gh invocation\n")
raise SystemExit(2)
"""

FAKE_GITLEAKS = r"""#!/usr/bin/env python3
import json
import os
import pathlib
import sys

args = sys.argv[1:]
directory = pathlib.Path(args[args.index("dir") + 1])
ignore = pathlib.Path(args[args.index("--gitleaks-ignore-path") + 1])
entry = {
    "args": args,
    "config_env": [os.environ.get("GITLEAKS_CONFIG"), os.environ.get("GITLEAKS_CONFIG_TOML")],
    "files": sorted(str(path.relative_to(directory)) for path in directory.rglob("*") if path.is_file()),
    "ignore_empty": ignore.is_file() and ignore.read_text(encoding="utf-8") == "",
    "secret": "SECRET_TOKEN_FOR_FAKE_SCAN" in (directory / "comment.md").read_text(encoding="utf-8"),
}
pathlib.Path(os.environ["FAKE_GITLEAKS_LOG"]).write_text(json.dumps(entry), encoding="utf-8")
if any(entry["config_env"]):
    raise SystemExit(7)
if entry["files"] != ["comment.md"]:
    raise SystemExit(8)
if not entry["ignore_empty"]:
    raise SystemExit(9)
raise SystemExit(1 if entry["secret"] else 0)
"""


@dataclass(frozen=True)
class Fake:
    env: dict[str, str]
    config: Path
    post_count: Path
    post_input: Path
    gh_log: Path
    gitleaks_log: Path


def install_fake(tmp_path: Path) -> Fake:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, source in (("gh", FAKE_GH), ("gitleaks", FAKE_GITLEAKS)):
        path = bin_dir / name
        path.write_text(source, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    env["FAKE_GH_CONFIG"] = str(tmp_path / "gh.json")
    env["FAKE_GITLEAKS_LOG"] = str(tmp_path / "gitleaks.json")
    # The helper must remove these before it starts Gitleaks.
    env["GITLEAKS_CONFIG"] = "must-not-reach-the-scanner"
    env["GITLEAKS_CONFIG_TOML"] = "must-not-reach-the-scanner"
    return Fake(
        env=env,
        config=tmp_path / "gh.json",
        post_count=tmp_path / "post-count",
        post_input=tmp_path / "post-input.json",
        gh_log=tmp_path / "gh.log",
        gitleaks_log=tmp_path / "gitleaks.json",
    )


def configure(fake: Fake, issue: dict[str, object], **options: object) -> None:
    config = {
        "issue": issue,
        "comment_pages": options.get("comment_pages", []),
        "issue_exit": options.get("issue_exit", 0),
        "post_exit": options.get("post_exit", 0),
        "post_response": options.get(
            "post_response",
            {"html_url": f"https://github.com/{REPOSITORY}/issues/1#issuecomment-100"},
        ),
        "log": str(fake.gh_log),
        "input": str(fake.post_input),
        "post_count": str(fake.post_count),
    }
    fake.config.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")


def run_cli(fake: Fake, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        env=fake.env,
        capture_output=True,
        text=True,
        check=False,
    )


def issue_url(number: int) -> str:
    return f"https://github.com/{REPOSITORY}/issues/{number}"


def issue_payload(
    number: int,
    *,
    body: str = "",
    labels: tuple[str, ...] = (),
    state: str = "CLOSED",
    pull_request: bool = False,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "html_url": issue_url(number),
        "number": number,
        "body": body,
        "labels": [{"name": name} for name in labels],
        "state": state,
    }
    if pull_request:
        payload["pull_request"] = {"url": f"https://api.github.com/repos/{REPOSITORY}/pulls/{number}"}
    return payload


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def write_ledger(path: Path, start: datetime, *, active_minutes: float, wait_minutes: float = 15.0) -> None:
    await_at = start + timedelta(minutes=1)
    resume_at = await_at + timedelta(minutes=wait_minutes)
    end = start + timedelta(minutes=active_minutes + wait_minutes)
    entries = [
        {"event": "start", "at": iso(start), "budget_minutes": 600},
        {"event": "await-user", "at": iso(await_at), "reason": "利用者の確認待ち"},
        {"event": "resume", "at": iso(resume_at)},
        {"event": "end", "at": iso(end), "reason": "PR を作成した"},
    ]
    path.write_text("\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n", encoding="utf-8")


def budget_summary(path: Path) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, str(ISSUE_BUDGET), "show", "--ledger", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def size_boundary(repository: str) -> tuple[str, float]:
    """Pick a size label and the upper bound written in its description."""
    tiers: list[tuple[float, str]] = []
    for label in fmt.load_rules(repository).labels:
        if label.family != "size":
            continue
        match = re.match(r"^能動時間\s*(\d+(?:\.\d+)?)\s*(分|時間)以内", label.description.strip())
        if match:
            minutes = float(match.group(1)) * (60.0 if match.group(2) == "時間" else 1.0)
            tiers.append((minutes, label.value))
    assert tiers
    tiers.sort()
    return tiers[len(tiers) // 2][1], tiers[len(tiers) // 2][0]


def write_request(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def inspect(fake: Fake, state: Path, number: int = 1) -> subprocess.CompletedProcess[str]:
    return run_cli(fake, "inspect", "--repo", REPOSITORY, "--issue", str(number), "--state", str(state))


def request_payload(state: Path, ledger: Path, number: int = 1, **changes: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "target": str(state),
        "repository": REPOSITORY,
        "number": number,
        "ledger": str(ledger),
        "runtime": "test-runtime",
        "model": "test-model",
        "session": "session-1",
        "outcome": "stopped",
        "tasks": [{"name": "Task 1", "minutes": 12.5}],
        "stops": [{"reason": "利用者の返答待ち", "kind": "expected", "stage": "preflight"}],
        "resumes": 0,
        "review_cycles": None,
        "pr": None,
    }
    payload.update(changes)
    return payload


def post(fake: Fake, request: Path, output: Path) -> subprocess.CompletedProcess[str]:
    return run_cli(fake, "post", "--request", str(request), "--output-dir", str(output))


def result(output: Path) -> dict[str, Any]:
    return json.loads((output / "result.json").read_text(encoding="utf-8"))


def posted_calls(fake: Fake) -> list[list[str]]:
    if not fake.gh_log.exists():
        return []
    lines = fake.gh_log.read_text(encoding="utf-8").splitlines()
    return [entry["args"] for entry in map(json.loads, lines) if "--method" in entry["args"]]


def test_controller_tokens_use_the_complete_row_of_a_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("run_record", SCRIPT)
    assert spec is not None and spec.loader is not None
    run_record: Any = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, run_record)
    spec.loader.exec_module(run_record)

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "projects" / "p" / "sess.jsonl"
    path.parent.mkdir(parents=True)
    started = datetime(2026, 12, 3, tzinfo=timezone.utc)
    partial = {"input_tokens": 10, "output_tokens": 1}
    complete = {**partial, "cache_read_input_tokens": 2, "cache_creation_input_tokens": 3}
    with path.open("w", encoding="utf-8") as stream:
        for offset, usage in enumerate((partial, complete)):
            event = {
                "type": "assistant",
                "timestamp": (started + timedelta(seconds=offset)).isoformat(),
                "message": {"id": "msg", "usage": usage},
            }
            stream.write(json.dumps(event) + "\n")

    counts = run_record._controller_tokens("claude-code", "sess", started, started + timedelta(minutes=1))
    assert (
        counts.input_tokens,
        counts.output_tokens,
        counts.cache_read_tokens,
        counts.cache_write_tokens,
        counts.unmeasured_reason,
    ) == (15, 1, 2, 3, None)


def test_controller_tokens_without_any_reported_usage_are_unmeasured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location("run_record", SCRIPT)
    assert spec is not None and spec.loader is not None
    run_record: Any = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, run_record)
    spec.loader.exec_module(run_record)

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "projects" / "p" / "sess.jsonl"
    path.parent.mkdir(parents=True)
    started = datetime(2026, 12, 3, tzinfo=timezone.utc)
    ended = started + timedelta(minutes=1)
    measured = {
        "input_tokens": 12,
        "output_tokens": 2,
        "cache_read_input_tokens": 2,
        "cache_creation_input_tokens": 3,
    }
    zero = dict.fromkeys(measured, 0)
    rows = [
        json.dumps(
            {
                "type": "assistant",
                "timestamp": (started + timedelta(seconds=offset)).isoformat(),
                "message": {"id": message_id, "model": model, "usage": usage},
            }
        )
        + "\n"
        for offset, (message_id, model, usage) in enumerate(
            (("a", "claude-sonnet-4-6", zero), ("b", "claude-sonnet-4-6", measured), ("c", "<synthetic>", zero))
        )
    ]
    path.write_text(rows[0] + rows[2], encoding="utf-8")

    counts = run_record._controller_tokens("claude-code", "sess", started, ended)

    assert counts.unmeasured_reason == "not_reported"
    assert counts.input_tokens is None

    path.write_text("".join(rows), encoding="utf-8")
    counts = run_record._controller_tokens("claude-code", "sess", started, ended)

    assert counts.unmeasured_reason is None
    assert (
        counts.input_tokens
        == measured["input_tokens"] + measured["cache_read_input_tokens"] + measured["cache_creation_input_tokens"]
    )
    assert counts.output_tokens == measured["output_tokens"]


def test_posted_record_uses_the_ledger_and_the_rule_boundaries(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    inspected = inspect(fake, state)
    assert inspected.returncode == 0, inspected.stderr
    expected_size, boundary = size_boundary(REPOSITORY)
    start = datetime(2026, 1, 2, 3, 0, tzinfo=timezone.utc)
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, start, active_minutes=boundary)
    task_name = '実装\n確認 "引用" <A> -->\n<!-- issue-format:run-record:v1'
    stop_reason = "利用者の返答待ち\n<!-- 注記 --> と '引用'\n<!-- issue-format:evaluation:v1"
    request = tmp_path / "request.json"
    write_request(
        request,
        request_payload(
            state,
            ledger,
            tasks=[{"name": task_name, "minutes": 12.5}],
            stops=[{"reason": stop_reason, "kind": "expected", "stage": "spec_review"}],
            resumes=2,
            review_cycles=3,
        ),
    )
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode == 0, completed.stderr
    payload = result(output)
    assert payload["status"] == "posted"
    text = (output / "comment.md").read_text(encoding="utf-8")
    extracted = fmt.extract_block(text, "run-record")
    assert extracted.status == "ok", extracted.reason
    record = extracted.value
    summary = budget_summary(ledger)
    assert record.active_minutes == summary["active_seconds"] / 60
    assert record.user_wait_minutes == summary["user_wait_seconds"] / 60
    assert record.started_at == datetime.fromisoformat(summary["started_at"].replace("Z", "+00:00"))
    assert record.ended_at == record.started_at + timedelta(seconds=summary["wall_seconds"])
    assert record.tasks[0].name == task_name
    assert record.tasks[0].minutes == 12.5
    assert record.stops[0].reason == stop_reason
    assert record.resumes == 2
    assert record.review_cycles == 3
    assert record.actual_size == expected_size
    assert record.issue.repository == REPOSITORY
    assert record.issue.number == 1
    assert len(posted_calls(fake)) == 1
    sent = json.loads(fake.post_input.read_text(encoding="utf-8"))
    assert sent["body"] == text
    scan = json.loads(fake.gitleaks_log.read_text(encoding="utf-8"))
    assert scan["files"] == ["comment.md"]
    assert scan["config_env"] == [None, None]
    assert scan["ignore_empty"] is True


def test_inspect_returns_the_estimate_and_the_size_label_separately(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    metadata = fmt.IssueMetadata.model_validate_json(
        json.dumps(
            {
                "filed_on": "2026-01-01",
                "bases": [{"repository": REPOSITORY, "branch": "main", "sha": "a" * 40}],
                "estimate": {
                    "hours_low": 2,
                    "hours_high": 4,
                    "confidence": "medium",
                    "uncertainties": ["外部 API の挙動が未確認"],
                },
                "baselines": [],
                "targets": [],
                "discovery": {"links": [], "note": None},
                "title_language": "ja",
                "undetermined": [],
            }
        )
    )
    configure(fake, issue_payload(1, body=fmt.render_block(metadata), labels=("size: L",), state="CLOSED"))
    state = tmp_path / "state.json"

    completed = inspect(fake, state)

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["metadata"]["status"] == "ok"
    assert payload["metadata"]["estimate"] == metadata.estimate.model_dump(mode="json")
    assert payload["size"]["status"] == "ok"
    assert payload["size"]["label"] == "L"
    assert json.loads(state.read_text(encoding="utf-8")) == {"repository": REPOSITORY, "number": 1}


def test_inspect_matches_the_shared_size_label_definitions(tmp_path: Path) -> None:
    rules = fmt.load_rules(REPOSITORY)
    definition = next(label for label in rules.labels if label.family == "size")
    case_variant = definition.name.swapcase()
    invalid_spacing = definition.name.replace(": ", ":  ", 1)

    def label_unknowns(name: str) -> list[Any]:
        problems = fmt.check_issue(None, [name], rules).problems
        return [problem for problem in problems if problem.code == "label_unknown"]

    assert label_unknowns(case_variant) == []
    assert label_unknowns(invalid_spacing)
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1, labels=(case_variant,)))
    case_state = tmp_path / "case.json"

    case_result = inspect(fake, case_state)

    assert case_result.returncode == 0, case_result.stderr
    case_size = json.loads(case_result.stdout)["size"]
    assert case_size["status"] == "ok"
    assert case_size["label"] == definition.value
    configure(fake, issue_payload(2, labels=(invalid_spacing,)))
    spacing_state = tmp_path / "spacing.json"

    spacing_result = inspect(fake, spacing_state, number=2)

    assert spacing_result.returncode == 0, spacing_result.stderr
    assert json.loads(spacing_result.stdout)["size"]["status"] == "unknown"


def test_inspect_continues_for_an_old_issue_and_keeps_the_state_when_the_api_fails(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    old_state = tmp_path / "old.json"

    old = inspect(fake, old_state)

    assert old.returncode == 0, old.stderr
    old_payload = json.loads(old.stdout)
    assert old_payload["metadata"]["status"] == "missing"
    assert old_payload["size"]["status"] == "missing"
    configure(fake, issue_payload(2), issue_exit=1)
    failed_state = tmp_path / "failed.json"

    failed = inspect(fake, failed_state, number=2)

    assert failed.returncode == 0, failed.stderr
    failed_payload = json.loads(failed.stdout)
    assert failed_payload["ok"] is False
    assert failed_payload["warning"]
    assert json.loads(failed_state.read_text(encoding="utf-8")) == {"repository": REPOSITORY, "number": 2}


def test_inspect_rejects_an_unregistered_repository_before_creating_state(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"

    completed = run_cli(fake, "inspect", "--repo", "example-owner/example-repo", "--issue", "1", "--state", str(state))

    assert completed.returncode != 0
    assert not state.exists()
    assert not fake.gh_log.exists()


def test_inspect_does_not_replace_an_existing_state(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    state.write_text('{"repository": "example-owner/example-repo", "number": 9}', encoding="utf-8")

    completed = inspect(fake, state)

    assert completed.returncode != 0
    assert state.read_text(encoding="utf-8") == '{"repository": "example-owner/example-repo", "number": 9}'
    assert not fake.gh_log.exists()


def test_inspect_reports_a_pull_request_and_keeps_the_state(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(3, pull_request=True))
    state = tmp_path / "state.json"

    completed = inspect(fake, state, number=3)

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["ok"] is False
    assert json.loads(state.read_text(encoding="utf-8")) == {"repository": REPOSITORY, "number": 3}


def test_post_rejects_a_stop_without_a_stage_before_reading_github(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, datetime(2026, 1, 2, tzinfo=timezone.utc), active_minutes=20)
    request = tmp_path / "request.json"
    write_request(
        request,
        request_payload(state, ledger, stops=[{"reason": "承認待ち\n（2 行目）", "kind": "expected"}]),
    )
    calls_before = len(fake.gh_log.read_text(encoding="utf-8").splitlines()) if fake.gh_log.exists() else 0
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode != 0
    payload = result(output)
    assert payload["status"] == "failed"
    assert payload["stage"] == "compose"
    assert payload["rejection"]["kind"] == "stop_stage"
    assert [op["operation"] for op in payload["rejection"]["next_operations"]] == ["post"]
    assert len(fake.gh_log.read_text(encoding="utf-8").splitlines()) == calls_before
    assert not (output / "comment.md").exists()


def test_post_rejects_a_binding_for_another_number_without_posting(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, datetime(2026, 1, 2, tzinfo=timezone.utc), active_minutes=20)
    request = tmp_path / "request.json"
    write_request(request, request_payload(state, ledger, number=2))
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode != 0
    assert result(output)["status"] == "failed"
    assert posted_calls(fake) == []


def test_post_rejects_a_pull_request_url_for_another_repository(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, datetime(2026, 1, 2, tzinfo=timezone.utc), active_minutes=20)
    request = tmp_path / "request.json"
    write_request(
        request,
        request_payload(
            state,
            ledger,
            outcome="pr_created",
            stops=[],
            pr="https://github.com/example-owner/example-repo/pull/2",
        ),
    )
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode != 0
    assert result(output)["status"] == "failed"
    assert posted_calls(fake) == []


def test_post_does_not_send_a_secret_that_the_scan_flags(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, datetime(2026, 1, 2, tzinfo=timezone.utc), active_minutes=20)
    request = tmp_path / "request.json"
    write_request(
        request,
        request_payload(
            state,
            ledger,
            tasks=[{"name": "SECRET_TOKEN_FOR_FAKE_SCAN", "minutes": 5}],
        ),
    )
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode != 0
    assert result(output)["status"] == "failed"
    assert posted_calls(fake) == []
    scan = json.loads(fake.gitleaks_log.read_text(encoding="utf-8"))
    assert scan["secret"] is True
    assert scan["files"] == ["comment.md"]
    assert scan["config_env"] == [None, None]


def test_an_ambiguous_post_failure_is_reported_without_a_retry_or_success(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1), post_exit=1)
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, datetime(2026, 1, 2, tzinfo=timezone.utc), active_minutes=20)
    request = tmp_path / "request.json"
    write_request(request, request_payload(state, ledger))
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode != 0
    payload = result(output)
    assert payload["status"] == "failed"
    assert payload["outcome"] == "stopped"
    assert fake.post_count.read_text(encoding="utf-8") == "1"
    assert len(posted_calls(fake)) == 1


def test_an_existing_record_on_a_later_page_is_not_posted_again(tmp_path: Path) -> None:
    fake = install_fake(tmp_path)
    configure(fake, issue_payload(1))
    state = tmp_path / "state.json"
    assert inspect(fake, state).returncode == 0
    start = datetime(2026, 1, 2, tzinfo=timezone.utc)
    ledger = tmp_path / "ledger.jsonl"
    write_ledger(ledger, start, active_minutes=20)
    existing = fmt.RunRecord.model_validate_json(
        json.dumps(
            {
                "issue": {"repository": REPOSITORY, "number": 1},
                "skill": "issue-to-pr",
                "session": "session-1",
                "runtime": "test-runtime",
                "model": "test-model",
                "started_at": iso(start),
                "ended_at": iso(start + timedelta(minutes=20)),
                "outcome": "pr_created",
                "active_minutes": 20,
                "user_wait_minutes": 0,
                "tasks": [],
                "actual_size": "XS",
                "stops": [],
                "resumes": 0,
                "review_cycles": None,
                "pr": f"https://github.com/{REPOSITORY}/pull/2",
            }
        )
    )
    comment_url = f"{issue_url(1)}#issuecomment-9"
    configure(
        fake,
        issue_payload(1),
        comment_pages=[
            [{"body": "関係のないコメント", "author_association": "MEMBER", "html_url": issue_url(1)}],
            [
                {
                    "body": fmt.compose_comment("## 以前の実行記録", existing),
                    "author_association": "MEMBER",
                    "html_url": comment_url,
                }
            ],
        ],
    )
    request = tmp_path / "request.json"
    write_request(
        request,
        request_payload(
            state,
            ledger,
            outcome="pr_created",
            stops=[],
            pr=f"https://github.com/{REPOSITORY}/pull/2",
        ),
    )
    output = tmp_path / "record"

    completed = post(fake, request, output)

    assert completed.returncode == 0, completed.stderr
    payload = result(output)
    assert payload["status"] == "already_posted"
    assert payload["url"] == comment_url
    assert posted_calls(fake) == []


def _write_loop_run(
    tmp_path: Path,
    name: str,
    *,
    state: str,
    result: dict[str, object] | None,
    cycles: int,
    finalize_files: bool = False,
) -> tuple[Path, Path]:
    run_dir = tmp_path / "loop" / name
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(
        json.dumps(
            {"run_id": name, "state": state, "options": {"max_cycles": 3}, "base_merge": None, "result": result}
        ),
        encoding="utf-8",
    )
    for number in range(1, cycles + 1):
        (run_dir / f"cycle-{number}.json").write_text(json.dumps({"state": "ended"}), encoding="utf-8")
        if finalize_files:
            # 最終化の結果と試行の記録は cycle-*.json に一致するが、サイクルではない
            (run_dir / f"cycle-{number}.finalize.json").write_text("{}", encoding="utf-8")
            (run_dir / f"cycle-{number}.finalize.json.attempts.json").write_text("{}", encoding="utf-8")
    status = tmp_path / f"{name}.status.json"
    status.write_text(
        json.dumps(
            {
                "status": "ok",
                "run_id": name,
                "run_dir": str(run_dir),
                "state": state,
                "lock_owner": None,
                "owns_lock": False,
                "result": result,
                "cycles": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return run_dir, status


def test_recreated_loop_runs_keep_the_budget_failures_and_cycles(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.jsonl"
    started = datetime.now(timezone.utc) - timedelta(minutes=200)
    ledger.write_text(
        json.dumps(
            {
                "event": "start",
                "at": started.isoformat(),
                "budget_minutes": 480.0,
                "retry_limit": 1,
                "checkpoint_percents": [50, 100],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    chain = tmp_path / "loop-chain.jsonl"
    stopped: dict[str, object] = {
        "outcome": "stopped",
        "ended_by": "abort",
        "stop_reason": "external: head_moved\n日本語の理由",
        "merged": False,
        "cycles": 2,
    }
    first_dir, first_status = _write_loop_run(tmp_path, "run-1", state="ended", result=stopped, cycles=2)
    second_dir, second_status = _write_loop_run(
        tmp_path, "run-2", state="abandoned", result=None, cycles=1, finalize_files=True
    )

    def record(run_dir: Path, status: Path, means: str) -> dict[str, Any]:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "loop-chain",
                "--chain",
                str(chain),
                "--ledger",
                str(ledger),
                "--run-dir",
                str(run_dir),
                "--status-file",
                str(status),
                "--signature",
                "loop:review:head_moved",
                "--applied-means",
                means,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    first = record(first_dir, first_status, "")
    assert first["restart"] is True
    assert first["same_failure"]["mechanical_retry_exhausted"] is False

    second = record(second_dir, second_status, "PUSHED_SHA を照合し直して\n再開")
    # The second run must see the first run's cycles, failure, and the same ledger time.
    assert second["cycles_used"] == 3
    assert "cycle_limit" in second["blockers"]
    assert second["restart"] is False
    assert second["same_failure"]["count"] == 2
    assert second["same_failure"]["mechanical_retry_exhausted"] is True
    assert second["budget"]["active_minutes"] >= 200
    failures = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()[1:]]
    assert [entry["event"] for entry in failures] == ["failure", "failure"]


def test_an_extended_cycle_limit_is_read_by_the_chain_and_the_current_run(tmp_path: Path) -> None:
    ledger = tmp_path / "budget.jsonl"
    started = datetime.now(timezone.utc) - timedelta(minutes=200)
    ledger.write_text(
        json.dumps(
            {
                "event": "start",
                "at": started.isoformat(),
                "budget_minutes": 480.0,
                "retry_limit": 1,
                "checkpoint_percents": [50, 100],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    # cycle 2 で延長（3→5）し、cycle 3 の 2 回目の構造修正を見送った判断を保存する。
    # 呼び出し元が last_decision の理由をそのまま返すことを、置いた理由の到達で確かめる。
    decline_reason = "already_extended"
    cycle_limit: dict[str, object] = {
        "source": "default",
        "requested": 3,
        "effective": 5,
        "extension": {
            "added": 2,
            "before": 3,
            "after": 5,
            "structural_sha": "a" * 40,
            "structural_commit": "b" * 40,
            "investigation": "initial-1",
            "checks_file": str(tmp_path / "checks.md"),
            "fixes": [{"id": "fix-1", "rows": ["row-1"]}],
            "evidence_file": str(tmp_path / "extension.json"),
            "evidence_sha256": "c" * 64,
            "verification_head": "a" * 40,
            "pending": [],
            "run_id": "run-extended",
            "cycle": 2,
            "recorded_at": started.isoformat(),
        },
        "declined": None,
        "last_decision": {
            "reason": decline_reason,
            "run_id": "run-extended",
            "cycle": 3,
            "recorded_at": started.isoformat(),
        },
    }

    def extend(run_dir: Path) -> None:
        path = run_dir / "run.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["options"]["max_cycles"] = 5
        data["cycle_limit"] = cycle_limit
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def record(chain: Path, run_dir: Path, status: Path) -> dict[str, Any]:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "loop-chain",
                "--chain",
                str(chain),
                "--ledger",
                str(ledger),
                "--run-dir",
                str(run_dir),
                "--status-file",
                str(status),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    def chain_status(chain: Path, current: Path | None) -> dict[str, Any]:
        argv = [
            sys.executable,
            str(SCRIPT),
            "loop-chain-status",
            "--chain",
            str(chain),
            "--ledger",
            str(ledger),
        ]
        if current is not None:
            argv += ["--current-run", str(current)]
        completed = subprocess.run(argv, capture_output=True, text=True, check=False)
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)

    pushed: dict[str, object] = {
        "outcome": "fixes_pushed",
        "ended_by": "outcome",
        "stop_reason": None,
        "merged": False,
        "cycles": 3,
    }

    # 延長した run を記録しても、呼び出し元は cycle_limit で止めない。
    extended_dir, extended_status = _write_loop_run(tmp_path, "run-extended", state="ended", result=pushed, cycles=3)
    extend(extended_dir)
    decision = record(tmp_path / "extended-chain.jsonl", extended_dir, extended_status)
    assert decision["restart"] is True
    assert "cycle_limit" not in decision["blockers"]
    assert decision["max_cycles"] == 5
    assert decision["cycle_limit"]["effective"] == 5
    assert decision["cycle_limit"]["last_decision"]["reason"] == decline_reason

    # 連鎖の最後の記録が 3 でも、--current-run は今の run の延長後の上限を返す。
    prior_dir, prior_status = _write_loop_run(
        tmp_path, "run-prior", state="ended", result={**pushed, "cycles": 1}, cycles=1
    )
    prior_chain = tmp_path / "prior-chain.jsonl"
    record(prior_chain, prior_dir, prior_status)
    current_dir, _ = _write_loop_run(tmp_path, "run-current", state="running", result=None, cycles=0)
    extend(current_dir)
    current_status = chain_status(prior_chain, current_dir)
    assert current_status["max_cycles"] == 5
    assert current_status["cycle_limit"]["effective"] == 5
    assert current_status["cycle_limit"]["last_decision"]["reason"] == decline_reason

    # --current-run が無くても、連鎖の末尾の記録の cycle_limit と保存した理由を返す
    # （経路によって項目が落ちる表に出ない失敗の代表）
    without_current = chain_status(tmp_path / "extended-chain.jsonl", None)
    assert without_current["cycle_limit"]["effective"] == 5
    assert without_current["cycle_limit"]["last_decision"]["reason"] == decline_reason
    # cycle_limit の保存が無い旧い記録は null（推し量らない）
    assert chain_status(prior_chain, None)["cycle_limit"] is None


def test_a_lost_create_response_does_not_create_a_second_pull_request(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH_PR, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    head_sha = "a" * 40
    head = "feat/x"
    state = tmp_path / "prs.json"
    owner, name = REPOSITORY.split("/")

    def existing_pr(number: int, pr_state: str, head_owner: str, *, fork: bool) -> dict[str, object]:
        return {
            "number": number,
            "url": f"https://github.com/{REPOSITORY}/pull/{number}",
            "state": pr_state,
            "baseRefName": "main",
            "headRefName": head,
            "headRefOid": head_sha if fork else "b" * 40,
            "headRepository": {"name": name},
            "headRepositoryOwner": {"login": head_owner},
            "isCrossRepository": fork,
        }

    # A closed PR from before this attempt and a fork's open PR must not block creation.
    initial_prs = [
        existing_pr(7, "CLOSED", owner.swapcase(), fork=False),
        existing_pr(8, "OPEN", "someone", fork=True),
    ]
    write_request(state, {"create_calls": 0, "head_sha": head_sha, "prs": initial_prs})
    body = tmp_path / "body.md"
    body.write_text("本文\n", encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_PR_STATE": str(state)}

    def run(output: Path, *extra: str) -> tuple[int, dict[str, Any]]:
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "pr-create",
                "--repo",
                REPOSITORY,
                "--base",
                "main",
                "--head",
                head,
                "--head-sha",
                head_sha,
                "--title",
                "題名",
                "--body-file",
                str(body),
                "--output",
                str(output),
                "--reread-interval",
                "0",
                *extra,
            ],
            capture_output=True,
            text=True,
            check=False,
            env={**env, "FAKE_GH_PR_OUTPUT": str(output)},
        )
        assert completed.stdout, completed.stderr
        return completed.returncode, json.loads(completed.stdout)

    first_output = tmp_path / "pr-create-1.json"
    code, first = run(first_output)
    assert code == 0
    assert first["status"] == "created"
    assert first["recovered"] is True
    remote = json.loads(state.read_text(encoding="utf-8"))
    assert first["pr"]["number"] == remote["prs"][-1]["number"]

    second_output = tmp_path / "pr-create-2.json"
    code, second = run(second_output, "--previous", str(first_output))
    assert code == 0
    assert second["status"] == "already_exists"
    assert second["pr"] == first["pr"]

    # If the created PR is no longer visible, the attempt record still prevents another create.
    write_request(state, {**remote, "prs": initial_prs})
    code, third = run(tmp_path / "pr-create-3.json", "--previous", str(second_output))
    assert code == 1
    assert third["status"] == "outcome_unknown"
    assert json.loads(state.read_text(encoding="utf-8"))["create_calls"] == 1


def test_retrying_with_an_existing_create_checkpoint_only_reconciles(tmp_path: Path) -> None:
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH_PR, encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
    head_sha = "a" * 40
    state = tmp_path / "prs.json"
    # GitHub has not shown the PR from the first attempt in its list yet.
    write_request(state, {"create_calls": 1, "head_sha": head_sha, "prs": []})
    checkpoint = tmp_path / "first attempt.json"
    write_request(checkpoint, {"status": "creating", "create_attempted": True, "seen_before": []})
    original = checkpoint.read_bytes()
    body = tmp_path / "body.md"
    body.write_text("本文\n", encoding="utf-8")
    args = [
        "--repo",
        REPOSITORY,
        "--base",
        "main",
        "--head",
        "feat/x",
        "--head-sha",
        head_sha,
        "--title",
        "題名",
        "--body-file",
        str(body),
        "--reread-interval",
        "0",
    ]

    def run(output: Path, command: list[str]) -> tuple[int, dict[str, Any]]:
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), *command, *args],
            capture_output=True,
            text=True,
            check=False,
            env={
                **os.environ,
                "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
                "FAKE_GH_PR_STATE": str(state),
                "FAKE_GH_PR_OUTPUT": str(output),
            },
        )
        assert completed.stdout, completed.stderr
        return completed.returncode, json.loads(completed.stdout)

    code, rejected = run(checkpoint, ["pr-create", "--output", str(checkpoint)])
    assert code == 2
    operation = shlex.split(rejected["rejection"]["next_operations"][0]["operation"])
    assert "--previous" in operation
    new_output = tmp_path / "second attempt.json"
    operation[operation.index("--output") + 1] = str(new_output)
    code, retried = run(new_output, operation)
    assert code == 1
    assert retried["status"] == "outcome_unknown"
    assert json.loads(state.read_text(encoding="utf-8"))["create_calls"] == 1
    assert checkpoint.read_bytes() == original
