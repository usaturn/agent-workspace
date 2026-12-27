#!/usr/bin/env python3
"""pr-review の成果を受け入れる前の共有照合。agy・Muse は model/session の必須照合を行う。

通常 inspect（loop の verify_reviewer）と外部 self-review（run_roles.py の caller 返却前）の両方が使う。
比較する runtime は caller の runner 設定と実際の agent_id から決める。payload の runtime は検査方式の
選択に使わない。他 runtime の既存の受け入れは変えない。
失敗は理由付きの ValueError。保存済みの Markdown・findings は書き換えない。
成功した実 attempt の照合（validate_result）に加えて、同じ実行で失敗した agy・Muse 試行が残した未照合の成果を
検出する検査（failed_identity_artifacts）も両方が使う。fallback の成功で先行 attempt の成果を見落とさないため。
"""

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Literal, cast

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.agent_runner.models import Attempt, Config, Request, Result, Runtime  # noqa: E402

BINDING_KEYS = ("run_id", "request_id", "agent_id", "role")
_HISTORY_ROW = re.compile(r"^\|[^|\n]*\|\s*`?(?P<head>[0-9a-f]+)`?\s*\|\s*(?:Initial|Update)\s*\|\s*$", re.MULTILINE)


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


findings = _load("review_identity_findings", ROOT / ".agents/scripts/review_findings.py")
record = _load("review_identity_run_record", Path(__file__).with_name("review_run_record.py"))
source_identity = _load("review_identity_source_identity", ROOT / ".agents/scripts/review_source_identity.py")
requires_runner_identity = source_identity.requires_runner_identity
review_run = _load("review_identity_review_run", Path(__file__).with_name("review_run.py"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _history_matches_head(markdown: str, head: str) -> bool:
    rows = _HISTORY_ROW.findall(markdown)
    history_head = rows[-1] if rows else None
    return history_head is not None and len(history_head) >= 12 and head.startswith(history_head)


def _artifact(review_dir: Path, value: object) -> Path | None:
    """レビューディレクトリの中の通常のファイル（symlink でない絶対パス）だけを受け付ける。"""
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    try:
        if not path.is_absolute() or path.is_symlink():
            return None
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(review_dir.resolve()) or not resolved.is_file():
            return None
    except OSError, ValueError, RuntimeError:
        return None
    return path


def _observed_identity(runtime: Runtime, request_path: Path, request: Request) -> tuple[str, str]:
    """停止後に同じ試行の開始情報を読み直す。prepare の観測と同じ関数・同じ配置だけを使う。

    呼び出し cwd の一致は prepare 時の検査なので、ここでは request と attempt の worktree の一致を見る
    （observe_attempt_identity の work_dir 引数には request の work_dir を渡す）。
    """
    try:
        observed = review_run.observe_attempt_identity(runtime, request_path, work_dir=request.work_dir)
    except OSError as error:
        raise ValueError(f"{runtime} attempt observation is unreadable: {error}") from error
    model, session_id = observed.model, observed.session_id
    # 再利用の runner_success_identity と同じ強さの根拠を求める。unknown は必須識別値として受理しない
    if (
        not model
        or not model.strip()
        or model == "unknown"
        or not session_id
        or not session_id.strip()
        or session_id == "unknown"
    ):
        raise ValueError(f"{runtime} attempt observation has no usable model or session_id (missing or unknown)")
    return model, session_id


def validate_result(
    result: Result,
    *,
    runtime: Runtime,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
    review_dir: Path,
) -> None:
    """成功した実 attempt の観測と payload・保存成果の帰属を照合する。

    fallback 後は最後の（成功した）attempt と actual_agent の設定 runtime を使う。欠落・unknown・
    読み取れない根拠・別 attempt・不一致は ValueError で返す。0 findings や応答 success で代用しない。
    """
    if not requires_runner_identity(runtime):
        return
    attempt = result.attempts[-1] if result.attempts else None
    if (
        attempt is None
        or result.state != "success"
        or attempt.state != "success"
        or attempt.exit_code != 0
        or not all(item.stop_confirmed for item in result.attempts)
    ):
        raise ValueError("runner did not confirm a stopped successful attempt")
    payload = attempt.payload
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise ValueError("pr-review payload is not a success object")
    if attempt.request_path is None:
        raise ValueError("the successful attempt has no request.json")
    try:
        request = Request.model_validate_json(attempt.request_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"the successful attempt's request.json is unreadable: {error}") from error
    # 読み込んだ Request が外側の Result / Attempt の識別情報と一致すること（別実行の attempt 一式の取り違えを防ぐ）
    if request.request_id != result.request_id or request.role != result.role:
        raise ValueError("the attempt request does not belong to this result")
    if attempt.agent_id != result.actual_agent:
        raise ValueError("the successful attempt's agent_id does not match the actual agent")
    for key in BINDING_KEYS:
        if payload.get(key) != getattr(request, key):
            raise ValueError(f"payload {key} does not match the attempt request")
    if payload.get("agent_id") != result.actual_agent or request.agent_id != result.actual_agent:
        raise ValueError("payload/request agent_id does not match the actual agent")
    # request がこの attempt の worktree を指すこと（別 attempt の request の取り込みを防ぐ）
    attempt_dir = attempt.request_path.parent
    worktree = attempt_dir / "worktree"
    try:
        if worktree.is_symlink() or request.work_dir.resolve(strict=True) != worktree.resolve(strict=True):
            raise ValueError("request work_dir is not this attempt's worktree")
    except OSError as error:
        raise ValueError(f"attempt worktree is unreadable: {error}") from error
    if attempt.work_dir is not None and attempt.work_dir.resolve() != worktree.resolve():
        raise ValueError("attempt work_dir is not this attempt's worktree")
    if payload.get("repository") != repository or payload.get("pr_number") != pr_number:
        raise ValueError("payload points at a different repository or PR")
    if payload.get("pr_head") != pr_head or payload.get("reviewed_head") != reviewed_head:
        raise ValueError("payload pr_head/reviewed_head does not match the reviewed target")
    review = _artifact(review_dir, payload.get("review_file"))
    candidates = _artifact(review_dir, payload.get("findings_file"))
    if review is None or candidates is None:
        raise ValueError("artifacts are not regular files inside the review directory")
    if (
        review.resolve().parent != review_dir.resolve()
        or candidates.resolve().parent != (review_dir / "findings").resolve()
        or candidates.name != f"{review.stem}-{reviewed_head[:12]}.json"
    ):
        raise ValueError("artifact placement or naming does not match the pr-review save rules")
    try:
        document = cast(dict[str, Any], findings.validate_document(json.loads(candidates.read_text(encoding="utf-8"))))
        markdown = review.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ValueError(f"saved artifacts are unreadable: {error}") from error
    if document["kind"] != "candidates" or document["reviewed_head"] != reviewed_head:
        raise ValueError("candidates point at a different reviewed head")
    if document["pr"] != {"repository": repository, "number": pr_number}:
        raise ValueError("candidates point at a different repository or PR")
    if not _history_matches_head(markdown, reviewed_head):
        raise ValueError("review history does not end at the reviewed head")
    findings.check_pair(markdown, document)
    if payload.get("active_findings") != len(cast(list[Any], document["findings"])):
        raise ValueError("payload active_findings does not match the candidates")
    reviewer = payload.get("reviewer")
    if not isinstance(reviewer, dict) or reviewer != document["reviewer"]:
        raise ValueError("payload reviewer does not match the saved candidates reviewer")
    reviewer = cast(dict[str, Any], reviewer)
    if reviewer.get("runtime") != runtime:
        raise ValueError("payload reviewer runtime does not match the actual agent's configured runtime")
    provenance = reviewer.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError("payload reviewer provenance is missing")
    provenance = cast(dict[str, Any], provenance)
    for key in BINDING_KEYS:
        if provenance.get(key) != getattr(request, key):
            raise ValueError(f"reviewer provenance {key} does not match the attempt request")
    model, session_id = _observed_identity(runtime, attempt.request_path, request)
    identity = attempt.identity
    if identity.model != model or identity.session_id != session_id:
        raise ValueError("stopped attempt identity does not match this attempt's startup observation")
    if reviewer.get("model") != model or provenance.get("session_id") != session_id:
        raise ValueError("saved reviewer model/session_id does not match this attempt's startup observation")


def _attempt_binding(attempt: Attempt) -> dict[str, str] | None:
    """停止後の attempt の request.json から binding を読む。読めなければ None（成果の帰属を判定できない）。"""
    if attempt.request_path is None:
        return None
    try:
        request = Request.model_validate_json(attempt.request_path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    return {key: getattr(request, key) for key in BINDING_KEYS}


def _leftover_by_provenance(attempt: Attempt, review_dir: Path) -> list[Path]:
    """payload が無くても、attempt の binding と一致する provenance を持つ保存成果を見つける。

    成果を保存した後に最終 payload を出さず終了した失敗を取りこぼさないため。candidates の provenance は
    helper が同じ attempt の request から書くので、run/request/agent/role の一致でその attempt の成果と分かる。
    読めない・binding が一致しないファイルは対象にしない（別実行・別 attempt の成果を止めない）。
    保存済み成果は変更・削除しない。
    """
    binding = _attempt_binding(attempt)
    if binding is None:
        return []
    folder = review_dir / "findings"
    if not folder.is_dir() or folder.is_symlink():
        return []
    found: list[Path] = []
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.resolve():
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        if not isinstance(document, dict):
            continue
        document = cast(dict[str, Any], document)
        reviewer = document.get("reviewer")
        if not isinstance(reviewer, dict):
            continue
        reviewer = cast(dict[str, Any], reviewer)
        provenance = reviewer.get("provenance")
        if not isinstance(provenance, dict):
            continue
        provenance = cast(dict[str, Any], provenance)
        if any(provenance.get(key) != value for key, value in binding.items()):
            continue
        if path not in found:
            found.append(path)
        review_name = reviewer.get("review_file")
        if isinstance(review_name, str) and review_name:
            review = _artifact(review_dir, str(review_dir / review_name))
            if review is not None and review not in found:
                found.append(review)
    return found


ProblemStage = Literal["payload", "binding", "head", "artifacts"]


@dataclass(frozen=True)
class PayloadProblem:
    stage: ProblemStage
    field: str
    message: str
    pinned: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"stage": self.stage, "field": self.field, "message": self.message, "pinned": self.pinned}


@dataclass(frozen=True)
class SupplementedField:
    field: str
    original_present: bool
    original: Any
    value: Any
    evidence: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "original_present": self.original_present,
            "original": self.original,
            "value": self.value,
            "evidence": list(self.evidence),
        }


@dataclass(frozen=True)
class PayloadSupplement:
    payload: dict[str, Any]
    fields: tuple[SupplementedField, ...]
    review: Path
    candidates: Path
    document: dict[str, Any]
    run_record: Path | None
    run_record_sha256: str | None
    request_sha256: str | None

    def record(self) -> dict[str, Any] | None:
        if not self.fields:
            return None
        result: dict[str, Any] = {
            "fields": [item.as_dict() for item in self.fields],
            "run_record": str(self.run_record),
            "run_record_sha256": self.run_record_sha256,
            "request_sha256": self.request_sha256,
            "review_file": str(self.review),
            "review_sha256": _sha256(self.review),
            "findings_file": str(self.candidates),
            "findings_sha256": _sha256(self.candidates),
            "recheck": "passed",
        }
        if any(item.field == "status" for item in self.fields):
            result["status"] = {
                "value": "success",
                "run_record": str(self.run_record),
                "run_record_sha256": self.run_record_sha256,
            }
        return result


class PayloadRejected(ValueError):
    def __init__(
        self,
        problems: Sequence[PayloadProblem],
        *,
        supplementable: Sequence[SupplementedField] = (),
        preserved: Sequence[Path] = (),
        run_record_artifacts: Sequence[Path] = (),
    ) -> None:
        self.problems = tuple(problems)
        self.supplementable = tuple(supplementable)
        self.preserved = tuple(preserved)
        self.run_record_artifacts = tuple(run_record_artifacts)
        first, *rest = self.problems
        other = f"（ほか {len(rest)} 件）" if rest else ""
        super().__init__(first.message + other)


def supplement_target(result: Result) -> Attempt | None:
    """runner の成功と全試行の停止を確認した。照合に使うのは最後の試行の payload だけ。"""
    attempt = result.attempts[-1] if result.attempts else None
    if (
        attempt is None
        or result.state != "success"
        or attempt.state != "success"
        or attempt.exit_code != 0
        or not all(item.stop_confirmed for item in result.attempts)
        or not isinstance(attempt.payload, dict)
    ):
        return None
    return attempt


def _resolve(value: str | Path | None) -> Path | None:
    if not value:
        return None
    try:
        return Path(value).resolve(strict=True)
    except OSError, ValueError, RuntimeError:
        return None


@dataclass(frozen=True)
class _Target:
    review_dir: Path
    repository: str
    pr_number: int
    pr_head: str
    reviewed_head: str
    actual_agent: str

    def pr(self) -> dict[str, str | int]:
        return {"repository": self.repository, "number": self.pr_number}


_ARTIFACT_FIELDS = ("review_file", "findings_file")


def _payload_paths(directory: Path, payload: Mapping[str, Any]) -> dict[str, Path]:
    return {key: path.resolve() for key in _ARTIFACT_FIELDS if (path := _artifact(directory, payload.get(key)))}


def _output_paths(directory: Path, outputs: Mapping[str, Any]) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for key in _ARTIFACT_FIELDS:
        value = outputs.get(key)
        if not isinstance(value, str):
            continue
        relative = Path(value)
        if value != relative.as_posix() or relative.is_absolute() or ".." in relative.parts:
            continue
        parent = Path("findings") if key == "findings_file" else Path(".")
        if relative.parent != parent or (path := _artifact(directory, str(directory / relative))) is None:
            continue
        if path.resolve().parent == directory / parent:
            paths[key] = path.resolve()
    return paths


@dataclass
class _RunEvidence:
    path: Path | None = None
    sha256: str | None = None
    paths: dict[str, Path] = field(default_factory=dict[str, Path])
    verified_outputs: dict[Path, str] = field(default_factory=dict[Path, str])
    preserved: set[Path] = field(default_factory=set[Path])
    active_findings: int | None = None
    problems: list[PayloadProblem] = field(default_factory=list[PayloadProblem])


def _run_evidence(
    target: _Target, payload: Mapping[str, Any], request: Request | None, request_sha256: str | None
) -> _RunEvidence:
    evidence = _RunEvidence()

    def problem(message: str) -> None:
        evidence.problems.append(PayloadProblem("artifacts", "run_record", message))

    runs = target.review_dir / "runs"
    matched: list[tuple[Path, dict[str, Any], dict[str, Path]]] = []
    if request is not None and runs.is_dir() and not runs.is_symlink():
        for path in sorted(runs.glob("*.json")):
            try:
                document = cast(dict[str, Any], record.read(path))
            except OSError, ValueError, RuntimeError:
                continue
            provenance = document["reviewer"]["provenance"]
            if all(provenance.get(key) == getattr(request, key) for key in BINDING_KEYS):
                outputs = cast(dict[str, Any], document["outputs"] or {})
                paths = _output_paths(target.review_dir, outputs)
                evidence.preserved.update(paths.values())
                matched.append((path, document, paths))
    if len(matched) != 1:
        problem(f"試行の依頼と binding が一致する実行記録が 1 件ではない（{len(matched)} 件）")
        return evidence

    path, document, evidence.paths = matched[0]
    evidence.path = path
    if document["status"] != "success":
        problem("実行記録の status が success ではない")
    if document["pr"] != target.pr():
        problem("実行記録が別のリポジトリまたは PR を指す")
    if document["pr_head"] != target.pr_head or document["reviewed_head"] != target.reviewed_head:
        problem("実行記録が別の HEAD を指す")
    inputs = document["inputs"]
    request_input = inputs.get("request") if inputs is not None else None
    if request_input is None or request_input["sha256"] != request_sha256:
        problem("実行記録の依頼の SHA-256 が試行の request.json と一致しない")
    if "run_record" in payload:
        pointer = payload["run_record"]
        if not isinstance(pointer, str) or _resolve(pointer) != path:
            problem("payload の run_record が照合した実行記録を指していない")
    outputs = cast(dict[str, Any], document["outputs"] or {})
    evidence.active_findings = outputs.get("active_findings")
    for key in _ARTIFACT_FIELDS:
        artifact = evidence.paths.get(key)
        if artifact is None:
            problem(f"実行記録の outputs.{key} が所定の場所にある通常のファイルを指していない")
            continue
        try:
            digest = _sha256(artifact)
            if digest != outputs[key.replace("_file", "_sha256")]:
                problem(f"実行記録の {key} の SHA-256 が保存済みの成果と一致しない")
            else:
                evidence.verified_outputs[artifact] = digest
        except OSError as error:
            problem(f"実行記録が指す {key} を読めない: {error}")
    try:
        evidence.sha256 = _sha256(path)
    except OSError as error:
        problem(f"実行記録を読めない: {error}")
    return evidence


def _matched_records(target: _Target, request: Request) -> list[tuple[Path, dict[str, Any]]]:
    """runs/ の直下の、形式を満たし、試行の依頼と binding の 4 値が一致する実行記録。"""
    runs = target.review_dir / "runs"
    matched: list[tuple[Path, dict[str, Any]]] = []
    if not runs.is_dir() or runs.is_symlink():
        return matched
    for path in sorted(runs.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            document = cast(dict[str, Any], record.read(path))
        except OSError, ValueError, RuntimeError:
            continue
        provenance = document["reviewer"]["provenance"]
        if all(provenance.get(key) == getattr(request, key) for key in BINDING_KEYS):
            matched.append((path.resolve(), document))
    return matched


def _record_mismatches(
    target: _Target,
    document: Mapping[str, Any],
    payload_paths: Mapping[str, Path],
    request_sha256: str | None,
    active: int | None,
    *,
    require_request: bool,
) -> list[str]:
    """1 件の実行記録が、成果のパスとハッシュ・PR・HEAD・依頼・件数で食い違う理由。空なら一致。"""
    reasons: list[str] = []
    outputs = cast(dict[str, Any], document["outputs"] or {})
    recorded = _output_paths(target.review_dir, outputs)
    for key in _ARTIFACT_FIELDS:
        path = recorded.get(key)
        if path is None or payload_paths.get(key) != path:
            reasons.append(f"実行記録の outputs.{key} が受け取る成果を指していない")
            continue
        try:
            if _sha256(path) != outputs.get(key.replace("_file", "_sha256")):
                reasons.append(f"実行記録の {key} の SHA-256 が保存済みの成果と一致しない")
        except OSError as error:
            reasons.append(f"実行記録が指す {key} を読めない: {error}")
    if document["pr"] != target.pr():
        reasons.append("実行記録が別のリポジトリまたは PR を指す")
    if document["pr_head"] != target.pr_head or document["reviewed_head"] != target.reviewed_head:
        reasons.append("実行記録が別の HEAD を指す")
    inputs = document["inputs"]
    request_input = cast(Mapping[str, Any], inputs).get("request") if isinstance(inputs, Mapping) else None
    if request_input is None:
        if require_request:
            reasons.append("実行記録に依頼の SHA-256 が無い")
    elif request_input.get("sha256") != request_sha256:
        reasons.append("実行記録の依頼の SHA-256 が試行の request.json と一致しない")
    if active is not None and outputs.get("active_findings") != active:
        reasons.append("実行記録の active_findings が候補一覧の件数と一致しない")
    return reasons


def _complete_run_check(
    target: _Target,
    payload: Mapping[str, Any],
    request: Request,
    request_sha256: str | None,
    payload_paths: Mapping[str, Path],
    active: int | None,
) -> tuple[list[PayloadProblem], set[Path]]:
    """補う欄の無い完全な応答を、同じ試行の実行記録と照合する（Issue #1352、Spec 3.1）。

    記録が無い・started だけなら問題にしない。success の記録を 1 件に決めて、成果のパス・ハッシュ・
    PR・HEAD・依頼・件数を照合する。旧形式の failed_at: cleanup は通常の受け取りの成功に数えない。
    """
    matched = _matched_records(target, request)
    recorded: set[Path] = set()
    for _path, document in matched:
        recorded.update(_output_paths(target.review_dir, cast(dict[str, Any], document["outputs"] or {})).values())
    if not matched:
        return [], recorded

    def problem(message: str) -> PayloadProblem:
        return PayloadProblem("artifacts", "run_record", message)

    # request.json は同じ内容の再シリアライズ写し（バイト列が違う）のことがある。記録の SHA-256 が
    # 解析済み依頼の正規シリアライズ（runner の model_dump_json）と一致するなら同じ依頼として扱う。
    canonical_sha256 = hashlib.sha256(request.model_dump_json().encode("utf-8")).hexdigest()

    def mismatches(document: Mapping[str, Any]) -> list[str]:
        inputs = document["inputs"]
        request_input = cast(Mapping[str, Any], inputs).get("request") if isinstance(inputs, Mapping) else None
        recorded_sha = (
            cast(Mapping[str, Any], request_input).get("sha256") if isinstance(request_input, Mapping) else None
        )
        expected = canonical_sha256 if recorded_sha == canonical_sha256 else request_sha256
        return _record_mismatches(target, document, payload_paths, expected, active, require_request=False)

    pointer = payload.get("run_record")
    if pointer is not None:
        resolved = _resolve(pointer) if isinstance(pointer, str) else None
        hit = next((document for path, document in matched if path == resolved), None)
        if hit is None:
            return [
                problem("payload の run_record が、試行の依頼と binding が一致する実行記録を指していない")
            ], recorded
        if hit["status"] == "success":
            return [problem(reason) for reason in mismatches(hit)], recorded
    success = [(path, document) for path, document in matched if document["status"] == "success"]
    if not success:
        if any(document["status"] == "failed" for _path, document in matched):
            return [problem("試行の依頼と binding が一致する実行記録が success ではない")], recorded
        return [], recorded
    checked = [(path, mismatches(document)) for path, document in success]
    clean = [path for path, reasons in checked if not reasons]
    if len(clean) == 1:
        return [], recorded
    if len(clean) > 1:
        return [problem(f"受け取る成果と一致する success の実行記録が 1 件に決まらない（{len(clean)} 件）")], recorded
    return [problem(f"{path.name}: {reason}") for path, reasons in checked for reason in reasons], recorded


_SESSION_SUFFIX = re.compile(r"[a-z0-9_]{8}")


def _retained_paths(
    target: _Target,
    record_path: Path,
    document: Mapping[str, Any],
    payload: object,
    *,
    temp_root: Path | None,
    session_dir: Path | None,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """後片付けが残したパスを、payload の retained_paths か、元の起動のセッションの場所で確かめる。

    pr_ref は Git の ref 名でパスではないので、pr_ref だけの申告は残ったパスの証拠にせず、元の起動の
    セッションで確かめる（報告が失われたことを「残ったパスが無い」とみなさない）。
    推測した場所（既定の一時ディレクトリ）の不在は証拠にしない。確かめられなければ (None, 理由)。
    """
    raw = cast(Mapping[str, Any], payload).get("retained_paths") if isinstance(payload, Mapping) else None
    values: dict[str, str] = {}
    if isinstance(raw, Mapping):
        claimed = cast(Mapping[str, Any], raw)
        if any(not isinstance(value, str) for value in claimed.values()):
            return None, "残ったパスを確かめられない（payload の retained_paths に文字列でない値がある）"
        values = {str(key): value for key, value in claimed.items()}
    # pr_ref だけの申告は空の申告と同じく、残ったパスの証拠にしない（Spec 3.3 の 5）。
    if not any(name != "pr_ref" for name in values):
        if session_dir is None and temp_root is None:
            return (
                None,
                "残ったパスを確かめる証拠が無い（pr_ref 以外のパスの申告も、元の起動のセッションの場所も無い）",
            )
        if session_dir is None:
            assert temp_root is not None
            suffix = record_path.stem.rsplit("-", 1)[-1]
            if _SESSION_SUFFIX.fullmatch(suffix) is None:
                return None, "実行記録の名前にセッションの接尾辞が無い"
            session_dir = temp_root / f"pr-review-{document['pr']['number']}-{suffix}"
        try:
            session_dir.lstat()
        except FileNotFoundError:
            return [], None
        except OSError as error:
            return None, f"元の起動のセッションを読めない: {error}"
        state_path = session_dir / "session.json"
        try:
            if any(part.is_symlink() for part in (state_path, *state_path.parents)) or not stat.S_ISREG(
                state_path.lstat().st_mode
            ):
                return None, "元の起動の session.json が通常のファイルではない"
            state = cast(dict[str, Any], json.loads(state_path.read_text(encoding="utf-8")))
            pointer = state["run_context"]["run_record"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            return None, f"元の起動の session.json を読めない: {error}"
        relative = PurePosixPath(pointer) if isinstance(pointer, str) else None
        if (
            relative is None
            or relative.is_absolute()
            or ".." in relative.parts
            or not record_path.as_posix().endswith("/" + relative.as_posix())
        ):
            return None, "元の起動の session.json がこの実行記録を指し返さない"
        values = {"session_dir": str(session_dir)}
        for key in ("worktree", "draft"):
            value = state.get(key)
            if isinstance(value, str):
                values[key] = value
    retained: list[dict[str, Any]] = []
    for name, value in values.items():
        if name == "pr_ref":
            retained.append({"name": name, "path": value, "exists": None})
            continue
        path = Path(value)
        if not path.is_absolute():
            return None, f"残ったパス {name} が絶対パスではない"
        if Path(os.path.realpath(path)).is_relative_to(target.review_dir):
            return None, f"残ったパス {name} がレビューディレクトリの中を指す"
        retained.append({"name": name, "path": value, "exists": os.path.lexists(path)})
    return retained, None


def _legacy_record_problems(
    target: _Target,
    attempt: Attempt,
    record_path: Path,
    document: Mapping[str, Any],
    *,
    temp_root: Path | None,
    session_dir: Path | None,
) -> tuple[list[PayloadProblem], list[dict[str, Any]]]:
    """旧 helper の後片付けだけの失敗として受け付けられない理由（状態・停止・残ったパス）。"""
    problems: list[PayloadProblem] = []

    def problem(message: str) -> None:
        problems.append(PayloadProblem("artifacts", "run_record", message))

    if document["status"] != "failed" or document["failed_at"] != "cleanup" or document["outputs"] is None:
        problem("実行記録が、成果を保存した後の後片付けだけの失敗（status: failed・failed_at: cleanup）ではない")
    if not attempt.stop_confirmed:
        problem("元の試行の停止を確かめられない")
    runner = document.get("runner")
    if isinstance(runner, Mapping) and cast(Mapping[str, Any], runner)["attempt"].get("stop_confirmed") is not True:
        problem("実行記録の runner 欄が試行の停止を確かめていない")
    retained, reason = _retained_paths(
        target, record_path, document, attempt.payload, temp_root=temp_root, session_dir=session_dir
    )
    if reason is not None:
        problem(reason)
    return problems, retained or []


@dataclass(frozen=True)
class LegacySavedReview:
    review: Path
    candidates: Path
    document: dict[str, Any]
    attempt: Attempt
    run_record: Path
    run_record_sha256: str
    request_sha256: str
    retained: tuple[dict[str, Any], ...]

    def record(self) -> dict[str, Any]:
        return {
            "kind": "legacy_cleanup_failure",
            "run_record": str(self.run_record),
            "run_record_sha256": self.run_record_sha256,
            "request_sha256": self.request_sha256,
            "review_file": str(self.review),
            "review_sha256": _sha256(self.review),
            "findings_file": str(self.candidates),
            "findings_sha256": _sha256(self.candidates),
            "retained": [dict(item) for item in self.retained],
            "recheck": "passed",
        }


def match_legacy_saved_review(
    attempt: Attempt,
    *,
    actual_agent: str,
    review_dir: Path,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
    temp_root: Path | None = None,
    session_dir: Path | None = None,
    tool_commit: str | None = None,
) -> LegacySavedReview:
    """旧 helper が成果を保存した後、後片付けだけに失敗した試行の成果を受け付ける（Issue #1352、Spec 3.3）。

    元の試行・停止・保存の完了・残ったパスをすべて確かめたときだけ受け付ける。payload は補わない。
    """
    target = _Target(review_dir.resolve(), repository, pr_number, pr_head, reviewed_head, actual_agent)
    problems: list[PayloadProblem] = []

    def reject(message: str, field_name: str = "run_record", stage: ProblemStage = "artifacts") -> None:
        problems.append(PayloadProblem(stage, field_name, message))

    if attempt.request_path is None:
        raise PayloadRejected([PayloadProblem("binding", "request_id", "試行に request.json が無い")])
    try:
        contents = attempt.request_path.read_bytes()
        request = Request.model_validate_json(contents)
    except (OSError, ValueError) as error:
        raise PayloadRejected(
            [PayloadProblem("binding", "request_id", f"試行の request.json を読めない: {error}")]
        ) from error
    request_sha256 = hashlib.sha256(contents).hexdigest()
    if not attempt.agent_id == request.agent_id == actual_agent:
        reject("試行・依頼・実際の担当の agent_id が一致しない", "agent_id", "binding")
    matched = _matched_records(target, request)
    if len(matched) != 1:
        raise PayloadRejected(
            [
                *problems,
                PayloadProblem(
                    "artifacts",
                    "run_record",
                    f"試行の依頼と binding が一致する実行記録が 1 件ではない（{len(matched)} 件）",
                ),
            ]
        )
    record_path, document = matched[0]
    legacy_problems, retained = _legacy_record_problems(
        target, attempt, record_path, document, temp_root=temp_root, session_dir=session_dir
    )
    problems.extend(legacy_problems)
    paths = _output_paths(target.review_dir, cast(dict[str, Any], document["outputs"] or {}))
    payload = attempt.payload
    if isinstance(payload, Mapping):
        payload = cast(Mapping[str, Any], payload)
        if payload.get("status") == "success":
            reject("payload が success なので、旧形式の回収ではなく通常の受け取りを使う", "status", "payload")
        for key in BINDING_KEYS:
            if payload.get(key) != getattr(request, key):
                reject(f"payload の {key} が試行の依頼と一致しない", key, "binding")
        for key, expected in (
            ("repository", repository),
            ("pr_number", pr_number),
            ("pr_head", pr_head),
            ("reviewed_head", reviewed_head),
        ):
            if payload.get(key) != expected:
                reject(
                    f"payload の {key} が受け取りの対象と一致しない",
                    key,
                    "head" if key.endswith("head") else "binding",
                )
        supplied = _payload_paths(target.review_dir, payload)
        for key in _ARTIFACT_FIELDS:
            if payload.get(key) is not None and supplied.get(key) != paths.get(key):
                reject(f"payload の {key} が実行記録の成果を指していない", key)
    _worktree, checkout_problem, expected_skill = _pinned_checkout(attempt, tool_commit)
    if checkout_problem is not None:
        problems.append(checkout_problem)
    pair, pair_problems = _inspect_pair(target, paths, request, expected_skill)
    problems.extend(pair_problems)
    active = len(cast(list[Any], pair["findings"])) if pair is not None else None
    problems.extend(
        PayloadProblem("artifacts", "run_record", reason)
        for reason in _record_mismatches(target, document, paths, request_sha256, active, require_request=True)
    )
    preserved = sorted(paths.values())
    if problems or pair is None or len(paths) != len(_ARTIFACT_FIELDS):
        if not problems:
            problems.append(PayloadProblem("artifacts", "candidates", "照合できる候補一覧が無い"))
        raise PayloadRejected(problems, preserved=preserved, run_record_artifacts=preserved)
    return LegacySavedReview(
        review=paths["review_file"],
        candidates=paths["findings_file"],
        document=pair,
        attempt=attempt,
        run_record=record_path,
        run_record_sha256=_sha256(record_path),
        request_sha256=request_sha256,
        retained=tuple(retained),
    )


@dataclass(frozen=True)
class ReemittedReport:
    payload: dict[str, Any]
    review: Path
    candidates: Path
    document: dict[str, Any]
    original_attempt: Attempt
    original_run_record: Path
    original_run_record_sha256: str
    original_request: Path
    original_request_sha256: str
    retained: tuple[dict[str, Any], ...]

    def record(self) -> dict[str, Any]:
        identity = self.original_attempt.identity
        return {
            "kind": "reemitted",
            "original_run_record": str(self.original_run_record),
            "original_run_record_sha256": self.original_run_record_sha256,
            "original_request": str(self.original_request),
            "original_request_sha256": self.original_request_sha256,
            "original_attempt": {
                "agent_id": self.original_attempt.agent_id,
                "state": self.original_attempt.state,
                "stop_confirmed": self.original_attempt.stop_confirmed,
                "model": identity.model,
                "session_id": identity.session_id,
            },
            "reemitted_binding": {key: self.payload.get(key) for key in BINDING_KEYS},
            "review_file": str(self.review),
            "review_sha256": _sha256(self.review),
            "findings_file": str(self.candidates),
            "findings_sha256": _sha256(self.candidates),
            "retained": [dict(item) for item in self.retained],
            "recheck": "passed",
        }


def _read_request(path: Path | None) -> tuple[Request | None, str | None, bytes | None]:
    if path is None:
        return None, None, None
    try:
        contents = path.read_bytes()
        return Request.model_validate_json(contents), hashlib.sha256(contents).hexdigest(), contents
    except OSError, ValueError:
        return None, None, None


def match_reemitted_report(
    attempt: Attempt,
    *,
    original_attempt: Attempt,
    original_request_sha256: str,
    original_binding: Mapping[str, str],
    actual_agent: str,
    review_dir: Path,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
    temp_root: Path | None = None,
    session_dir: Path | None = None,
    tool_commit: str | None = None,
) -> ReemittedReport:
    """保存の後に最終応答だけを失った試行の成果を、新しい試行が出し直した報告で受け取る（Spec 3.2）。

    報告は新しい試行のもの、成果と実行記録は元の試行のものとして、それぞれの依頼で照合する。補いはしない。
    """
    target = _Target(review_dir.resolve(), repository, pr_number, pr_head, reviewed_head, actual_agent)
    problems: list[PayloadProblem] = []

    def reject(stage: ProblemStage, field_name: str, message: str) -> None:
        problems.append(PayloadProblem(stage, field_name, message))

    original, original_sha, _ = _read_request(original_attempt.request_path)
    if original is None or original_sha != original_request_sha256:
        reject("binding", "original_request", "元の試行の request.json を読めない、または SHA-256 が一致しない")
    elif any(original_binding.get(key) != getattr(original, key) for key in BINDING_KEYS):
        reject("binding", "original_request", "元の試行の依頼の binding が指定と一致しない")
    if not original_attempt.stop_confirmed:
        reject("artifacts", "original_attempt", "元の試行の停止を確かめられない")
    if (
        attempt.state != "success"
        or attempt.exit_code != 0
        or not attempt.stop_confirmed
        or not isinstance(attempt.payload, dict)
    ):
        reject("payload", "status", "出し直した試行が、停止を確かめた成功の試行ではない")
    reissued, _reissued_sha, _ = _read_request(attempt.request_path)
    if reissued is None:
        reject("binding", "request_id", "出し直した試行の request.json を読めない")
    if problems or original is None or reissued is None or not isinstance(attempt.payload, dict):
        raise PayloadRejected(problems)
    payload = cast(dict[str, Any], attempt.payload)
    if (
        not (original.agent_id == reissued.agent_id == attempt.agent_id == original_attempt.agent_id == actual_agent)
        or original.role != reissued.role
    ):
        reject("binding", "agent_id", "元の試行と出し直した試行の担当または役割が同じではない")
    if (original.run_id, original.request_id) == (reissued.run_id, reissued.request_id):
        reject("binding", "request_id", "出し直しではない（元の試行と同じ依頼）。通常の受け取りを使う")
    for key in BINDING_KEYS:
        if payload.get(key) != getattr(reissued, key):
            reject("binding", key, f"payload の {key} が出し直した試行の依頼と一致しない")
    if payload.get("status") != "success":
        reject("payload", "status", "出し直した報告が success ではない")
    for key, expected in (("repository", repository), ("pr_number", pr_number)):
        if payload.get(key) != expected:
            reject("binding", key, f"payload の {key} が PR と一致しない")
    for key, expected in (("pr_head", pr_head), ("reviewed_head", reviewed_head)):
        if payload.get(key) != expected:
            reject("head", key, f"payload の {key} が期待する HEAD と一致しない")

    matched = _matched_records(target, original)
    retained: list[dict[str, Any]] = []
    record_path: Path | None = None
    paths = _payload_paths(target.review_dir, payload)
    if len(matched) != 1:
        reject(
            "artifacts",
            "run_record",
            f"元の試行の依頼と binding が一致する実行記録が 1 件ではない（{len(matched)} 件）",
        )
        document = None
    else:
        record_path, document = matched[0]
        if document["status"] != "success":
            legacy_problems, retained = _legacy_record_problems(
                target, original_attempt, record_path, document, temp_root=temp_root, session_dir=session_dir
            )
            problems.extend(legacy_problems)
    _worktree, checkout_problem, expected_skill = _pinned_checkout(attempt, tool_commit)
    if checkout_problem is not None:
        problems.append(checkout_problem)
    pair, pair_problems = _inspect_pair(
        replace(target, actual_agent=original.agent_id), paths, original, expected_skill
    )
    problems.extend(pair_problems)
    active = len(cast(list[Any], pair["findings"])) if pair is not None else None
    if active is not None and payload.get("active_findings") != active:
        reject("artifacts", "active_findings", "payload の active_findings が候補一覧の件数と一致しない")
    if document is not None:
        problems.extend(
            PayloadProblem("artifacts", "run_record", reason)
            for reason in _record_mismatches(
                target, document, paths, original_request_sha256, active, require_request=True
            )
        )
    preserved = sorted(paths.values())
    if problems or pair is None or record_path is None or len(paths) != len(_ARTIFACT_FIELDS):
        if not problems:
            problems.append(PayloadProblem("artifacts", "candidates", "照合できる候補一覧が無い"))
        raise PayloadRejected(problems, preserved=preserved, run_record_artifacts=preserved)
    assert original_attempt.request_path is not None
    return ReemittedReport(
        payload=deepcopy(payload),
        review=paths["review_file"],
        candidates=paths["findings_file"],
        document=pair,
        original_attempt=original_attempt,
        original_run_record=record_path,
        original_run_record_sha256=_sha256(record_path),
        original_request=original_attempt.request_path,
        original_request_sha256=original_request_sha256,
        retained=tuple(retained),
    )


def attempt_run_evidence(
    request_path: Path,
    *,
    request_sha256: str,
    binding: Mapping[str, str],
    review_dir: Path,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
) -> dict[Path, str]:
    """payload の指すパスを使わず、元の試行の実行記録で照合した成果の対と SHA-256 を返す。"""
    try:
        contents = request_path.read_bytes()
        if hashlib.sha256(contents).hexdigest() != request_sha256:
            return {}
        request = Request.model_validate_json(contents)
        if any(binding.get(key) != getattr(request, key) for key in BINDING_KEYS):
            return {}
        target = _Target(review_dir.resolve(), repository, pr_number, pr_head, reviewed_head, request.agent_id)
        evidence = _run_evidence(target, {}, request, request_sha256)
    except OSError, ValueError, RuntimeError:
        return {}
    return evidence.verified_outputs if not evidence.problems else {}


def _tool_blob_sha256(worktree: Path, commit: str, path: str) -> str | None:
    relative = PurePosixPath(path)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "cat-file", "blob", f"{commit}:{relative}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None


def _short_commit_matches(value: str, worktree: Path | None, commit: str) -> bool:
    if (
        worktree is None
        or not 7 <= len(value) < len(commit)
        or re.fullmatch(r"[0-9a-fA-F]+", value) is None
        or not commit.startswith(value.lower())
    ):
        return False
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "--verify", "--quiet", f"{value}^{{commit}}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0 and not result.stderr and result.stdout.strip() == commit.encode()


@dataclass
class _PayloadCheck:
    payload: Mapping[str, Any]
    # 補いが未確定なら、写し違いも問題として同じ順で返す。
    checks: list[tuple[PayloadProblem, SupplementedField | None]] = field(
        default_factory=list[tuple[PayloadProblem, SupplementedField | None]]
    )

    def problem(self, problem: PayloadProblem) -> None:
        self.checks.append((problem, None))

    def propose(self, problem: PayloadProblem, value: Any, *evidence: str) -> None:
        key = problem.field
        change = SupplementedField(
            key, key in self.payload, deepcopy(self.payload.get(key)), value, ("run_record", *evidence)
        )
        self.checks.append((problem, change))

    def compare(self, stage: ProblemStage, key: str, value: str | int, message: str, *evidence: str) -> None:
        original = self.payload.get(key)
        if type(original) is not type(value) or original != value:
            self.propose(PayloadProblem(stage, key, message), value, *evidence)

    def review_tools(self, commit: str, worktree: Path | None, work_dir: Path | None) -> None:
        raw = self.payload.get("review_tools")
        tools = cast(dict[str, Any], raw) if isinstance(raw, dict) else {}
        reported_commit = tools.get("commit")
        reported_path = tools.get("worktree")
        conflicting = False
        if (
            isinstance(reported_commit, str)
            and reported_commit != commit
            and not _short_commit_matches(reported_commit, worktree, commit)
        ):
            self.problem(
                PayloadProblem(
                    "artifacts", "review_tools.commit", "結果の review_tools.commit が固定した版と違う", True
                )
            )
            conflicting = True
        resolved = _resolve(reported_path) if isinstance(reported_path, str) else None
        if isinstance(reported_path, str) and reported_path:
            if resolved is None or (worktree is not None and resolved != worktree):
                self.problem(
                    PayloadProblem(
                        "artifacts",
                        "review_tools.worktree",
                        "結果の review_tools.worktree が試行の作業場所を指していない",
                        True,
                    )
                )
                conflicting = True
        if conflicting or work_dir is None:
            return
        # 同じ作業場所に解決する表記は写し違いではなく、commit だけ補う場合も表記を残す。
        path_matches = worktree is not None and resolved == worktree
        if reported_commit == commit and path_matches:
            return
        self.propose(
            PayloadProblem(
                "artifacts", "review_tools", "結果の review_tools が固定した版と試行の作業場所に一致しない", True
            ),
            {**tools, "commit": commit, "worktree": reported_path if path_matches else str(work_dir)},
            "run.tool_commit",
            "attempt.work_dir",
            "candidates.skill",
        )


def _pinned_checkout(
    attempt: Attempt, tool_commit: str | None
) -> tuple[Path | None, PayloadProblem | None, dict[str, str | None] | None]:
    """固定した版の run で、試行の作業場所の版と、期待する主スキルのパス・SHA-256 を求める。"""
    if tool_commit is None:
        return None, None, None
    worktree = _resolve(attempt.work_dir)
    if worktree is None:
        return None, PayloadProblem("artifacts", "attempt.work_dir", "試行の work_dir を解決できない", True), None
    checkout_problem = None
    try:
        review_run.verify_review_tools(worktree, tool_commit)
    except (OSError, ValueError, RuntimeError) as error:
        checkout_problem = PayloadProblem(
            "artifacts", "attempt.work_dir", f"固定したレビュー用 checkout の版を照合できない: {error}", True
        )
    skill_path = cast(str, review_run.SKILL_PATH)
    expected_skill = {"path": skill_path, "sha256": _tool_blob_sha256(worktree, tool_commit, skill_path)}
    return worktree, checkout_problem, expected_skill


def _inspect_pair(
    target: _Target,
    paths: Mapping[str, Path],
    request: Request | None,
    expected_skill: Mapping[str, str | None] | None,
) -> tuple[dict[str, Any] | None, list[PayloadProblem]]:
    problems: list[PayloadProblem] = []
    review, candidates = (paths.get(key) for key in _ARTIFACT_FIELDS)
    if review is not None and review.parent != target.review_dir:
        problems.append(
            PayloadProblem("artifacts", "review_file", "レビューファイルがレビューディレクトリの直下にない")
        )
    if candidates is not None and (
        candidates.parent != target.review_dir / "findings"
        or (review is not None and candidates.name != f"{review.stem}-{target.reviewed_head[:12]}.json")
    ):
        problems.append(
            PayloadProblem("artifacts", "findings_file", "候補一覧の置き場所または名前が保存の規則と合わない")
        )

    markdown = None
    if review is not None:
        try:
            markdown = review.read_text(encoding="utf-8")
        except (OSError, ValueError) as error:
            problems.append(PayloadProblem("artifacts", "review.history", f"レビューファイルを読めない: {error}"))
        else:
            if not _history_matches_head(markdown, target.reviewed_head):
                problems.append(
                    PayloadProblem(
                        "artifacts", "review.history", "レビューファイルの最後の Review history の HEAD が期待値と違う"
                    )
                )
    if candidates is None:
        return None, problems
    try:
        document = cast(dict[str, Any], findings.validate_document(json.loads(candidates.read_text(encoding="utf-8"))))
    except (OSError, ValueError) as error:
        problems.append(PayloadProblem("artifacts", "candidates", f"候補一覧を検査できない: {error}"))
        return None, problems
    if document["kind"] != "candidates":
        problems.append(PayloadProblem("artifacts", "candidates", "指定された成果は候補一覧ではない"))
        return None, problems
    if document["reviewed_head"] != target.reviewed_head or document["pr"] != target.pr():
        problems.append(PayloadProblem("artifacts", "candidates", "候補一覧が別の PR または HEAD を指す"))
    if markdown is not None:
        try:
            findings.check_pair(markdown, document)
        except ValueError as error:
            problems.append(PayloadProblem("artifacts", "pair", f"レビューファイルと候補一覧が一致しない: {error}"))

    reviewer = document["reviewer"]
    if review is not None and reviewer.get("review_file") != review.name:
        problems.append(
            PayloadProblem(
                "binding",
                "candidates.reviewer.review_file",
                "候補一覧の reviewer.review_file が本文のファイル名と一致しない",
            )
        )
    provenance = reviewer.get("provenance")
    if not isinstance(provenance, dict):
        problems.append(
            PayloadProblem("binding", "candidates.reviewer.provenance", "候補一覧の reviewer.provenance が無い")
        )
    if expected_skill is not None:
        if expected_skill["sha256"] is None or document.get("skill") != expected_skill:
            problems.append(
                PayloadProblem(
                    "artifacts", "candidates.skill", "候補一覧の主スキルのパスまたは SHA-256 が固定した版と違う", True
                )
            )
        if isinstance(provenance, dict) and expected_skill["sha256"] is not None:
            skills = cast(dict[str, Any], provenance).get("skills")
            if not isinstance(skills, list) or expected_skill not in skills:
                problems.append(
                    PayloadProblem(
                        "artifacts",
                        "candidates.provenance.skills",
                        "候補一覧の provenance.skills が固定した版の主スキルを含まない",
                        True,
                    )
                )
    if isinstance(provenance, dict):
        provenance = cast(dict[str, Any], provenance)
        for key in BINDING_KEYS:
            if request is not None and provenance.get(key) != getattr(request, key):
                problems.append(
                    PayloadProblem(
                        "binding",
                        "candidates.reviewer.provenance",
                        f"候補一覧の reviewer.provenance.{key} が依頼と一致しない",
                    )
                )
        if provenance.get("agent_id") != target.actual_agent:
            problems.append(
                PayloadProblem(
                    "binding",
                    "candidates.reviewer.provenance",
                    "候補一覧の reviewer.provenance.agent_id が実際の担当と一致しない",
                )
            )
    return document, problems


def supplement_payload(
    attempt: Attempt,
    *,
    actual_agent: str,
    review_dir: Path,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
    tool_commit: str | None = None,
) -> PayloadSupplement:
    """成功・停止確認済みの試行を照合し、独立した根拠がそろった欄だけ写しを補う。"""
    payload = cast(dict[str, Any], attempt.payload)
    target = _Target(review_dir.resolve(), repository, pr_number, pr_head, reviewed_head, actual_agent)
    request, request_sha256 = None, None
    if attempt.request_path is not None:
        try:
            contents = attempt.request_path.read_bytes()
            request = Request.model_validate_json(contents)
            request_sha256 = hashlib.sha256(contents).hexdigest()
        except OSError, ValueError:
            pass  # 後続の比較で binding の問題にする

    worktree, checkout_problem, expected_skill = _pinned_checkout(attempt, tool_commit)

    def compare(values: Mapping[str, Any], paths: Mapping[str, Path], active: int | None) -> _PayloadCheck:
        check = _PayloadCheck(values)
        if "status" not in values and values.get("cleanup") == "success" and values.get("reason") is None:
            check.propose(PayloadProblem("payload", "status", "payload に status が無い"), "success")
        elif values.get("status") != "success":
            check.problem(
                PayloadProblem(
                    "payload",
                    "status",
                    f"pr-review の結果が success ではない（{values.get('status')}: {values.get('reason')}、"
                    f"cleanup: {values.get('cleanup')}）",
                )
            )
        if request is None:
            check.problem(PayloadProblem("binding", "request_id", "試行の request.json を読めない"))
            if values.get("agent_id") != actual_agent:
                check.problem(PayloadProblem("binding", "agent_id", "payload の agent_id が実際の担当と一致しない"))
        else:
            if request.agent_id != actual_agent:
                check.problem(PayloadProblem("binding", "agent_id", "試行の依頼の agent_id が実際の担当と一致しない"))
            for key in BINDING_KEYS:
                check.compare(
                    "binding", key, getattr(request, key), f"payload の {key} が試行の依頼と一致しない", "request.json"
                )
        for key, expected in (("repository", repository), ("pr_number", pr_number)):
            check.compare("binding", key, expected, f"payload の {key} が PR と一致しない", "candidates.pr")
        for key, expected in (("pr_head", pr_head), ("reviewed_head", reviewed_head)):
            check.compare(
                "head",
                key,
                expected,
                f"payload の {key} が期待する HEAD と一致しない",
                "candidates.reviewed_head",
                "review.history",
            )
        if tool_commit is not None:
            check.review_tools(tool_commit, worktree, attempt.work_dir)
        if checkout_problem is not None:
            check.problem(checkout_problem)
        supplied_paths = _payload_paths(target.review_dir, values)
        for key in _ARTIFACT_FIELDS:
            expected_path = paths.get(key)
            problem = PayloadProblem("artifacts", key, f"payload の {key} が照合した成果を指していない")
            if expected_path is None:
                check.problem(problem)
            elif supplied_paths.get(key) != expected_path:
                check.propose(problem, str(expected_path))
        if active is not None:
            check.compare(
                "artifacts",
                "active_findings",
                active,
                "payload の active_findings が候補一覧の件数と一致しない",
                "candidates.findings",
            )
        return check

    supplied_paths = _payload_paths(target.review_dir, payload)
    paths = supplied_paths
    document, artifact_problems = _inspect_pair(target, paths, request, expected_skill)
    active = len(cast(list[Any], document["findings"])) if document is not None else None
    checked = compare(payload, paths, active)
    evidence = None
    # パスが正しい形式でも、内容が別の成果なら、実行記録が指す対で写し違いかを判定する。
    if len(paths) != len(_ARTIFACT_FIELDS) or artifact_problems or any(change for _, change in checked.checks):
        evidence = _run_evidence(target, payload, request, request_sha256)
        # 根拠が揃わなければ、実行記録のパスを採用せず、payload が指す成果の問題を残す。
        if not evidence.problems:
            paths = evidence.paths
        if paths != supplied_paths:
            document, artifact_problems = _inspect_pair(target, paths, request, expected_skill)
            active = len(cast(list[Any], document["findings"])) if document is not None else None
            checked = compare(payload, paths, active)

    needs_evidence = (
        any(change for _, change in checked.checks)
        or any(problem.field in _ARTIFACT_FIELDS for problem, _ in checked.checks)
        or any(problem.field in _ARTIFACT_FIELDS for problem in artifact_problems)
    )
    problems: list[PayloadProblem] = []
    changes: list[SupplementedField] = []
    evidence_blockers = [item.message for item in evidence.problems] if evidence is not None else []
    tool_blockers = [item.message for item in artifact_problems if item.pinned]
    if checkout_problem is not None:
        tool_blockers.insert(0, checkout_problem.message)
    if document is None:
        tool_blockers.extend(
            [item.message for item in artifact_problems if item.field == "candidates"] or ["照合できる候補一覧が無い"]
        )
    for problem, change in checked.checks:
        # 最初の問題だけを読む場合にも、写し違いを補えなかった理由が伝わるようにする。
        blockers = evidence_blockers if change is not None or problem.field in _ARTIFACT_FIELDS else []
        if change is not None and change.field == "review_tools":
            blockers = blockers + tool_blockers
        if blockers:
            problems.append(replace(problem, message=f"{problem.message}（補えない理由: {'、'.join(blockers)}）"))
        elif change is None or evidence is None:
            problems.append(problem)
        elif change.field == "active_findings" and evidence.active_findings != active:
            problems.append(
                PayloadProblem(
                    "artifacts", "active_findings", "実行記録の active_findings が候補一覧の件数と一致しない"
                )
            )
        else:
            changes.append(change)
    problems.extend(artifact_problems)
    evidence_reported = evidence is not None and (
        needs_evidence or any(supplied_paths.get(key) != path for key, path in evidence.paths.items())
    )
    if evidence is not None and evidence_reported:
        problems.extend(evidence.problems)
    # 補う経路で実行記録を照合していなければ、完全な応答でも同じ試行の記録と照合する（Spec 3.1）。
    record_paths: set[Path] = set()
    if request is not None and (evidence is None or (evidence.problems and not evidence_reported)):
        complete_problems, record_paths = _complete_run_check(target, payload, request, request_sha256, paths, active)
        problems.extend(complete_problems)
    preserved = sorted(
        set(supplied_paths.values()) | (evidence.preserved if evidence is not None else set[Path]()) | record_paths
    )
    # 保全分とは分けて、試行の binding と一意に一致した実行記録の対だけを渡す。記録の照合の問題
    # （SHA-256 の食い違いなど）があっても同じ試行の成果なので、置き換えの検査から外さない。
    run_record_artifacts = tuple(evidence.paths.values()) if evidence is not None else ()
    if problems:
        raise PayloadRejected(
            problems, supplementable=changes, preserved=preserved, run_record_artifacts=run_record_artifacts
        )

    if document is None:
        raise PayloadRejected(
            [PayloadProblem("artifacts", "candidates", "照合できる候補一覧が無い")],
            supplementable=changes,
            preserved=preserved,
            run_record_artifacts=run_record_artifacts,
        )
    result = deepcopy(payload)
    for change in changes:
        result[change.field] = deepcopy(change.value)
    if changes:
        rechecked = compare(result, paths, active)
        if rechecked.checks:
            raise PayloadRejected(
                [problem for problem, _ in rechecked.checks],
                supplementable=changes,
                preserved=preserved,
                run_record_artifacts=run_record_artifacts,
            )
    return PayloadSupplement(
        payload=result,
        fields=tuple(changes),
        review=paths["review_file"],
        candidates=paths["findings_file"],
        document=document,
        run_record=evidence.path if changes and evidence is not None else None,
        run_record_sha256=evidence.sha256 if changes and evidence is not None else None,
        request_sha256=request_sha256 if changes else None,
    )


def _stopped_failed_artifacts(
    result: Result,
    *,
    review_dir: Path,
    include: Callable[[Attempt], bool],
    verified: tuple[Attempt, frozenset[Path]] | None = None,
) -> list[Path]:
    """停止確認済みで成功していない試行が残した、レビューディレクトリ内の成果のパス。

    実行記録で照合した成果は、その試行の検出分からだけ除く。先行試行が同じパスを検出していれば残す。
    """
    leftover: list[Path] = []
    for attempt in result.attempts:
        if not include(attempt):
            continue
        if attempt.state == "success" and attempt.exit_code == 0:
            # runner が成功と終了コード 0 を記録していても、payload が success でなければ成果の
            # 照合を受けていない。旧 helper は成果を保存した後に cleanup で失敗すると、receipt を
            # success のまま payload を failed にするので、runner の状態だけで飛ばさない
            payload = attempt.payload
            if isinstance(payload, Mapping) and payload.get("status") == "success":
                continue
        if not attempt.stop_confirmed:
            continue
        found: list[Path] = []
        payload = attempt.payload
        if isinstance(payload, dict):
            for key in ("review_file", "findings_file"):
                path = _artifact(review_dir, payload.get(key))
                if path is not None:
                    found.append(path)
        found.extend(_leftover_by_provenance(attempt, review_dir))
        if verified is not None and attempt is verified[0]:
            found = [path for path in found if path.resolve() not in verified[1]]
        for path in found:
            if path not in leftover:
                leftover.append(path)
    return leftover


def failed_identity_artifacts(
    result: Result,
    *,
    runtimes: Mapping[str, Runtime],
    review_dir: Path,
) -> list[Path]:
    """同じ実行で失敗した agy・Muse 試行がレビューディレクトリに残した未照合の成果のパス。

    runtime は各 attempt の agent_id の runner 設定から決める（実担当や payload の runtime ではない）。
    fallback が成功して実担当が変わっても、先行する agy・Muse 試行の成果を見落とさない。照合できるのは
    成功した実 attempt だけなので、失敗した agy・Muse 試行の成果は未照合のまま後続の全件収集に入り得る。caller は
    工程を止める。runner が success・終了コード 0 でも payload が success でない試行は、成果の照合を
    受けていないので失敗として扱う。成果を残さない失敗（起動失敗・保存前の失敗）は空リストを返し、正常な
    fallback を妨げない。
    payload が無い・成果を指さない失敗でも、同じ attempt の binding と一致する provenance の保存成果があれば
    取りこぼさない（成果保存後に payload を出さず終了した失敗）。停止を確認できない試行のファイルは生きた
    書き手が差し替えうるので見ない。保存済み成果は変更・削除しない。
    """
    return _stopped_failed_artifacts(
        result, review_dir=review_dir, include=lambda attempt: requires_runner_identity(runtimes.get(attempt.agent_id))
    )


def stopped_failed_artifacts(
    result: Result, *, review_dir: Path, verified: tuple[Attempt, frozenset[Path]] | None = None
) -> list[Path]:
    """停止確認済みで成功していない全試行が残した未照合の成果のパス。

    payload が無い・成果を指さない失敗でも、同じ attempt の request と一致する provenance の保存成果を
    取りこぼさない。runner が success・終了コード 0 でも payload が success でない試行は、成果の照合を
    受けていないので失敗として扱う（旧 helper が成果の保存後に cleanup で失敗した場合）。固定した版の run は、
    成功した結果だけでなく、この成果も run の tool_commit と照合できなければ後続の全件収集に入れない。
    停止を確認できない試行のファイルは生きた書き手が差し替えうるので見ない。
    verified があれば、照合済みの成果は指定された試行の検出分からだけ除く。
    保存済み成果は変更・削除しない。
    """
    return _stopped_failed_artifacts(result, review_dir=review_dir, include=lambda _attempt: True, verified=verified)


def self_review_dir(payload: Mapping[str, Any], *, reviews_root: Path, pr_number: int) -> Path:
    """外部 self-review の保存先。helper は PR の review ディレクトリに保存するので、payload のパスから
    ディレクトリを取り出し、親の reviews/<owner>/<repo> の直下の ``#<PR>-*`` であることを確かめる。
    """
    value = payload.get("review_file")
    if not isinstance(value, str) or not value:
        raise ValueError("self-review payload has no review_file")
    directory = Path(value).parent
    if (
        not directory.is_absolute()
        or directory.is_symlink()
        or directory.resolve().parent != reviews_root.resolve()
        or not directory.name.startswith(f"#{pr_number}-")
        or not directory.is_dir()
    ):
        raise ValueError("self-review artifacts are not in this PR's review directory under the parent reviews root")
    return directory


def validate_reusable(
    document: Mapping[str, Any],
    *,
    findings_path: Path,
    review_path: Path,
    review_dir: Path,
    config: Config,
) -> None:
    """保存済み成果の再利用前に、同じ対象を指す実行記録の runner 欄を照合する。agy・Muse は必須。

    司令塔自身の来歴（provenance が source_identity.is_controller_self）の成果は runner の試行を持たないので、
    runtime の判定より先に、runner 欄の無い成功した実行記録との一致を runtime を問わず確かめる。
    それ以外は、runtime の選択を実担当（provenance.agent_id）の config と照合する。
    agy・Muse を名乗る成果も必須照合の対象。
    対応する記録が無い・runner の観測が無い・不一致なら ValueError（caller は工程を止める）。
    complete の status=success だけでは受け入れない（司令塔自身の来歴を除く）。既存成果は改変・削除しない。
    """
    reviewer = cast(dict[str, Any], document["reviewer"])
    provenance = cast(dict[str, Any], reviewer["provenance"])
    if source_identity.is_controller_self(provenance):
        source_identity.validate_controller_self_pair(
            review_dir, document, findings_path=findings_path, review_path=review_path
        )
        return
    agent_id = provenance.get("agent_id")
    agent = config.agents.get(agent_id) if isinstance(agent_id, str) else None
    runtime = agent.runtime if agent is not None else None
    if not requires_runner_identity(runtime):
        if requires_runner_identity(reviewer.get("runtime")):
            raise ValueError(
                "reusable candidates claim a runtime that requires runner identity, but the provenance agent does not"
            )
        return
    # 保存 reviewer.runtime も実担当の設定 runtime と一致させる（通常受け入れの照合と同じ規則）
    if reviewer.get("runtime") != runtime:
        raise ValueError("saved reviewer runtime does not match the provenance agent's configured runtime")
    expected_reviewer = {key: reviewer[key] for key in ("model", "runtime", "provenance")}
    runs = review_dir / "runs"
    matched: list[dict[str, Any]] = []
    if runs.is_dir() and not runs.is_symlink():
        for path in sorted(runs.glob("*.json")):
            if path.is_symlink() or not path.is_file() or path.resolve().parent != runs.resolve():
                continue
            try:
                document_value = record.read(path)
            except OSError, ValueError, RuntimeError:
                continue
            if document_value["pr"] != document["pr"] or document_value["reviewed_head"] != document["reviewed_head"]:
                continue
            if document_value["reviewer"] != expected_reviewer:
                continue
            outputs = document_value["outputs"]
            if not isinstance(outputs, dict):
                continue
            outputs = cast(dict[str, Any], outputs)
            if outputs.get("review_file") != review_path.name:
                continue
            if outputs.get("findings_file") != f"findings/{findings_path.name}":
                continue
            try:
                if outputs.get("review_sha256") != _sha256(review_path):
                    continue
                if outputs.get("findings_sha256") != _sha256(findings_path):
                    continue
            except OSError:
                continue
            matched.append(document_value)
    if not matched:
        raise ValueError("no run record points at these saved artifacts for the same PR, head, reviewer and binding")
    model = reviewer.get("model")
    session_id = provenance.get("session_id")
    if not isinstance(model, str) or not isinstance(session_id, str):
        raise ValueError(f"saved {runtime} reviewer is missing model or session_id")
    for document_value in matched:
        identity = record.runner_success_identity(document_value)
        if identity is not None and identity == (model, session_id):
            return
    raise ValueError(f"no stopped successful {runtime} run record matches the saved model/session_id")


def validate_saved_sources(review_dir: Path, *, repository: str, pr_number: int, config: Config | None = None) -> None:
    """全 HEAD の保存済み agy・Muse 成果を実行記録・runner 観測と照合する（review_source_identity への薄い委譲）。"""
    runtimes = {agent_id: agent.runtime for agent_id, agent in config.agents.items()} if config is not None else None
    source_identity.validate_saved_sources(review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes)


def validate_replacement_sources(
    review_dir: Path, *, repository: str, pr_number: int, config: Config, candidates: Mapping[Path, Any]
) -> dict[Path, str]:
    runtimes = {agent_id: agent.runtime for agent_id, agent in config.agents.items()}
    return source_identity.validate_replacement_sources(
        review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes, candidates=candidates
    )


def _observed_or_none(value: str | None) -> str | None:
    return None if value is None or value == "unknown" else value


def _validate_recovered_identity(
    runtime: Runtime, original: Attempt, document: Mapping[str, Any], run_record: Path
) -> None:
    """元の試行の開始情報と、元の runner が観測した識別情報を照合する。"""
    if original.request_path is None:
        raise ValueError("the original attempt has no request.json")
    try:
        request = Request.model_validate_json(original.request_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"the original attempt's request.json is unreadable: {error}") from error
    model, session_id = _observed_identity(runtime, original.request_path, request)
    reviewer = cast(dict[str, Any], document["reviewer"])
    provenance = cast(dict[str, Any], reviewer.get("provenance") or {})
    if reviewer.get("runtime") != runtime:
        raise ValueError(f"saved reviewer runtime does not match the configured runtime {runtime}")
    if reviewer.get("model") != model or provenance.get("session_id") != session_id:
        raise ValueError("saved reviewer model/session_id does not match the original attempt's startup observation")
    try:
        saved_run = record.read(run_record)
    except (OSError, ValueError, RuntimeError) as error:
        raise ValueError(f"the original run record is unreadable: {error}") from error
    original_identity = (original.identity.model, original.identity.session_id)
    if runtime == "muse":
        if (
            original.state != "success"
            or original.exit_code != 0
            or not original.stop_confirmed
            or original_identity != (model, session_id)
            or (saved_run["runner"] is not None and record.runner_success_identity(saved_run) != (model, session_id))
        ):
            raise ValueError("the original Muse attempt has no matching stopped successful runner observation")
        return

    # agy の回収は既存どおり、観測済みの識別値の食い違いを拒否する。
    observed = [original_identity]
    runner = saved_run["runner"]
    if isinstance(runner, dict):
        identity = cast(dict[str, Any], runner)["identity"]
        observed.append((identity.get("model"), identity.get("session_id")))
    for seen_model, seen_session in observed:
        if _observed_or_none(seen_model) not in (None, model) or _observed_or_none(seen_session) not in (
            None,
            session_id,
        ):
            raise ValueError("runner observed a model/session_id that differs from the original attempt's init")


def validate_accepted(
    result: Result,
    accepted: PayloadSupplement | ReemittedReport | LegacySavedReview,
    *,
    runtime: Runtime,
    repository: str,
    pr_number: int,
    pr_head: str,
    reviewed_head: str,
    review_dir: Path,
) -> None:
    """受け付けた成果に、agy・Muse の必須照合を行う（ループと run_roles.py の共通の入口）。

    通常の受け取りは、補った欄のうち status だけを最後の試行に入れて validate_result に渡す。
    回収（出し直し・旧形式）は、元の試行から観測した識別情報で照合する。
    """
    if not requires_runner_identity(runtime):
        return
    if isinstance(accepted, PayloadSupplement):
        checked = result
        attempt = result.attempts[-1] if result.attempts else None
        if (
            attempt is not None
            and isinstance(attempt.payload, dict)
            and any(item.field == "status" for item in accepted.fields)
        ):
            filled = attempt.model_copy(update={"payload": {**attempt.payload, "status": accepted.payload["status"]}})
            checked = result.model_copy(update={"attempts": [*result.attempts[:-1], filled]})
        validate_result(
            checked,
            runtime=runtime,
            repository=repository,
            pr_number=pr_number,
            pr_head=pr_head,
            reviewed_head=reviewed_head,
            review_dir=review_dir,
        )
        return
    if isinstance(accepted, ReemittedReport):
        _validate_recovered_identity(
            runtime, accepted.original_attempt, accepted.document, accepted.original_run_record
        )
    else:
        _validate_recovered_identity(runtime, accepted.attempt, accepted.document, accepted.run_record)
