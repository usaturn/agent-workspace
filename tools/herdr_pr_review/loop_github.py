"""Repository-scoped GitHub ports for guarded merges and owned Issue progress."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, cast

from tools.herdr_pr_review.loop_finalize_models import (
    CheckEvidence,
    FinalizationStepStatus,
    IssueCompletionAssessment,
    IssueReference,
    IssueSnapshot,
    IssueUpdateReceipt,
    MergeReadiness,
)
from tools.herdr_pr_review.loop_git import CommandRunner, PullRequestSnapshot, run_command
from tools.herdr_pr_review.loop_models import LoopError
from tools.herdr_pr_review.models import PullRequestTarget, Repository

_MARKER = re.compile(r"<!-- maatlog-pr-review-loop:finalization:(usaturn/maatlog(?:-poc)?)#([1-9][0-9]*) -->")
_ISSUE_URL = re.compile(r"https://github\.com/([^/]+/[^/]+)/issues/([1-9][0-9]*)")
# Blank labels are not reference definitions: malformed unchecked tasks must stay visible.
_NOT_REFERENCE_DEFINITION = r"(?!\[[ \t]*[^ \t\]\n][^\]\n]*\]:)"
_CHECKBOX = re.compile(
    r"^[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+" + _NOT_REFERENCE_DEFINITION + r"\[([^\]\n]*)\](?=[ \t]|$)([^\n]*)$",
    re.MULTILINE,
)
# Candidates deliberately allow malformed adjacency, but not inline/full/collapsed
# links or their second bracket pair (which immediately follows a closing bracket).
_CHECKBOX_CANDIDATE = re.compile(
    r"(?:[-*+]|[0-9]+[.)])[ \t]+"
    + _NOT_REFERENCE_DEFINITION
    + r"\[[^\]\n]*\](?![\[(])|(?<!\])"
    + _NOT_REFERENCE_DEFINITION
    + r"\[[ xX?]?\](?![\[(])"
)
_REMAINING = re.compile(
    r"\b(?:remaining|todo|tbd|pending|incomplete|unfinished)\b|not[ -]complete|follow[ -]?up|残作業|未完|未対応",
    re.IGNORECASE,
)
_AUDIT = re.compile(r"post[ -]merge|after[ -]merge|\baudit\b|マージ後|事後監査", re.IGNORECASE)
_ISSUE_NODE_FIELDS = "__typename ... on Issue { number url repository { nameWithOwner } }"
_NODE_FIELDS = _ISSUE_NODE_FIELDS + " ... on PullRequest { number url repository { nameWithOwner } }"


class GitHubFinalizationError(LoopError):
    """A failed/deferred operation or an unconfirmed remote write outcome."""

    def __init__(
        self,
        detail: str,
        *,
        status: FinalizationStepStatus = FinalizationStepStatus.FAILED,
        comment_confirmed: bool = False,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.comment_confirmed = comment_confirmed


def issue_progress_marker(target: PullRequestTarget) -> str:
    """Stable across runs, but distinct for every repository/PR identity."""
    return f"<!-- maatlog-pr-review-loop:finalization:{target.repository.value}#{target.number} -->"


def assess_issue_completion(snapshot: IssueSnapshot) -> IssueCompletionAssessment:
    """Only explicit checked requirements and no outstanding signals prove completion.

    Fenced examples and HTML comments are not requirements. Signal matching is
    deliberately conservative; prose (including negated/ambiguous signals) is
    never interpreted as proof that remaining work or an audit is complete.
    The caller handles already-closed state separately and never reopens it.
    """
    body = re.sub(r"<!--.*?-->", "", snapshot.body, flags=re.DOTALL)
    lines: list[str] = []
    fence: str | None = None
    for line in body.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if match:
            delimiter = match.group(1)
            if fence is None:
                fence = delimiter
            elif delimiter[0] == fence[0] and len(delimiter) >= len(fence) and not match.group(2).strip(" \t"):
                fence = None
            continue
        if fence is None:
            lines.append(line)
    requirements = "\n".join(lines)
    declarations = _CHECKBOX.findall(requirements)
    boxes = [state for state, _text in declarations]
    if snapshot.open_child_count:
        reason = f"{snapshot.open_child_count} open child Issue(s) remain"
    elif not boxes:
        reason = "no declared acceptance/task checkboxes; completion is unproven"
    elif any(
        _CHECKBOX_CANDIDATE.search(line)
        and (_CHECKBOX.fullmatch(line) is None or len(_CHECKBOX_CANDIDATE.findall(line)) != 1)
        for line in lines
    ):
        reason = "unsupported or ambiguous checklist syntax; completion is unproven"
    elif " " in boxes:
        reason = f"{boxes.count(' ')} unchecked requirement(s) remain"
    elif any(state not in {"x", "X"} or not text.strip() for state, text in declarations):
        reason = "ambiguous or empty requirement checkbox; completion is unproven"
    elif _AUDIT.search(requirements):
        reason = "post-merge/audit signal requires explicit assessment"
    elif _REMAINING.search(requirements):
        reason = "remaining-work signal requires explicit assessment"
    elif (
        "<!--" in body
        or "-->" in body
        or any(re.match(r"^(?: {4}|\t)", line) and _CHECKBOX.fullmatch(line) for line in lines)
    ):
        reason = "ambiguous indented/hidden requirements markup; completion is unproven"
    elif fence is not None:
        reason = "unterminated requirements code fence; completion is ambiguous"
    else:
        return IssueCompletionAssessment(
            close_eligible=True,
            reason=f"all {len(boxes)} declared requirements are checked; no open children or work signals",
        )
    return IssueCompletionAssessment(close_eligible=False, reason=reason)


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return cast(dict[str, Any], value)


def _array(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError("expected a JSON array")
    return cast(list[Any], value)


def _list_pages(value: object) -> list[list[Any]]:
    pages = _array(value)
    if not pages:
        raise ValueError("paginated response has no pages")
    return [_array(page) for page in pages]


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("expected a string")
    return value


def _integer(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def _boolean(value: object) -> bool:
    if type(value) is not bool:
        raise ValueError("expected a boolean")
    return value


class GitHubFinalizationAdapter:
    """All network effects cross an injectable argv runner, pinned to github.com.

    This port does not verify source trees, own leases, order controller steps,
    or grant workers authority. The controller must coordinate those gates.
    """

    def __init__(self, repo_root: Path, *, runner: CommandRunner = run_command) -> None:
        self.repo_root = repo_root.resolve(strict=True)
        self.runner = runner

    def _api(self, endpoint: str, *args: str) -> Any:
        command = ("gh", "api", endpoint, "--hostname", "github.com", *args)
        failure_status = (
            FinalizationStepStatus.UNKNOWN
            if "--method" in args and args[args.index("--method") + 1] != "GET"
            else FinalizationStepStatus.FAILED
        )
        try:
            completed = self.runner(command, cwd=self.repo_root, shell=False, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            raise GitHubFinalizationError(f"GitHub operation failed: {endpoint}", status=failure_status) from error
        if completed.returncode != 0:
            raise GitHubFinalizationError(
                f"GitHub operation failed: {endpoint} (exit {completed.returncode})", status=failure_status
            )
        try:
            payload: Any = json.loads(completed.stdout)
        except (TypeError, ValueError) as error:
            raise GitHubFinalizationError(f"malformed GitHub JSON: {endpoint}", status=failure_status) from error
        if isinstance(payload, dict) and _object(cast(object, payload)).get("errors"):
            raise GitHubFinalizationError(f"GitHub GraphQL errors: {endpoint}")
        return cast(Any, payload)

    @staticmethod
    def _pr_identity(payload: dict[str, Any], target: PullRequestTarget, *, url_field: str) -> None:
        if _integer(payload["number"]) != target.number:
            raise ValueError("PR number mismatch")
        if payload[url_field] != f"https://github.com/{target.repository.value}/pull/{target.number}":
            raise ValueError("PR URL/repository mismatch")

    def _read_pr(self, target: PullRequestTarget) -> tuple[PullRequestSnapshot, dict[str, Any]]:
        try:
            payload = _object(self._api(f"repos/{target.repository.value}/pulls/{target.number}"))
            self._pr_identity(payload, target, url_field="html_url")
            merged = _boolean(payload["merged"])
            state = _string(payload["state"])
            if state not in {"open", "closed"} or (merged and state != "closed"):
                raise ValueError("unknown/inconsistent PR state")
            head = _object(payload["head"])
            snapshot = PullRequestSnapshot(
                target=target,
                head_repository=_string(_object(head["repo"])["full_name"]),
                head_branch=_string(head["ref"]),
                head_sha=_string(head["sha"]),
                state="MERGED" if merged else state.upper(),
                base_branch=_string(_object(payload["base"])["ref"]),
            )
            return snapshot, payload
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError("missing or malformed pull request identity/state") from error

    def _checks(self, target: PullRequestTarget, sha: str) -> tuple[CheckEvidence, ...]:
        prefix = f"repos/{target.repository.value}/commits/{sha}"
        try:
            run_pages = _array(self._api(f"{prefix}/check-runs?per_page=100&filter=latest", "--paginate", "--slurp"))
            status_pages = _array(self._api(f"{prefix}/status?per_page=100", "--paginate", "--slurp"))
            checks: list[CheckEvidence] = []
            run_count = 0
            run_totals: set[int] = set()
            for raw_page in run_pages:
                page = _object(raw_page)
                run_totals.add(_integer(page["total_count"]))
                for raw in _array(page["check_runs"]):
                    run = _object(raw)
                    if _string(run["head_sha"]) != sha:
                        raise ValueError("check-run SHA does not match requested head")
                    checks.append(
                        CheckEvidence(
                            name=run["name"],
                            head_sha=run["head_sha"],
                            status=run["status"],
                            conclusion=run["conclusion"],
                        )
                    )
                    run_count += 1
            status_count = 0
            status_totals: set[int] = set()
            for raw_page in status_pages:
                page = _object(raw_page)
                if _string(page["sha"]) != sha:
                    raise ValueError("commit status SHA does not match requested head")
                status_totals.add(_integer(page["total_count"]))
                for raw in _array(page["statuses"]):
                    status = _object(raw)
                    state = _string(status["state"])
                    checks.append(
                        CheckEvidence(
                            name=status["context"],
                            head_sha=sha,
                            status="completed" if state != "pending" else "pending",
                            conclusion=state if state != "pending" else None,
                        )
                    )
                    status_count += 1
            if run_totals != {run_count} or status_totals != {status_count}:
                raise ValueError("incomplete or inconsistent check pagination")
            return tuple(checks)
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError("missing or malformed current-HEAD check evidence") from error

    def readiness(self, target: PullRequestTarget) -> MergeReadiness:
        """Read exact identity, live head, all merge restrictions, and current CI."""
        snapshot, payload = self._read_pr(target)
        try:
            mergeable = payload["mergeable"]
            if mergeable is not None:
                _boolean(mergeable)
            return MergeReadiness(
                snapshot=snapshot,
                is_draft=_boolean(payload["draft"]),
                mergeable="UNKNOWN" if mergeable is None else "MERGEABLE" if mergeable else "CONFLICTING",
                merge_state_status=_string(payload["mergeable_state"]).upper(),
                checks=self._checks(target, snapshot.head_sha),
                merge_commit_sha=payload["merge_commit_sha"] if snapshot.state == "MERGED" else None,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError("missing or malformed merge readiness") from error

    def merge(
        self,
        target: PullRequestTarget,
        *,
        expected_head_sha: str,
        expected_snapshot: PullRequestSnapshot | None = None,
    ) -> str:
        """Guard the normal REST merge by reviewed SHA and confirm the remote result.

        Even a lost/invalid write response is reconciled once by reading the PR;
        writes are never retried here. Accepted/enqueued is not merged success.
        """
        readiness = self.readiness(target)
        snapshot = readiness.snapshot
        reviewed = expected_snapshot or snapshot
        reason: str | None = None
        if reviewed.base_branch is None:
            reason = "reviewed base branch identity is missing"
        elif expected_snapshot is not None and snapshot != expected_snapshot:
            reason = "live PR identity differs from reviewed snapshot"
        elif snapshot.head_sha != expected_head_sha:
            reason = "live head differs from reviewed HEAD"
        elif snapshot.state != "OPEN":
            reason = "pull request is not open"
        elif readiness.is_draft:
            reason = "pull request is draft"
        elif readiness.mergeable != "MERGEABLE":
            reason = "mergeability is conflicting or unknown"
        elif readiness.merge_state_status not in (
            {"CLEAN", "UNSTABLE"} if target.repository is Repository.PARENT else {"CLEAN"}
        ):
            reason = f"merge restrictions are not satisfied: {readiness.merge_state_status}"
        elif target.repository is Repository.PUBLIC and (
            not any(check.conclusion == "success" for check in readiness.checks)
            or any(
                check.head_sha != expected_head_sha
                or check.status != "completed"
                or check.conclusion not in {"success", "skipped", "neutral"}
                for check in readiness.checks
            )
        ):
            reason = "public CI must be present and green at the reviewed HEAD"
        if reason is not None:
            raise GitHubFinalizationError(reason, status=FinalizationStepStatus.DEFERRED)
        write_error: GitHubFinalizationError | None = None
        try:
            self._api(
                f"repos/{target.repository.value}/pulls/{target.number}/merge",
                "--method",
                "PUT",
                "-f",
                f"sha={expected_head_sha}",
                "-f",
                "merge_method=merge",
            )
        except GitHubFinalizationError as error:
            write_error = error
        try:
            confirmed, payload = self._read_pr(target)
            if confirmed.head_sha != expected_head_sha or confirmed.model_copy(update={"state": "OPEN"}) != reviewed:
                raise ValueError("head/base identity changed during merge")
            if confirmed.state != "MERGED":
                raise ValueError("remote PR is not confirmed merged")
            # Use model validation for the full hash, never the write's accepted response.
            result = MergeReadiness(
                snapshot=confirmed,
                is_draft=False,
                mergeable="UNKNOWN",
                merge_state_status="UNKNOWN",
                checks=(),
                merge_commit_sha=payload["merge_commit_sha"],
            )
            if result.merge_commit_sha is None:
                raise ValueError("merged PR has no merge commit SHA")
            return result.merge_commit_sha
        except (GitHubFinalizationError, KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError(
                "merge remote outcome is not confirmed; reconcile before retry", status=FinalizationStepStatus.UNKNOWN
            ) from (write_error or error)

    def _relation_nodes(self, target: PullRequestTarget, relation: str) -> list[dict[str, Any]]:
        owner, name = target.repository.value.split("/")
        if relation == "closingIssuesReferences":
            selection = f"closingIssuesReferences(first:100, after:$cursor) {{ nodes {{ {_ISSUE_NODE_FIELDS} }}"
        else:
            selection = (
                "timelineItems(first:100, after:$cursor, itemTypes:[CONNECTED_EVENT,DISCONNECTED_EVENT]) { nodes { "
                f"__typename ... on ConnectedEvent {{ source {{ {_NODE_FIELDS} }} subject {{ {_NODE_FIELDS} }} }} "
                f"... on DisconnectedEvent {{ source {{ {_NODE_FIELDS} }} subject {{ {_NODE_FIELDS} }} }} }}"
            )
        query = (
            "query($owner:String!,$name:String!,$number:Int!,$cursor:String) { repository(owner:$owner,name:$name) { "
            "pullRequest(number:$number) { number url " + selection + " pageInfo { hasNextPage endCursor } } } } }"
        )
        nodes: list[dict[str, Any]] = []
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            args = [
                "-f",
                f"query={query}",
                "-f",
                f"owner={owner}",
                "-f",
                f"name={name}",
                "-F",
                f"number={target.number}",
            ]
            if cursor is not None:
                args.extend(("-f", f"cursor={cursor}"))
            payload = _object(self._api("graphql", *args))
            pr = _object(_object(_object(payload["data"])["repository"])["pullRequest"])
            self._pr_identity(pr, target, url_field="url")
            connection = _object(pr[relation])
            nodes.extend(_object(node) for node in _array(connection["nodes"]))
            info = _object(connection["pageInfo"])
            if not _boolean(info["hasNextPage"]):
                return nodes
            cursor = _string(info["endCursor"])
            if not cursor or cursor in seen:
                raise ValueError("invalid/repeated relation pagination cursor")
            seen.add(cursor)

    @staticmethod
    def _node_issue(node: dict[str, Any]) -> IssueReference:
        if node["__typename"] != "Issue":
            raise ValueError("explicit Issue relation resolved to a non-Issue")
        return IssueReference(
            repository=_object(node["repository"])["nameWithOwner"], number=node["number"], url=node["url"]
        )

    def linked_issues(self, target: PullRequestTarget) -> tuple[IssueReference, ...]:
        """Closing relations plus still-connected explicit links, never body mentions."""
        try:
            closing = {
                (ref.repository, ref.number): ref
                for ref in (self._node_issue(node) for node in self._relation_nodes(target, "closingIssuesReferences"))
            }
            connected: dict[tuple[str, int], IssueReference] = {}
            own_url = f"https://github.com/{target.repository.value}/pull/{target.number}"
            for event in self._relation_nodes(target, "timelineItems"):
                kind = event["__typename"]
                if kind not in {"ConnectedEvent", "DisconnectedEvent"}:
                    raise ValueError("unexpected explicit link event")
                source, subject = _object(event["source"]), _object(event["subject"])
                if source.get("url") == own_url:
                    own, other = source, subject
                elif subject.get("url") == own_url:
                    own, other = subject, source
                else:
                    raise ValueError("link event does not identify requested PR")
                self._pr_identity(own, target, url_field="url")
                if _object(own["repository"])["nameWithOwner"] != target.repository.value:
                    raise ValueError("link event PR repository does not match requested target")
                if own["__typename"] != "PullRequest":
                    raise ValueError("link event has a non-PR target")
                if other["__typename"] == "PullRequest":
                    # Explicit PR-to-PR connections are not Issue relations.
                    continue
                reference = self._node_issue(other)
                key = (reference.repository, reference.number)
                if kind == "ConnectedEvent":
                    connected[key] = reference
                else:
                    connected.pop(key, None)
            return tuple({**closing, **connected}.values())
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError("missing or malformed explicit Issue links") from error

    @staticmethod
    def _rest_issue(payload: dict[str, Any]) -> tuple[IssueReference, str]:
        if "pull_request" in payload:
            raise ValueError("Issue lookup resolved to a PR")
        url = _string(payload["html_url"])
        match = _ISSUE_URL.fullmatch(url)
        if match is None:
            raise ValueError("invalid Issue URL")
        reference = IssueReference(repository=match.group(1), number=payload["number"], url=url)
        state = _string(payload["state"]).upper()
        if state not in {"OPEN", "CLOSED"}:
            raise ValueError("unknown Issue state")
        return reference, state

    def issue(self, reference: IssueReference) -> IssueSnapshot:
        """Snapshot Issue requirements and all immediate sub-Issue states."""
        prefix = f"repos/{reference.repository}/issues/{reference.number}"
        try:
            payload = _object(self._api(prefix))
            actual, state = self._rest_issue(payload)
            if actual != reference:
                raise ValueError("Issue identity changed")
            body = payload["body"]
            if body is None:
                body = ""
            children: dict[tuple[str, int], str] = {}
            for page in _list_pages(self._api(f"{prefix}/sub_issues?per_page=100", "--paginate", "--slurp")):
                for raw in page:
                    child, child_state = self._rest_issue(_object(raw))
                    key = (child.repository, child.number)
                    if key in children:
                        raise ValueError("duplicate child Issue evidence")
                    children[key] = child_state
            return IssueSnapshot(
                reference=reference,
                state=cast(Any, state),
                body=_string(body),
                open_child_count=sum(value == "OPEN" for value in children.values()),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError("missing or malformed Issue/child evidence") from error

    def update_issue(self, reference: IssueReference, *, body: str, close: bool) -> IssueUpdateReceipt:
        """Author-aware idempotent progress upsert; never reopen or blindly close.

        Body must begin with one stable PR-specific marker. Even when requested,
        closing is refused if the freshly read acceptance evidence is incomplete.
        """
        first_line = body.splitlines()[0] if body else ""
        if not _MARKER.fullmatch(first_line) or len(_MARKER.findall(body)) != 1 or not body[len(first_line) :].strip():
            raise GitHubFinalizationError("Issue progress body requires one first-line PR marker and progress text")
        snapshot = self.issue(reference)
        if close and snapshot.state == "OPEN":
            assessment = assess_issue_completion(snapshot)
            if not assessment.close_eligible:
                raise GitHubFinalizationError(f"Issue closure is unproven: {assessment.reason}")
        prefix = f"repos/{reference.repository}/issues/{reference.number}"
        comment_confirmed = False
        try:
            viewer = _object(self._api("user"))
            viewer_id, viewer_login = _integer(viewer["id"]), _string(viewer["login"])
            if not viewer_id or not viewer_login:
                raise ValueError("authenticated author is missing")
            matches: list[dict[str, Any]] = []
            for page in _list_pages(self._api(f"{prefix}/comments?per_page=100", "--paginate", "--slurp")):
                for raw in page:
                    comment = _object(raw)
                    comment_body = _string(comment["body"])
                    author = _object(comment["user"])
                    comment_id = _integer(comment["id"])
                    author_id = _integer(author["id"])
                    author_login = _string(author["login"])
                    if not comment_id or not author_id:
                        raise ValueError("comment/author identity is missing")
                    if (
                        author_id == viewer_id
                        and author_login == viewer_login
                        and comment_body.splitlines()[:1] == [first_line]
                    ):
                        matches.append(comment)
            if len(matches) > 1:
                raise ValueError("multiple authenticated-author progress comments")
            existing = matches[0] if matches else None
            if existing is None or existing["body"] != body:
                endpoint = (
                    f"{prefix}/comments"
                    if existing is None
                    else f"repos/{reference.repository}/issues/comments/{existing['id']}"
                )
                raw_response = self._api(
                    endpoint, "--method", "POST" if existing is None else "PATCH", "-f", f"body={body}"
                )
                try:
                    response = _object(raw_response)
                    author = _object(response["user"])
                    if (
                        _integer(response["id"]) == 0
                        or response["body"] != body
                        or _integer(author["id"]) != viewer_id
                        or _string(author["login"]) != viewer_login
                        or (existing is not None and response["id"] != existing["id"])
                    ):
                        raise ValueError("comment response does not match the owned progress write")
                except (KeyError, TypeError, ValueError) as error:
                    raise GitHubFinalizationError(
                        "Issue comment write is not confirmed", status=FinalizationStepStatus.UNKNOWN
                    ) from error
            comment_confirmed = True
            # Always observe after the upsert, including non-closing progress updates.
            # An automatic/external closure must not be replaced by an earlier OPEN read.
            try:
                current = self.issue(reference)
            except GitHubFinalizationError as error:
                raise GitHubFinalizationError(
                    "Issue state after progress update is unconfirmed", status=FinalizationStepStatus.UNKNOWN
                ) from error
            if close:
                if current.state == "OPEN":
                    assessment = assess_issue_completion(current)
                    if not assessment.close_eligible:
                        raise GitHubFinalizationError(f"Issue closure is unproven: {assessment.reason}")
                    raw_response = self._api(prefix, "--method", "PATCH", "-f", "state=closed")
                    try:
                        actual, state = self._rest_issue(_object(raw_response))
                        if actual != reference or state != "CLOSED":
                            raise ValueError("Issue closure was not confirmed")
                    except (KeyError, TypeError, ValueError) as error:
                        raise GitHubFinalizationError(
                            "Issue closure is not confirmed", status=FinalizationStepStatus.UNKNOWN
                        ) from error
                    return IssueUpdateReceipt(reference=actual, state=state)
            return IssueUpdateReceipt(reference=current.reference, state=current.state)
        except GitHubFinalizationError as error:
            error.comment_confirmed = comment_confirmed
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise GitHubFinalizationError(
                "missing or malformed Issue progress upsert evidence", comment_confirmed=comment_confirmed
            ) from error
