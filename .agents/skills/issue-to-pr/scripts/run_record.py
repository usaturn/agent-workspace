"""Build, check, and post one ``issue-to-pr`` run record on its Issue (Issue #873).

The controller calls ``inspect`` once at the start of a run. It writes the binding (repository and Issue
number) to a new state file and returns the metadata estimate and the ``size:`` label separately. A broken
metadata block, an old Issue without one, or an unknown size label is reported without making the run fail.

The controller calls ``post`` at one of the run's ends. The measurements and the size classification are not
accepted from the request: the active and waiting minutes come from ``issue_budget.py show``, and the
``actual_size`` comes from the ``size:`` label descriptions in the shared issue-format rules. Before the one
POST, the helper checks the binding, the target Issue, existing trusted run-record comments on every page, and
the rendered comment with Gitleaks. It never retries or edits a comment. A failure is saved in
``result.json`` and returned as a non-zero exit code; the run's own outcome is left unchanged.
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, field_validator

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / ".agents" / "scripts"
ISSUE_FORMAT = SCRIPTS / "issue_format.py"
ISSUE_BUDGET = SCRIPTS / "issue_budget.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.workspace import WorkspaceError, load_registry  # noqa: E402

TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
ISSUE_URL = re.compile(
    r"^https://github\.com/(?P<repository>[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"/issues/(?P<number>[1-9][0-9]*)$"
)
PULL_URL = re.compile(
    r"^https://github\.com/(?P<repository>[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"/pull/(?P<number>[1-9][0-9]*)$"
)
UP_TO = re.compile(r"^能動時間\s*(?P<number>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>分|時間)以内")
OVER = re.compile(r"^能動時間\s*(?P<number>[0-9]+(?:\.[0-9]+)?)\s*(?P<unit>分|時間)を超える")
REMOVED_ENV = ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML")


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # pydantic のモデルが自分のモジュールで型を解決できるように、実行の前に登録する
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fmt = _load_module("issue_format", ISSUE_FORMAT)


class Failure(Exception):
    """A check stopped the helper before it could post. The message never contains response bodies."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _absolute(value: str) -> str:
    if not Path(value).is_absolute():
        raise ValueError("must be an absolute path")
    return value


class PostRequest(_Strict):
    """The controller's request. Measurements and the size classification are not fields here."""

    target: str
    repository: str
    number: int = Field(ge=1)
    ledger: str
    runtime: str
    model: str
    session: str | None
    outcome: Literal["pr_created", "merged", "stopped"]
    tasks: tuple[dict[str, object], ...]
    stops: tuple[dict[str, object], ...]
    resumes: int = Field(ge=0)
    review_cycles: int | None = Field(ge=0)
    pr: str | None

    @field_validator("target", "ledger")
    @classmethod
    def _absolute_path(cls, value: str) -> str:
        return _absolute(value)

    @field_validator("repository")
    @classmethod
    def _repository(cls, value: str) -> str:
        if REPOSITORY.fullmatch(value) is None:
            raise ValueError("must be written as owner/name")
        return value


class Binding(BaseModel):
    """The inspect state. It is written once and only binds the target at the start of the run."""

    model_config = ConfigDict(extra="ignore", strict=True)

    repository: str
    number: int = Field(ge=1)


class BudgetSummary(BaseModel):
    """The part of ``issue_budget.py show`` that the record uses. The ledger is only read."""

    model_config = ConfigDict(extra="ignore", strict=True)

    state: Literal["active", "waiting_user", "ended"]
    started_at: AwareDatetime
    wall_seconds: float = Field(ge=0, allow_inf_nan=False)
    active_seconds: float = Field(ge=0, allow_inf_nan=False)
    user_wait_seconds: float = Field(ge=0, allow_inf_nan=False)


@dataclass(frozen=True)
class SizeTier:
    """One ``size:`` label. A closed tier has an upper bound; the final tier has a lower bound."""

    value: str
    upper: float | None
    lower: float | None


