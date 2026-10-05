"""Fake the GitHub process boundary, not the finalization safety policy."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review.loop_finalize_models import (
    FinalizationRequest,
    FinalizationResult,
    FinalizationStepStatus,
    IssueReference,
    IssueSnapshot,
)
from tools.herdr_pr_review.loop_git import PullRequestSnapshot
from tools.herdr_pr_review.loop_github import (
    GitHubFinalizationAdapter,
    GitHubFinalizationError,
    assess_issue_completion,
    issue_progress_marker,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository

HEAD = "a" * 40
MERGE = "b" * 40
TARGET = PullRequestTarget(repository=Repository.PUBLIC, number=533)
ISSUE = IssueReference(repository="other/project", number=7, url="https://github.com/other/project/issues/7")
MARKER = "<!-- maatlog-pr-review-loop:finalization:usaturn/maatlog#533 -->"


def _pr(target: PullRequestTarget = TARGET, **changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "number": target.number,
        "html_url": f"https://github.com/{target.repository.value}/pull/{target.number}",
        "state": "open",
        "merged": False,
        "draft": False,
        "mergeable": True,
        "mergeable_state": "clean",
        "merge_commit_sha": None,
        "base": {"ref": "main", "sha": "c" * 40},
        "head": {"sha": HEAD, "ref": "feature/533", "repo": {"full_name": "contributor/project"}},
    }
    payload.update(changes)
    return payload


def public_workflow_runs(head_sha: str) -> list[dict[str, Any]]:
    """PR and PR-target workflows: three matrix successes, scan success, two skips."""
    return [
        {"name": name, "head_sha": head_sha, "status": "completed", "conclusion": conclusion}
        for name, conclusion in (
            ("verify (full)", "success"),
            ("verify (minimum)", "success"),
            ("verify (latest)", "success"),
            ("secret-scan", "skipped"),
            ("verify", "skipped"),
            ("secret-scan", "success"),
        )
    ]


def _node(repository: str, number: int, kind: str = "Issue") -> dict[str, Any]:
    return {
        "__typename": kind,
        "number": number,
        "url": f"https://github.com/{repository}/{'issues' if kind == 'Issue' else 'pull'}/{number}",
        "repository": {"nameWithOwner": repository},
    }


def _page(nodes: list[dict[str, Any]], cursor: str | None = None) -> dict[str, Any]:
    return {"nodes": nodes, "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}}


def _query_selections(query: str, field: str) -> list[str]:
    """Read nested selections at the emitted GraphQL boundary, without a live API."""
    selections: list[str] = []
    for match in re.finditer(rf"\b{field}\b(?:\([^)]*\))?\s*\{{", query):
        depth = 1
        end = match.end()
        while depth and end < len(query):
            depth += (query[end] == "{") - (query[end] == "}")
            end += 1
        assert depth == 0, "unterminated GraphQL selection"
        selections.append(query[match.end() : end - 1])
    return selections


def validate_relation_query(query: str) -> str:
    """Reject the invalid Issue/PullRequest fragment spread accepted by old fakes."""
    relation = "closingIssuesReferences" if "closingIssuesReferences" in query else "timelineItems"
    if relation == "closingIssuesReferences":
        (nodes,) = _query_selections(query, "nodes")
        assert not re.search(r"\.\.\.\s+on\s+PullRequest\b", nodes), "PullRequest fragment cannot spread inside Issue"
        selections: list[str] = [nodes]
    else:
        selections = []
        for field in ("source", "subject"):
            unions = _query_selections(query, field)
            assert len(unions) == 2, f"both timeline event types must select {field}"
            for union in unions:
                for kind in ("Issue", "PullRequest"):
                    assert re.search(rf"\.\.\.\s+on\s+{kind}\b", union), f"missing {kind} union fragment"
                    (fields,) = _query_selections(union, kind)
                    selections.append(fields)
    for selection in selections:
        assert all(re.search(rf"\b{field}\b", selection) for field in ("number", "url", "repository", "nameWithOwner"))
    return relation


class FakeGitHub:
    """Stateful API fake: argv controls remote effects; no GitHub commands escape."""

    def __init__(self, target: PullRequestTarget = TARGET) -> None:
        self.target = target
        self.pr = _pr(target)
        self.runs: list[dict[str, Any]] = [
            {"name": "CI", "head_sha": HEAD, "status": "completed", "conclusion": "success"}
        ]
        self.status_pages: list[dict[str, Any]] = [{"sha": HEAD, "total_count": 0, "statuses": []}]
        self.closing_pages = [_page([])]
        self.timeline_pages = [_page([])]
        self.issue_payload: dict[str, Any] = {
            "number": 7,
            "html_url": ISSUE.url,
            "state": "open",
            "body": "- [x] Acceptance met",
        }
        self.children: list[list[dict[str, Any]]] = [[]]
        self.comments: list[dict[str, Any]] = []
        self.comment_pages: list[list[dict[str, Any]]] | None = None
        self.calls: list[tuple[str, ...]] = []
        self.cwds: list[Path | None] = []
        self.merge_confirmed = True
        self.merge_error = False
        self.fail_endpoint: str | None = None
        self.raw_endpoint: tuple[str, str] | None = None

    @property
    def writes(self) -> list[tuple[str, ...]]:
        return [call for call in self.calls if "--method" in call and call[call.index("--method") + 1] != "GET"]

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        check: bool = True,
        shell: bool = False,
        timeout: float | None = None,
        env: Mapping[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = tuple(argv)
        self.calls.append(command)
        self.cwds.append(cwd)
        assert command[:2] == ("gh", "api") and not shell
        endpoint = command[2]
        method = command[command.index("--method") + 1] if "--method" in command else "GET"
        if endpoint == self.fail_endpoint:
            raise subprocess.CalledProcessError(1, command, stderr="unreadable")
        if self.raw_endpoint is not None and endpoint == self.raw_endpoint[0]:
            return subprocess.CompletedProcess(command, 0, self.raw_endpoint[1], "")
        fields = dict(argument.split("=", 1) for argument in command if "=" in argument)
        if endpoint == "graphql":
            relation = validate_relation_query(fields["query"])
            pages = self.closing_pages if relation == "closingIssuesReferences" else self.timeline_pages
            index = 0 if "cursor" not in fields else int(fields["cursor"])
            pr = {"number": self.target.number, "url": self.pr["html_url"], relation: pages[index]}
            payload: Any = {"data": {"repository": {"pullRequest": pr}}}
        elif endpoint == f"repos/{self.target.repository.value}/pulls/{self.target.number}/merge":
            assert method == "PUT"
            if self.merge_confirmed:
                self.pr.update(state="closed", merged=True, merge_commit_sha=MERGE)
            if self.merge_error:
                raise subprocess.CalledProcessError(1, command, stderr="network response lost")
            payload = {"merged": True, "sha": MERGE}
        elif endpoint == f"repos/{self.target.repository.value}/pulls/{self.target.number}":
            payload = self.pr
        elif "/check-runs" in endpoint:
            payload = [{"total_count": len(self.runs), "check_runs": self.runs}]
        elif endpoint.endswith("/status?per_page=100"):
            payload = self.status_pages
        elif endpoint == "user":
            payload = {"login": "controller", "id": 10}
        elif endpoint == "repos/other/project/issues/7/sub_issues?per_page=100":
            payload = self.children
        elif endpoint.startswith("repos/other/project/issues/comments/"):
            comment_id = int(endpoint.rsplit("/", 1)[1])
            comment = next(comment for comment in self.comments if comment["id"] == comment_id)
            comment["body"] = fields["body"]
            payload = comment
        elif endpoint == "repos/other/project/issues/7/comments?per_page=100":
            payload = self.comment_pages if self.comment_pages is not None else [self.comments]
        elif endpoint == "repos/other/project/issues/7/comments":
            comment = {"id": 99, "body": fields["body"], "user": {"id": 10, "login": "controller"}}
            self.comments.append(comment)
            payload = comment
        elif endpoint == "repos/other/project/issues/7":
            if method == "PATCH":
                self.issue_payload["state"] = fields["state"]
            payload = self.issue_payload
        else:
            raise AssertionError(f"unexpected API call: {command}")
        return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")


def test_merge_uses_explicit_repository_and_expected_sha(tmp_path: Path) -> None:
    # Removing the guarded SHA, scoping, or remote confirmation breaks this test.
    runner = FakeGitHub()
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    assert adapter.merge(TARGET, expected_head_sha=HEAD) == MERGE
    writes = runner.writes
    assert len(writes) == 1
    assert writes[0][2] == "repos/usaturn/maatlog/pulls/533/merge"
    assert "PUT" in writes[0] and f"sha={HEAD}" in writes[0] and "merge_method=merge" in writes[0]
    assert not any("admin" in arg or "force" in arg or "bypass" in arg for arg in writes[0])
    assert runner.calls[-1][2] == "repos/usaturn/maatlog/pulls/533"
    assert all(cwd == tmp_path for cwd in runner.cwds)


@pytest.mark.parametrize("case", ["workflow", "skipped", "neutral", "legacy-with-skipped", "legacy-only"])
def test_public_merges_terminal_nonfailure_checks_with_positive_success(tmp_path: Path, case: str) -> None:
    # Requiring every conclusion to be success incorrectly blocks normal public workflows.
    runner = FakeGitHub()
    if case == "workflow":
        runner.runs = public_workflow_runs(HEAD)
    elif case == "legacy-only":
        runner.runs = []
    else:
        runner.runs.append(
            {
                "name": "optional",
                "head_sha": HEAD,
                "status": "completed",
                "conclusion": "neutral" if case == "neutral" else "skipped",
            }
        )
        if case == "legacy-with-skipped":
            runner.runs.pop(0)
    if case.startswith("legacy"):
        runner.status_pages = [
            {"sha": HEAD, "total_count": 1, "statuses": [{"context": "external", "state": "success"}]}
        ]
    assert GitHubFinalizationAdapter(tmp_path, runner=runner).merge(TARGET, expected_head_sha=HEAD) == MERGE
    assert len(runner.writes) == 1
    assert runner.writes[0][2] == "repos/usaturn/maatlog/pulls/533/merge"
    assert "PUT" in runner.writes[0] and f"sha={HEAD}" in runner.writes[0]


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "stale",
        "pending",
        "failed",
        "null",
        "unknown",
        "neutral",
        "skipped",
        "skipped-neutral",
        "cancelled",
        "timed_out",
        "action_required",
        "startup_failure",
        "status-failed",
        "status-pending",
        "status-stale",
    ],
)
def test_public_requires_current_green_checks(tmp_path: Path, case: str) -> None:
    # Treating absent/non-green/other-SHA evidence as successful would permit a write.
    runner = FakeGitHub()
    if case == "missing":
        runner.runs = []
    elif case == "stale":
        runner.runs[0]["head_sha"] = "c" * 40
    elif case == "pending":
        runner.runs[0].update(status="in_progress", conclusion=None)
    elif case.startswith("status-"):
        runner.status_pages = [
            {
                "sha": "c" * 40 if case == "status-stale" else HEAD,
                "total_count": 1,
                "statuses": [{"context": "external", "state": "pending" if case == "status-pending" else "failure"}],
            }
        ]
    elif case == "skipped-neutral":
        runner.runs[0]["conclusion"] = "skipped"
        runner.runs.append({"name": "optional", "head_sha": HEAD, "status": "completed", "conclusion": "neutral"})
    else:
        runner.runs[0]["conclusion"] = {"failed": "failure", "null": None}.get(case, case)
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(TARGET, expected_head_sha=HEAD)
    assert runner.writes == []


@pytest.mark.parametrize("bad_first", [False, True])
@pytest.mark.parametrize(
    ("status", "conclusion"),
    [("completed", "failure"), ("in_progress", None), ("queued", None)],
)
def test_public_same_name_success_does_not_hide_failure_or_pending(
    tmp_path: Path, bad_first: bool, status: str, conclusion: str | None
) -> None:
    # Deduplicating by name instead of checking all evidence must not hide a bad run.
    runner = FakeGitHub()
    runner.runs.insert(
        0 if bad_first else 1, {"name": "CI", "head_sha": HEAD, "status": status, "conclusion": conclusion}
    )
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(TARGET, expected_head_sha=HEAD)
    assert runner.writes == []


@pytest.mark.parametrize("state", ["failure", "pending"])
def test_public_legacy_same_name_failure_or_pending_cannot_be_hidden(tmp_path: Path, state: str) -> None:
    runner = FakeGitHub()
    runner.status_pages = [{"sha": HEAD, "total_count": 1, "statuses": [{"context": "CI", "state": state}]}]
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(TARGET, expected_head_sha=HEAD)
    assert runner.writes == []


@pytest.mark.parametrize("repository", [Repository.PARENT, Repository.PUBLIC])
@pytest.mark.parametrize(
    "changes",
    [
        {"draft": True},
        {"state": "closed"},
        {"mergeable": False},
        {"mergeable": None},
        {"mergeable_state": "unknown"},
        {"mergeable_state": "blocked"},
        {"mergeable_state": "behind"},
    ],
)
def test_parent_waiver_does_not_bypass_merge_restrictions(
    tmp_path: Path, repository: Repository, changes: dict[str, Any]
) -> None:
    target = PullRequestTarget(repository=repository, number=533)
    runner = FakeGitHub(target)
    runner.pr.update(changes)
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(target, expected_head_sha=HEAD)
    assert runner.writes == []


def test_parent_waiver_allows_failed_checks_without_bypass(tmp_path: Path) -> None:
    target = PullRequestTarget(repository=Repository.PARENT, number=533)
    runner = FakeGitHub(target)
    runner.pr["mergeable_state"] = "unstable"
    runner.runs[0]["conclusion"] = "failure"
    assert GitHubFinalizationAdapter(tmp_path, runner=runner).merge(target, expected_head_sha=HEAD) == MERGE
    assert runner.writes[0][2] == "repos/usaturn/maatlog-poc/pulls/533/merge"


@pytest.mark.parametrize("case", ["stale-head", "wrong-identity", "accepted-only", "lost-response"])
def test_merge_rejects_stale_identity_and_reconciles_uncertain_responses(tmp_path: Path, case: str) -> None:
    runner = FakeGitHub()
    if case == "stale-head":
        runner.pr["head"]["sha"] = "c" * 40
    elif case == "wrong-identity":
        runner.pr["html_url"] = "https://github.com/unrelated/project/pull/533"
    elif case == "accepted-only":
        runner.merge_confirmed = False
    else:
        runner.merge_error = True
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    if case == "lost-response":
        assert adapter.merge(TARGET, expected_head_sha=HEAD) == MERGE
        assert len(runner.writes) == 1
    else:
        with pytest.raises(GitHubFinalizationError):
            adapter.merge(TARGET, expected_head_sha=HEAD)
        assert len(runner.writes) == (1 if case == "accepted-only" else 0)


@pytest.mark.parametrize("has_closing_issue", [False, True])
def test_linked_issues_use_schema_valid_selections_even_when_closing_is_empty(
    tmp_path: Path, has_closing_issue: bool
) -> None:
    # An invalid PullRequest fragment in Issue-only nodes fails even with zero linked Issues.
    runner = FakeGitHub()
    if has_closing_issue:
        runner.closing_pages = [_page([_node("other/project", 7)])]
    refs = GitHubFinalizationAdapter(tmp_path, runner=runner).linked_issues(TARGET)
    assert refs == ((ISSUE,) if has_closing_issue else ())
    assert runner.writes == []


def test_linked_issues_validate_identity_and_paginate(tmp_path: Path) -> None:
    # Losing a page, parsing incidental mentions, or dropping owner/repo breaks the result.
    runner = FakeGitHub()
    runner.pr["body"] = "Incidental #999 and unrelated/project#10"
    runner.closing_pages = [_page([_node("other/project", 7)], "1"), _page([_node("other/project", 7)])]
    own = _node("usaturn/maatlog", 533, "PullRequest")
    runner.timeline_pages = [
        _page([{"__typename": "ConnectedEvent", "source": own, "subject": _node("third/repo", 9)}], "1"),
        _page(
            [
                {"__typename": "ConnectedEvent", "source": _node("other/project", 8), "subject": own},
                {"__typename": "DisconnectedEvent", "source": own, "subject": _node("third/repo", 9)},
            ]
        ),
    ]
    refs = GitHubFinalizationAdapter(tmp_path, runner=runner).linked_issues(TARGET)
    assert [(ref.repository, ref.number) for ref in refs] == [("other/project", 7), ("other/project", 8)]
    assert refs[0].url == "https://github.com/other/project/issues/7"
    assert len(runner.calls) == 4
    assert all("owner=usaturn" in call and "name=maatlog" in call and "number=533" in call for call in runner.calls)


@pytest.mark.parametrize("case", ["url", "number", "pr", "missing", "graphql-error", "pagination"])
def test_linked_issues_fail_closed_on_malformed_relations(tmp_path: Path, case: str) -> None:
    runner = FakeGitHub()
    node = _node("other/project", 7)
    if case == "url":
        node["url"] = "https://github.com/other/project/issues/8"
    elif case == "number":
        node["number"] = True
    elif case == "pr":
        node = _node("other/project", 7, "PullRequest")
    elif case == "missing":
        runner.fail_endpoint = "graphql"
    elif case == "graphql-error":
        runner.raw_endpoint = ("graphql", json.dumps({"errors": [{"message": "cannotSpreadFragment"}]}))
    runner.closing_pages = [_page([node])]
    if case == "pagination":
        runner.closing_pages[0]["pageInfo"] = {"hasNextPage": True, "endCursor": None}
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).linked_issues(TARGET)
    assert runner.writes == []


@pytest.mark.parametrize(
    ("body", "open_children", "eligible", "reason"),
    [
        ("- [x] Task\n- [X] Acceptance", 0, True, "checked"),
        ("- [x] Task\n- [ ] Acceptance", 0, False, "unchecked"),
        ("All done", 0, False, "checkbox"),
        ("", 0, False, "checkbox"),
        ("- [x] Task\nPost-merge audit required", 0, False, "audit"),
        ("- [x] Task\nRemaining work: integration", 0, False, "remaining"),
        ("- [x] Task", 1, False, "child"),
        ("```markdown\n- [x] example\n```", 0, False, "checkbox"),
    ],
)
def test_issue_completion_requires_checked_requirements_and_no_open_children(
    body: str, open_children: int, eligible: bool, reason: str
) -> None:
    # Removing any conservative blocker would wrongly report an Issue complete.
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=body, open_child_count=open_children)
    assessment = assess_issue_completion(snapshot)
    assert assessment.close_eligible is eligible
    assert reason in assessment.reason.lower()


@pytest.mark.parametrize("prefix", ["-", "*", "+", "1.", "1)", "> -", "    -"])
@pytest.mark.parametrize("label", ["#491", "`herdr.py:29`", "x", "X", " ", "?", ""])
@pytest.mark.parametrize("suffix", ["(https://example.invalid/docs)", "[ref]", "[]", "[x]", "[X]", "[ ]", "[?]"])
def test_link_labels_are_not_requirement_checkboxes(prefix: str, label: str, suffix: str) -> None:
    # Counting a reference continuation or its second label rejects genuine completed tasks.
    link = f"[{label}]{suffix}"
    snapshot = IssueSnapshot(
        reference=ISSUE,
        state="OPEN",
        body=f"{prefix} {link}\n- [x] Implemented {link}\n- [X] Tested",
        open_child_count=0,
    )
    assessment = assess_issue_completion(snapshot)
    assert assessment.close_eligible is True
    assert assessment.reason.startswith("all 2 declared requirements")
    # Links alone are not evidence of completed requirements, even with label x.
    assert not assess_issue_completion(snapshot.model_copy(update={"body": f"{prefix} {link}"})).close_eligible


@pytest.mark.parametrize("prefix", ["", "- ", "* ", "+ ", "1. ", "1) ", "> - ", "    "])
@pytest.mark.parametrize("label", ["#491", "`herdr.py:29`", "x", "X", "?", " ref "])
def test_reference_definitions_are_not_requirement_checkboxes(prefix: str, label: str) -> None:
    # A nonblank link definition cannot block real tasks or prove completion on its own.
    definition = f"{prefix}[{label}]: https://example.invalid/docs"
    snapshot = IssueSnapshot(
        reference=ISSUE, state="OPEN", body=f"- [x] Implemented\n{definition}", open_child_count=0
    )
    assessment = assess_issue_completion(snapshot)
    assert assessment.close_eligible is True
    assert assessment.reason.startswith("all 1 declared requirements")
    assert not assess_issue_completion(snapshot.model_copy(update={"body": definition})).close_eligible


@pytest.mark.parametrize(
    "malformed",
    ["- [ ]Done", "- [xx]bad", "- [x]Done", "- [ ]: Acceptance", "- []: Acceptance", "- [\t]: Acceptance"],
)
def test_adjacent_text_and_blank_definitions_cannot_hide_incomplete_requirements(malformed: str) -> None:
    # A strict declaration boundary must not make broad candidate detection ignore malformed tasks.
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=f"- [x] Implemented\n{malformed}", open_child_count=0)
    assert assess_issue_completion(snapshot).close_eligible is False


@pytest.mark.parametrize(
    "body",
    ["- [x][ref]", "- [x][]", "- [x]: https://example.invalid/docs", "- [x]Done"],
)
def test_link_or_adjacent_checked_label_alone_cannot_authorize_issue_close(tmp_path: Path, body: str) -> None:
    # Treating these labels as declarations used to permit an actual Issue state PATCH.
    runner = FakeGitHub()
    runner.issue_payload["body"] = body
    with pytest.raises(GitHubFinalizationError, match="closure is unproven"):
        GitHubFinalizationAdapter(tmp_path, runner=runner).update_issue(ISSUE, body=MARKER + "\ncomplete", close=True)
    assert runner.writes == []
    assert runner.issue_payload["state"] == "open"


@pytest.mark.parametrize("link", ["[x][ref]", "[ ][ref]", "[docs][]", "[docs][x]", "[docs][ ]", "[docs][?]"])
def test_checked_task_with_reference_links_can_close_issue(tmp_path: Path, link: str) -> None:
    runner = FakeGitHub()
    runner.issue_payload["body"] = f"- [x] Implemented {link}\n[x]: https://example.invalid/docs"
    receipt = GitHubFinalizationAdapter(tmp_path, runner=runner).update_issue(
        ISSUE, body=MARKER + "\ncomplete", close=True
    )
    assert receipt.state == "CLOSED"
    assert runner.issue_payload["state"] == "closed"
    assert len(runner.writes) == 2  # one owned progress comment and one Issue close


def test_issue_reads_paginated_children_and_rejects_unreadable_children(tmp_path: Path) -> None:
    runner = FakeGitHub()
    runner.children = [
        [{"number": 8, "html_url": "https://github.com/other/project/issues/8", "state": "open"}],
        [{"number": 9, "html_url": "https://github.com/other/project/issues/9", "state": "closed"}],
    ]
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    assert adapter.issue(ISSUE).open_child_count == 1
    assert "--paginate" in runner.calls[-1] and "--slurp" in runner.calls[-1]
    runner.fail_endpoint = "repos/other/project/issues/7/sub_issues?per_page=100"
    with pytest.raises(GitHubFinalizationError):
        adapter.issue(ISSUE)


def test_issue_upsert_preserves_other_authors(tmp_path: Path) -> None:
    # Choosing association/marker alone would overwrite the other author's comment.
    runner = FakeGitHub()
    runner.comments = [
        {"id": 11, "body": MARKER + "\nother", "user": {"id": 20, "login": "other"}},
        {"id": 12, "body": MARKER + "\nold", "user": {"id": 10, "login": "controller"}},
    ]
    runner.comment_pages = [[runner.comments[0]], [runner.comments[1]]]
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    body = MARKER + "\nMerged PR https://github.com/usaturn/maatlog/pull/533"
    adapter.update_issue(ISSUE, body=body, close=False)
    adapter.update_issue(ISSUE, body=body, close=False)
    assert runner.comments[0]["body"] == MARKER + "\nother"
    assert runner.comments[1]["body"] == body
    assert len(runner.writes) == 1
    assert runner.writes[0][2] == "repos/other/project/issues/comments/12"
    assert issue_progress_marker(TARGET) == MARKER


def test_issue_create_and_close_are_idempotent(tmp_path: Path) -> None:
    runner = FakeGitHub()
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    adapter.update_issue(ISSUE, body=MARKER + "\ncomplete", close=True)
    adapter.update_issue(ISSUE, body=MARKER + "\ncomplete", close=True)
    assert runner.issue_payload["state"] == "closed"
    assert len(runner.comments) == 1
    assert len(runner.writes) == 2
    assert "POST" in runner.writes[0] and "PATCH" in runner.writes[1]


@pytest.mark.parametrize("case", ["missing-marker", "duplicate-owned", "incomplete", "pr-instead-of-issue"])
def test_issue_update_rejects_ambiguous_or_unsafe_writes(tmp_path: Path, case: str) -> None:
    runner = FakeGitHub()
    body = MARKER + "\nprogress"
    if case == "missing-marker":
        body = "unmarked progress"
    elif case == "duplicate-owned":
        runner.comments = [{"id": n, "body": body, "user": {"id": 10, "login": "controller"}} for n in (1, 2)]
    elif case == "incomplete":
        runner.issue_payload["body"] = "- [ ] Remaining task"
    else:
        runner.issue_payload["pull_request"] = {"url": "https://api.github.com/repos/other/project/pulls/7"}
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).update_issue(ISSUE, body=body, close=True)
    assert runner.writes == []


@pytest.mark.parametrize(
    "changes",
    [{"number": True}, {"repository": "../project"}, {"url": "https://github.com/other/project/pull/7"}],
)
def test_issue_reference_is_strict(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        IssueReference.model_validate({**ISSUE.model_dump(), **changes})


def test_finalization_records_bind_target_and_confirmed_merge() -> None:
    snapshot = PullRequestSnapshot(
        target=TARGET, head_repository="contributor/project", head_branch="feature/533", head_sha=HEAD, state="OPEN"
    )
    request = FinalizationRequest(
        target=TARGET, reviewed_snapshot=snapshot, review_completed=True, final_classifications=(), fixes_made=False
    )
    assert request.reviewed_snapshot.head_sha == HEAD
    with pytest.raises(ValidationError):
        FinalizationRequest(
            target=PullRequestTarget(repository=Repository.PARENT, number=533),
            reviewed_snapshot=snapshot,
            review_completed=True,
            final_classifications=(),
            fixes_made=False,
        )
    with pytest.raises(ValidationError):
        FinalizationResult(target=TARGET, reviewed_head_sha=HEAD, merge_status=FinalizationStepStatus.SUCCEEDED)
    result = FinalizationResult(
        target=TARGET, reviewed_head_sha=HEAD, merge_status=FinalizationStepStatus.SUCCEEDED, merge_sha=MERGE
    )
    assert FinalizationResult.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize(
    "body",
    [
        "- [x] Implemented\n- [ ]",
        "- [x] Implemented\n- [?] Acceptance undecided",
        "- [x] Implemented\n- [xx] Invalid state",
        "- [x] Implemented\n- [] Empty state",
        "- [x] Implemented\n- [x]",
        "- [x] Implemented\nIntegration is still pending",
        "- [x] Implemented\n未完の受け入れ条件あり",
    ],
)
def test_ambiguous_requirements_never_prove_issue_completion(body: str) -> None:
    # Ignoring malformed/empty checkboxes or pending prose can wrongly close an Issue.
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=body, open_child_count=0)
    assert assess_issue_completion(snapshot).close_eligible is False


@pytest.mark.parametrize(
    "endpoint",
    [
        "repos/other/project/issues/7/sub_issues?per_page=100",
        "repos/other/project/issues/7/comments?per_page=100",
    ],
)
def test_missing_paginated_issue_evidence_is_not_an_empty_success(tmp_path: Path, endpoint: str) -> None:
    # A missing slurp page must not mean no children/comments, permitting close/duplicate writes.
    runner = FakeGitHub()
    runner.raw_endpoint = (endpoint, "[]")
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).update_issue(ISSUE, body=MARKER + "\nprogress", close=True)
    assert runner.writes == []


@pytest.mark.parametrize("case", ["bad-author", "wrong-comment", "lost-comment", "lost-close"])
def test_issue_write_responses_cannot_claim_unconfirmed_success(tmp_path: Path, case: str) -> None:
    # A success payload with a foreign author/wrong comment or a lost response is not proof.
    class UncertainRunner(FakeGitHub):
        uncertain = True

        def __call__(
            self,
            argv: Sequence[str],
            *,
            cwd: Path | None = None,
            check: bool = True,
            shell: bool = False,
            timeout: float | None = None,
            env: Mapping[str, str] | None = None,
        ) -> subprocess.CompletedProcess[str]:
            result = super().__call__(argv, cwd=cwd, check=check, shell=shell, timeout=timeout, env=env)
            if "--method" not in argv or not self.uncertain:
                return result
            endpoint = argv[2]
            if endpoint.endswith("/comments") and case in {"bad-author", "wrong-comment"}:
                payload = json.loads(result.stdout)
                if case == "bad-author":
                    payload["user"]["id"] = 20
                else:
                    payload["body"] = MARKER + "\nnot the requested progress"
                return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
            if (endpoint.endswith("/comments") and case == "lost-comment") or (
                endpoint.endswith("/issues/7") and case == "lost-close"
            ):
                raise subprocess.TimeoutExpired(argv, 30)
            return result

    runner = UncertainRunner()
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    with pytest.raises(GitHubFinalizationError) as caught:
        adapter.update_issue(ISSUE, body=MARKER + "\ncomplete", close=True)
    assert caught.value.status is FinalizationStepStatus.UNKNOWN
    # Retrying reconciles marker/state instead of repeating an already completed remote effect.
    runner.uncertain = False
    adapter.update_issue(ISSUE, body=MARKER + "\ncomplete", close=True)
    assert len(runner.comments) == 1
    assert runner.issue_payload["state"] == "closed"


@pytest.mark.parametrize("body", ["    - [x] code example", "<!--\n- [x] hidden example"])
def test_ambiguous_markdown_is_not_declared_complete(body: str) -> None:
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=body, open_child_count=0)
    assert assess_issue_completion(snapshot).close_eligible is False


def test_explicit_link_event_validates_its_pr_repository(tmp_path: Path) -> None:
    # A URL alone must not conceal a mismatched source repository identity.
    runner = FakeGitHub()
    own = _node("usaturn/maatlog", 533, "PullRequest")
    own["repository"]["nameWithOwner"] = "unrelated/project"
    runner.timeline_pages = [
        _page([{"__typename": "ConnectedEvent", "source": own, "subject": _node("other/project", 7)}])
    ]
    with pytest.raises(GitHubFinalizationError):
        GitHubFinalizationAdapter(tmp_path, runner=runner).linked_issues(TARGET)
    assert runner.writes == []


@pytest.mark.parametrize(
    "unsupported", ["> - [ ] Acceptance", "> > - [ ] Acceptance", "- [x] Task > - [ ] Acceptance"]
)
def test_issue_completion_rejects_unsupported_checklist_syntax(unsupported: str) -> None:
    # Ignoring a task-shaped declaration outside supported list syntax must not prove completion.
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body="- [x] Task\n" + unsupported, open_child_count=0)
    assessment = assess_issue_completion(snapshot)
    assert assessment.close_eligible is False
    assert "ambiguous" in assessment.reason.lower() or "unsupported" in assessment.reason.lower()


@pytest.mark.parametrize("delimiter", ["```", "~~~"])
def test_fence_delimiter_with_trailing_text_does_not_expose_example_checkboxes(delimiter: str) -> None:
    # A text-bearing delimiter cannot close the example block; its checklist remains code.
    body = f"{delimiter}markdown\n{delimiter}not-a-closure\n- [x] Example only"
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=body, open_child_count=0)
    assessment = assess_issue_completion(snapshot)
    assert assessment.close_eligible is False
    assert "checkbox" in assessment.reason.lower()


@pytest.mark.parametrize("repository", [Repository.PARENT, Repository.PUBLIC])
def test_readiness_rejects_check_runs_from_another_sha(tmp_path: Path, repository: Repository) -> None:
    # Decoding must reject foreign-head evidence before repository-specific result waivers apply.
    target = PullRequestTarget(repository=repository, number=533)
    runner = FakeGitHub(target)
    runner.runs[0]["head_sha"] = "c" * 40
    with pytest.raises(GitHubFinalizationError, match="check evidence"):
        GitHubFinalizationAdapter(tmp_path, runner=runner).readiness(target)
    assert runner.writes == []


def test_parent_waiver_rejects_stale_check_evidence_before_merge(tmp_path: Path) -> None:
    # The billing waiver permits failed results, not a check identity from an unreviewed head.
    target = PullRequestTarget(repository=Repository.PARENT, number=533)
    runner = FakeGitHub(target)
    runner.pr["mergeable_state"] = "unstable"
    runner.runs[0].update(head_sha="c" * 40, conclusion="failure")
    with pytest.raises(GitHubFinalizationError, match="check evidence"):
        GitHubFinalizationAdapter(tmp_path, runner=runner).merge(target, expected_head_sha=HEAD)
    assert runner.writes == []


@pytest.mark.parametrize("closing_indent", ["    ", "\t"])
def test_overindented_fence_delimiter_does_not_expose_example_checkboxes(closing_indent: str) -> None:
    # Closing fences allow up to three spaces, not an indented-code-block prefix.
    body = f"```markdown\n{closing_indent}```\n- [x] Example only"
    snapshot = IssueSnapshot(reference=ISSUE, state="OPEN", body=body, open_child_count=0)
    assert assess_issue_completion(snapshot).close_eligible is False


def test_guarded_merge_rejects_same_sha_but_changed_head_identity(tmp_path: Path) -> None:
    runner = FakeGitHub()
    adapter = GitHubFinalizationAdapter(tmp_path, runner=runner)
    snapshot = adapter.readiness(TARGET).snapshot
    runner.pr["head"]["ref"] = "another-branch"
    with pytest.raises(GitHubFinalizationError, match="identity"):
        adapter.merge(TARGET, expected_head_sha=HEAD, expected_snapshot=snapshot)
    assert not runner.writes