def _print_json(value: object) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _write_new(path: Path, text: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
    except OSError, UnicodeError:
        # Only a file that this call created is removed. A pre-existing state is never touched.
        path.unlink(missing_ok=True)
        raise


def _create_binding(path: Path, binding: Binding) -> None:
    text = json.dumps({"repository": binding.repository, "number": binding.number}, ensure_ascii=False, indent=2)
    _write_new(path, text + "\n")


def _read_binding(path: Path) -> Binding:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        raise Failure("inspect の state を読みませんでした") from None
    try:
        return Binding.model_validate_json(text)
    except ValidationError:
        raise Failure("inspect の state の形式が正しくありません") from None


def _validation_message(error: ValidationError) -> str:
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        place = ".".join(str(item) for item in detail["loc"])
        parts.append(f"{place}: {detail['msg']}" if place else str(detail["msg"]))
    return "; ".join(parts)


def _run_gh(args: Sequence[str], *, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["gh", *args],
            input=input_text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("gh を起動できませんでした") from None
    if result.returncode:
        raise Failure(f"gh の呼び出しに失敗しました（終了コード {result.returncode}）")
    return result.stdout


def _fetch_issue(repository: str, number: int) -> dict[str, object]:
    raw = _run_gh(["api", f"repos/{repository}/issues/{number}"])
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("GitHub の Issue の応答を JSON として読めませんでした") from None
    if not isinstance(value, dict):
        raise Failure("GitHub の Issue の応答がオブジェクトではありません")
    issue = cast(dict[str, object], value)
    html_url = issue.get("html_url")
    response_number = issue.get("number")
    if not isinstance(html_url, str) or type(response_number) is not int:
        raise Failure("GitHub の Issue の応答に html_url か number がありません")
    if issue.get("pull_request") is not None:
        raise Failure("指定した番号は Pull Request です")
    match = ISSUE_URL.fullmatch(html_url)
    if (
        match is None
        or match["repository"].casefold() != repository.casefold()
        or int(match["number"]) != number
        or response_number != number
    ):
        raise Failure("GitHub の応答は指定した Issue ではありません")
    return issue


def _metadata_view(issue: dict[str, object]) -> dict[str, object]:
    body = issue.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        return {
            "status": "broken",
            "version": None,
            "reason": "body is not a string",
            "line": None,
            "estimate": None,
        }
    extracted = fmt.extract_block(body, "metadata")
    estimate: object = None
    if extracted.status == "ok" and extracted.value is not None and extracted.value.estimate is not None:
        estimate = extracted.value.estimate.model_dump(mode="json")
    return {
        "status": extracted.status,
        "version": extracted.version,
        "reason": extracted.reason,
        "line": extracted.line,
        "estimate": estimate,
    }


def _size_labels(repository: str) -> tuple[Any, ...]:
    """Read the ``size:`` labels from the shared issue-format rules, not a copy in this helper."""
    try:
        rules = fmt.load_rules(repository)
    except (ValueError, OSError, UnicodeError) as error:
        raise Failure(f"issue-format の規則を読めませんでした（{type(error).__name__}）") from None
    labels = tuple(label for label in rules.labels if label.family == "size")
    if not labels:
        raise Failure("size ラベルが定義されていません")
    return labels


def _size_view(issue: dict[str, object], repository: str) -> dict[str, object]:
    labels = issue.get("labels")
    if not isinstance(labels, list):
        return {"status": "broken", "label": None, "name": None, "reason": "labels is not an array"}
    names: list[str] = []
    for item in cast(list[object], labels):
        name = cast(dict[str, object], item).get("name") if isinstance(item, dict) else None
        if not isinstance(name, str):
            return {"status": "broken", "label": None, "name": None, "reason": "a label has no string name"}
        names.append(name)
    try:
        definitions = {label.name.casefold(): label for label in _size_labels(repository)}
    except Failure as error:
        return {"status": "broken", "label": None, "name": None, "reason": str(error)}
    candidates = {
        name.casefold(): name for name in names if ":" in name and name.split(":", 1)[0].strip().casefold() == "size"
    }
    if not candidates:
        return {"status": "missing", "label": None, "name": None, "reason": None}
    if len(candidates) > 1:
        return {
            "status": "ambiguous",
            "label": None,
            "name": None,
            "reason": "more than one size label is attached",
        }
    name = next(iter(candidates.values()))
    definition = definitions.get(name.casefold())
    if definition is None:
        return {
            "status": "unknown",
            "label": name.split(":", 1)[1].strip(),
            "name": name,
            "reason": "the size label is not defined in the issue-format rules",
        }
    return {"status": "ok", "label": definition.value, "name": name, "reason": None}


def _show_budget(ledger: Path) -> BudgetSummary:
    try:
        result = subprocess.run(
            [sys.executable, str(ISSUE_BUDGET), "show", "--ledger", str(ledger)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("issue_budget.py show を起動できませんでした") from None
    if result.returncode:
        raise Failure(f"issue_budget.py show に失敗しました（終了コード {result.returncode}）")
    try:
        summary = BudgetSummary.model_validate_json(result.stdout)
    except ValidationError:
        raise Failure("issue_budget.py show の出力を読めませんでした") from None
    if summary.state != "ended":
        raise Failure("ledger が end で閉じていません")
    if summary.active_seconds > summary.wall_seconds:
        raise Failure("ledger の能動時間が壁時計を超えています")
    return summary


def _boundary(match: re.Match[str]) -> float:
    value = float(match["number"])
    return value * 60.0 if match["unit"] == "時間" else value


def _size_tiers(repository: str) -> tuple[SizeTier, ...]:
    tiers: list[SizeTier] = []
    for label in _size_labels(repository):
        description = label.description.strip()
        up_to = UP_TO.match(description)
        over = OVER.match(description)
        if up_to is not None:
            tiers.append(SizeTier(label.value, _boundary(up_to), None))
        elif over is not None:
            tiers.append(SizeTier(label.value, None, _boundary(over)))
        else:
            raise Failure(f"size ラベル {label.name} の説明を能動時間の区分として解釈できません")
    if len({tier.value for tier in tiers}) != len(tiers):
        raise Failure("同じ size の区分が複数定義されています")
    if tiers[-1].upper is not None or tiers[-1].lower is None:
        raise Failure("size の最後の区分が「を超える」になっていません")
    closed = tiers[:-1]
    if not closed or any(tier.upper is None for tier in closed):
        raise Failure("size の区分の並びが「以内」の後に「を超える」になっていません")
    uppers = [cast(float, tier.upper) for tier in closed]
    if any(upper <= 0 for upper in uppers) or any(
        left >= right for left, right in zip(uppers, uppers[1:], strict=False)
    ):
        raise Failure("size の能動時間の上限が昇順になっていないか、重複しています")
    if tiers[-1].lower != uppers[-1]:
        raise Failure("size の最後の「以内」と「を超える」の境界が連続していません")
    if sorted(tiers, key=lambda tier: tier.upper if tier.upper is not None else cast(float, tier.lower)) != tiers:
        raise Failure("size の区分が能動時間の昇順に並んでいません")
    return tuple(tiers)


def _size_for(tiers: Sequence[SizeTier], active_minutes: float) -> str:
    if not math.isfinite(active_minutes) or active_minutes < 0:
        raise Failure("能動時間が 0 以上の有限の数ではありません")
    for tier in tiers:
        if tier.upper is not None and active_minutes <= tier.upper:
            return tier.value
    final = tiers[-1]
    if final.lower is not None and active_minutes > final.lower:
        return final.value
    raise Failure("能動時間に当てはまる size の区分がありません")


def _check_pr(pr: str | None, repository: str) -> str | None:
    if pr is None:
        return None
    match = PULL_URL.fullmatch(pr)
    if match is None:
        raise Failure("pr は Pull Request の URL で指定してください（PR 番号だけでは指定できません）")
    if match["repository"].casefold() != repository.casefold():
        raise Failure("pr が対象のリポジトリの Pull Request ではありません")
    return pr


def _build_record(request: PostRequest, summary: BudgetSummary, actual_size: str) -> Any:
    try:
        tasks = tuple(fmt.TaskTime.model_validate(item) for item in request.tasks)
        stops = tuple(fmt.Stop.model_validate(item) for item in request.stops)
    except ValidationError as error:
        raise Failure(f"tasks か stops が形式に合いません（{_validation_message(error)}）") from None
    payload = {
        "issue": {"repository": request.repository, "number": request.number},
        "skill": "issue-to-pr",
        "session": request.session,
        "runtime": request.runtime,
        "model": request.model,
        "started_at": summary.started_at,
        "ended_at": summary.started_at + timedelta(seconds=summary.wall_seconds),
        "outcome": request.outcome,
        "active_minutes": summary.active_seconds / 60,
        "user_wait_minutes": summary.user_wait_seconds / 60,
        "tasks": tasks,
        "actual_size": actual_size,
        "stops": stops,
        "resumes": request.resumes,
        "review_cycles": request.review_cycles,
        "pr": _check_pr(request.pr, request.repository),
    }
    try:
        return fmt.RunRecord.model_validate(payload)
    except ValidationError as error:
        raise Failure(f"実行記録が形式に合いません（{_validation_message(error)}）") from None


def _number(value: float) -> str:
    return str(int(value)) if value.is_integer() else repr(value)


def _details(prefix: str, text: str) -> list[str]:
    lines = text.splitlines() or [""]
    return [prefix + lines[0], *(f"  {line}" for line in lines[1:])]


def _human_free(text: str) -> str:
    """Escape free text so that it cannot start a fence or an issue-format block in the human body."""
    return html.escape(text, quote=False).replace("`", "&#96;").replace("~", "&#126;")


def _human_text(record: Any) -> str:
    if record.outcome == "pr_created":
        result = f"PR を作成した（{record.pr}）"
    elif record.outcome == "merged":
        result = f"PR をマージした（{record.pr}）"
    else:
        result = "停止した"
    lines = [
        "## issue-to-pr の実行記録",
        "",
        f"- 結果: {result}",
        f"- 能動時間: {_number(record.active_minutes)} 分（区分 {record.actual_size}）",
    ]
    if record.tasks:
        lines.append("- 主要 Task の内訳:")
        for task in record.tasks:
            task_lines = _details("  - ", _human_free(task.name))
            task_lines[0] += f": {_number(task.minutes)} 分"
            lines.extend(task_lines)
    if record.stops:
        lines.append("- 停止:")
        for stop in record.stops:
            kind = "想定" if stop.kind == "expected" else "予期しない"
            lines.extend(_details(f"  - {kind}: ", _human_free(stop.reason)))
    else:
        lines.append("- 停止: なし")
    lines.append(f"- 再開回数: {record.resumes}")
    lines.append(f"- レビュー修正サイクル数: {'なし' if record.review_cycles is None else record.review_cycles}")
    if record.pr is not None:
        lines.append(f"- PR: {record.pr}")
    return "\n".join(lines)


def _comment_pages(raw: str) -> list[list[object]]:
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("Issue のコメントの応答を JSON として読めませんでした") from None
    if not isinstance(value, list):
        raise Failure("Issue のコメントの応答が配列ではありません")
    items = cast(list[object], value)
    if not items:
        return []
    if all(isinstance(item, list) for item in items):
        return [cast(list[object], item) for item in items]
    if all(isinstance(item, dict) for item in items):
        return [items]
    raise Failure("Issue のコメントの応答のページの形が不正です")


def _same_run(candidate: Any, record: Any) -> bool:
    if (
        candidate.issue.repository.casefold() != record.issue.repository.casefold()
        or candidate.issue.number != record.issue.number
        or candidate.session != record.session
    ):
        return False
    if record.session is None and (candidate.runtime != record.runtime or candidate.model != record.model):
        return False
    return candidate.started_at == record.started_at


def _find_existing(record: Any) -> tuple[bool, str | None]:
    endpoint = f"repos/{record.issue.repository}/issues/{record.issue.number}/comments"
    raw = _run_gh(["api", "--paginate", "--slurp", endpoint])
    for page in _comment_pages(raw):
        for item in page:
            if not isinstance(item, dict):
                raise Failure("Issue のコメントの応答にオブジェクトでない要素があります")
            comment = cast(dict[str, object], item)
            if comment.get("author_association") not in TRUSTED_ASSOCIATIONS:
                continue
            body = comment.get("body")
            if not isinstance(body, str):
                continue
            extracted = fmt.extract_block(body, "run-record")
            if extracted.status != "ok" or not isinstance(extracted.value, fmt.RunRecord):
                continue
            if _same_run(extracted.value, record):
                url = comment.get("html_url")
                return True, url if isinstance(url, str) else None
    return False, None


def _scan_comment(comment: str) -> None:
    """Run Gitleaks on an isolated copy of the comment and fail closed on any non-zero result."""
    work: Path | None = None
    try:
        work = Path(tempfile.mkdtemp(prefix="issue-run-record-scan-"))
        target = work / "comment"
        target.mkdir(mode=0o700)
        (target / "comment.md").write_text(comment, encoding="utf-8", newline="\n")
        ignore = work / "gitleaksignore"
        ignore.write_text("", encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if key not in REMOVED_ENV}
        result = subprocess.run(
            [
                "gitleaks",
                "dir",
                str(target),
                "--redact",
                "--no-banner",
                "--ignore-gitleaks-allow",
                "--gitleaks-ignore-path",
                str(ignore),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            timeout=120,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        raise Failure("Gitleaks を起動できませんでした") from None
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    if result.returncode:
        raise Failure("Gitleaks が秘密を検出したか、検査を実行できませんでした")


def _post_comment(record: Any, comment: str) -> str:
    payload = json.dumps({"body": comment}, ensure_ascii=False)
    raw = _run_gh(
        [
            "api",
            "--method",
            "POST",
            f"repos/{record.issue.repository}/issues/{record.issue.number}/comments",
            "--input",
            "-",
        ],
        input_text=payload,
    )
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        raise Failure("投稿の応答を JSON として読めませんでした") from None
    if not isinstance(value, dict):
        raise Failure("投稿の応答がオブジェクトではありません")
    url = cast(dict[str, object], value).get("html_url")
    if not isinstance(url, str):
        raise Failure("投稿の応答に html_url がありません")
    return url


def _load_request(path: Path) -> PostRequest:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeError:
        raise _RequestFailure(None, "request を読みませんでした") from None
    try:
        value: object = json.loads(text)
    except json.JSONDecodeError:
        raise _RequestFailure(None, "request を JSON として読めませんでした") from None
    outcome: str | None = None
    if isinstance(value, dict):
        raw_outcome = cast(dict[str, object], value).get("outcome")
        if isinstance(raw_outcome, str) and raw_outcome in ("pr_created", "merged", "stopped"):
            outcome = raw_outcome
    try:
        return PostRequest.model_validate_json(text)
    except ValidationError as error:
        raise _RequestFailure(outcome, f"request が形式に合いません（{_validation_message(error)}）") from None


class _RequestFailure(Failure):
    def __init__(self, outcome: str | None, message: str) -> None:
        self.outcome = outcome
        super().__init__(message)


def _result_payload(
    status: str,
    outcome: str | None,
    url: str | None,
    error: str | None,
    output_dir: Path,
    *,
    record_saved: bool,
    comment_saved: bool,
) -> dict[str, object]:
    return {
        "status": status,
        "outcome": outcome,
        "url": url,
        "error": error,
        "paths": {
            "record": str(output_dir / "record.json") if record_saved else None,
            "comment": str(output_dir / "comment.md") if comment_saved else None,
            "result": str(output_dir / "result.json"),
        },
    }


def _finish(
    output_dir: Path,
    status: str,
    outcome: str | None,
    url: str | None,
    error: str | None,
    *,
    record_saved: bool,
    comment_saved: bool,
) -> int:
    payload = _result_payload(
        status,
        outcome,
        url,
        error,
        output_dir,
        record_saved=record_saved,
        comment_saved=comment_saved,
    )
    try:
        _write_new(output_dir / "result.json", json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    except (OSError, UnicodeError) as exc:
        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else type(exc).__name__
        sys.stderr.write(f"run_record: 結果を保存できませんでした（{detail}）\n")
        return 2
    _print_json(payload)
    return 0 if status in ("posted", "already_posted") else 1


def _run_inspect(args: argparse.Namespace) -> int:
    try:
        registry = load_registry()
    except WorkspaceError as error:
        sys.stderr.write(f"run_record: projects.toml を読めませんでした（{error}）\n")
        return 2
    entry = registry.find_repo(args.repo)
    if entry is None:
        sys.stderr.write(f"run_record: {args.repo} は projects.toml に登録されていません\n")
        return 2
    binding = Binding(repository=entry.repo, number=args.issue)
    state = Path(args.state)
    try:
        _create_binding(state, binding)
    except FileExistsError:
        sys.stderr.write(f"run_record: {state} は既に使われています\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"run_record: state を作成できませんでした（{error.strerror or type(error).__name__}）\n")
        return 2
    try:
        issue = _fetch_issue(entry.repo, args.issue)
    except Failure as error:
        _print_json(
            {
                "ok": False,
                "repository": entry.repo,
                "number": args.issue,
                "warning": str(error),
            }
        )
        return 0
    _print_json(
        {
            "ok": True,
            "repository": entry.repo,
            "number": args.issue,
            "url": issue["html_url"],
            "metadata": _metadata_view(issue),
            "size": _size_view(issue, entry.repo),
        }
    )
    return 0


def _run_post(args: argparse.Namespace) -> int:
    try:
        output_dir = Path(args.output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        sys.stderr.write(f"run_record: {args.output_dir} は既に存在します\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"run_record: 出力先を作成できませんでした（{error.strerror or type(error).__name__}）\n")
        return 2
    outcome: str | None = None
    record_saved = False
    comment_saved = False
    try:
        request = _load_request(Path(args.request))
        outcome = request.outcome
        binding = _read_binding(Path(request.target))
        if binding.repository.casefold() != request.repository.casefold() or binding.number != request.number:
            raise Failure("inspect の state と request のリポジトリか Issue 番号が一致しません")
        summary = _show_budget(Path(request.ledger))
        tiers = _size_tiers(request.repository)
        actual_size = _size_for(tiers, summary.active_seconds / 60)
        record = _build_record(request, summary, actual_size)
        try:
            comment = fmt.compose_comment(_human_text(record), record)
        except (ValueError, UnicodeError) as error:
            raise Failure(f"コメントを組み立てられませんでした（{error}）") from None
        _write_new(output_dir / "record.json", record.model_dump_json(indent=2) + "\n")
        record_saved = True
        _write_new(output_dir / "comment.md", comment)
        comment_saved = True
        _fetch_issue(request.repository, request.number)
        existing, existing_url = _find_existing(record)
        if existing:
            return _finish(
                output_dir,
                "already_posted",
                outcome,
                existing_url,
                None,
                record_saved=record_saved,
                comment_saved=comment_saved,
            )
        _scan_comment(comment)
        url = _post_comment(record, comment)
        return _finish(
            output_dir,
            "posted",
            outcome,
            url,
            None,
            record_saved=record_saved,
            comment_saved=comment_saved,
        )
    except _RequestFailure as error:
        return _finish(
            output_dir,
            "failed",
            error.outcome if outcome is None else outcome,
            None,
            str(error),
            record_saved=record_saved,
            comment_saved=comment_saved,
        )
    except Failure as error:
        return _finish(
            output_dir,
            "failed",
            outcome,
            None,
            str(error),
            record_saved=record_saved,
            comment_saved=comment_saved,
        )
    except OSError as error:
        return _finish(
            output_dir,
            "failed",
            outcome,
            None,
            f"ファイルを読み書きできませんでした（{error.strerror or type(error).__name__}）",
            record_saved=record_saved,
            comment_saved=comment_saved,
        )
    except Exception as error:  # noqa: BLE001 - the result file must record an unexpected stop without a traceback
        return _finish(
            output_dir,
            "failed",
            outcome,
            None,
            f"実行記録を作れませんでした（{type(error).__name__}）",
            record_saved=record_saved,
            comment_saved=comment_saved,
        )


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a positive integer") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_record.py", description="issue-to-pr の実行記録を検査し、対象の Issue に 1 回だけ投稿する。"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="対象を state に固定し、見積もりと size ラベルを返す")
    inspect.add_argument("--repo", required=True, metavar="OWNER/NAME", help="projects.toml に登録したリポジトリ")
    inspect.add_argument("--issue", required=True, type=_positive_int, metavar="N")
    inspect.add_argument("--state", required=True, type=Path, metavar="PATH", help="新しく作る state のパス")
    post = commands.add_parser("post", help="ledger と規則から記録を組み立て、検査して投稿する")
    post.add_argument("--request", required=True, type=Path, metavar="PATH")
    post.add_argument("--output-dir", required=True, type=Path, metavar="PATH", help="新しく作る出力先")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "inspect":
        return _run_inspect(args)
    return _run_post(args)


if __name__ == "__main__":
    raise SystemExit(main())
