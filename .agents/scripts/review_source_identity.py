#!/usr/bin/env python3
"""保存済み agy・Muse レビュー成果（全 HEAD の JSON / Markdown）と実行記録の共通照合（標準ライブラリのみ）。

通常入口（review_target --for-planning）と PR 修正ループ（cycle_begin・planning 移行前）の両方から呼ばれ、
過去の HEAD を含む未照合の agy・Muse 成果を候補収集・計画へ通さずに停止する。保存済みファイルは変更・削除しない。

司令塔自身の自己レビューと単独の司令塔のレビュー（provenance が is_controller_self の成果）は runner の試行を
持たないので、runtime の分類より先に見分け、runtime を問わず runner 欄の無い成功した実行記録との一致を必須にする。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import stat
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple, cast

BINDING_KEYS = ("run_id", "request_id", "agent_id", "role")
# agent-runner の設定は担当名 self を予約しているので、設定上の担当がこの agent_id を名乗ることは無い
CONTROLLER_SELF_AGENT = "self"
CONTROLLER_SELF_ROLES = ("self-review", "pr-review")
_REVIEWER_IDENTITY_KEYS = ("model", "runtime", "provenance")
# review_run.py の complete がレビューファイルの末尾に書く実行情報の節
_EXECUTION_MARKER = "<!-- pr-review:execution -->"
_EXECUTION_BLOCK = re.compile(r"\A\s*```json\n(?P<body>.*)\n```\s*\Z", re.DOTALL)
_REVIEWER_LINE = re.compile(
    r"^-\s*レビュアー\s*[:：]\s*(?P<model>.+?)\s*[（(]ランタイム\s*[:：]\s*(?P<runtime>[^）)\s]+)\s*[）)]\s*$"
)
_HISTORY_ROW = re.compile(r"^\|[^|\n]*\|\s*`?(?P<head>[0-9a-f]+)`?\s*\|\s*(?:Initial|Update)\s*\|\s*$")
_FINDINGS_FILENAME = re.compile(r"^(?P<stem>.+)-(?P<head>[0-9a-f]{12})\.json$")


def _load_sibling(filename: str, module_name: str) -> ModuleType:
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


findings = _load_sibling("review_findings.py", "review_source_identity_findings")
target = _load_sibling("review_target.py", "review_source_identity_target")


def requires_runner_identity(runtime: object) -> bool:
    """外部担当の成果に、同じ runner 試行の停止確認済みの観測を要求する。"""
    return isinstance(runtime, str) and runtime in ("agy", "muse")


def runner_success_identity(document: Mapping[str, Any]) -> tuple[str, str] | None:
    """runner 欄の停止確認済み成功 attempt の (model, session_id)。欠落・unknown・不一致の形は None。

    complete の status=success は見ない。
    """
    runner = document.get("runner")
    if not isinstance(runner, dict):
        return None
    runner_map = cast(dict[str, Any], runner)
    attempt = runner_map.get("attempt")
    identity = runner_map.get("identity")
    if not isinstance(attempt, dict) or not isinstance(identity, dict):
        return None
    attempt_map = cast(dict[str, Any], attempt)
    identity_map = cast(dict[str, Any], identity)
    if (
        attempt_map.get("state") != "success"
        or attempt_map.get("exit_code") != 0
        or attempt_map.get("stop_confirmed") is not True
    ):
        return None
    model = _known_str(identity_map.get("model"))
    session_id = _known_str(identity_map.get("session_id"))
    if model is None or session_id is None:
        return None
    return model, session_id


def _known_str(value: object) -> str | None:
    if isinstance(value, str) and value.strip() and value != "unknown":
        return value
    return None


def is_controller_self(provenance: Mapping[str, Any]) -> bool:
    """司令塔自身の自己レビューまたは単独の司令塔のレビュー（review_run.py prepare の agy・--request なし）の来歴か。

    自己レビューは run_roles.py の self の 1 回枠から prepare が作った binding を持つ。
    run_id・request_id が unknown の self（この変更より前の記録）は含めない。
    """
    return (
        provenance.get("agent_id") == CONTROLLER_SELF_AGENT
        and provenance.get("role") in CONTROLLER_SELF_ROLES
        and _known_str(provenance.get("run_id")) is not None
        and _known_str(provenance.get("request_id")) is not None
    )


def _controller_self_reviewer(value: object) -> dict[str, Any] | None:
    """provenance が司令塔自身の来歴を示す reviewer。それ以外は None。"""
    reviewer = _as_dict(value)
    provenance = _as_dict(reviewer.get("provenance")) if reviewer is not None else None
    if reviewer is None or provenance is None or not is_controller_self(provenance):
        return None
    return reviewer


def _same_repository(left: str, right: str) -> bool:
    return left.casefold() == right.casefold()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require_regular_no_symlink(path: Path, *, parent: Path) -> None:
    if path.is_symlink():
        raise ValueError(f"{path}: symlink は許可されません")
    try:
        st = path.lstat()
    except OSError as error:
        raise ValueError(f"{path}: ファイル情報を読めません: {error}") from error
    if not stat.S_ISREG(st.st_mode) or path.resolve().parent != parent.resolve():
        raise ValueError(f"{path}: レビューディレクトリ直下の通常ファイルではありません")


class _MarkdownMeta:
    """レビュー Markdown から抽出したヘッダと履歴（sys.modules 未登録の importlib 読込のため dataclass 不使用）。"""

    def __init__(self, *, model: str | None, runtime: str | None, history_heads: tuple[str, ...]) -> None:
        self.model = model
        self.runtime = runtime
        self.history_heads = history_heads

    def matches_head(self, head: str) -> bool:
        if not self.history_heads:
            return False
        latest = self.history_heads[-1]
        return len(latest) >= 12 and head.startswith(latest)


def _parse_markdown_meta(text: str) -> _MarkdownMeta:
    model: str | None = None
    runtime: str | None = None
    heads: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if model is None:
            reviewer_match = _REVIEWER_LINE.match(line)
            if reviewer_match is not None:
                model = reviewer_match.group("model").strip()
                runtime = reviewer_match.group("runtime").strip()
                continue
        row_match = _HISTORY_ROW.match(line)
        if row_match is not None:
            heads.append(row_match.group("head"))
    return _MarkdownMeta(model=model, runtime=runtime, history_heads=tuple(heads))


def _execution_info(text: str) -> dict[str, Any] | None:
    """complete が本文の末尾に書いた実行情報の節の JSON。節が無い・読めなければ None。

    complete は節の前の本文から同じ節を取り除いてから末尾に足すので、最後のマーカーの後ろだけを読む。
    """
    if _EXECUTION_MARKER not in text:
        return None
    match = _EXECUTION_BLOCK.match(text.rsplit(_EXECUTION_MARKER, 1)[1])
    if match is None:
        return None
    try:
        parsed = json.loads(match.group("body"))
    except json.JSONDecodeError:
        return None
    return _as_dict(parsed)


class _RunRecord:
    """runs/*.json の検証済み実行記録（importlib で sys.modules に登録されない読み込みに対応）。"""

    def __init__(
        self,
        *,
        path: Path,
        document: dict[str, Any],
        reviewer: dict[str, Any],
        provenance: dict[str, Any],
        outputs: dict[str, Any] | None,
        binding: tuple[str, ...] | None,
        runner_identity: tuple[str, str] | None,
        requires_identity: bool,
    ) -> None:
        self.path = path
        self.document = document
        self.reviewer = reviewer
        self.provenance = provenance
        self.outputs = outputs
        self.binding = binding
        self.runner_identity = runner_identity
        self.requires_identity = requires_identity


def _extract_binding(provenance: Mapping[str, Any]) -> tuple[str, ...] | None:
    values: list[str] = []
    for key in BINDING_KEYS:
        val = _known_str(provenance.get(key))
        if val is None:
            return None
        values.append(val)
    return tuple(values)


def _as_dict(value: object) -> dict[str, Any] | None:
    return cast(dict[str, Any], value) if isinstance(value, dict) else None


def _record_requires_runner_identity(reviewer: Mapping[str, Any], runtimes: Mapping[str, str]) -> bool:
    if requires_runner_identity(reviewer.get("runtime")):
        return True
    provenance = _as_dict(reviewer.get("provenance"))
    if provenance is not None:
        agent_id = provenance.get("agent_id")
        if isinstance(agent_id, str) and requires_runner_identity(runtimes.get(agent_id)):
            return True
    return False


def _load_run_records(
    review_dir: Path, *, repository: str, pr_number: int, runtimes: Mapping[str, str]
) -> list[_RunRecord]:
    runs_dir = review_dir / "runs"
    if runs_dir.is_symlink():
        raise ValueError(f"{runs_dir}: symlink の runs ディレクトリは許可されません")
    if not runs_dir.is_dir():
        return []
    runs_resolved = runs_dir.resolve()
    records: list[_RunRecord] = []
    for path in sorted(runs_dir.iterdir()):
        if path.suffix != ".json":
            continue
        if path.is_symlink() or path.resolve().parent != runs_resolved:
            continue
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            doc = cast(dict[str, Any], findings.validate_document(raw))
        except OSError, ValueError, RuntimeError:
            continue
        if doc.get("kind") != "review_run":
            continue
        pr = _as_dict(doc.get("pr"))
        if pr is None or not _same_repository(str(pr.get("repository", "")), repository):
            continue
        if pr.get("number") != pr_number:
            continue
        reviewer = cast(dict[str, Any], doc["reviewer"])
        provenance = cast(dict[str, Any], reviewer["provenance"])
        outputs = _as_dict(doc.get("outputs"))
        records.append(
            _RunRecord(
                path=path,
                document=doc,
                reviewer=reviewer,
                provenance=provenance,
                outputs=outputs,
                binding=_extract_binding(provenance),
                runner_identity=runner_success_identity(doc),
                requires_identity=_record_requires_runner_identity(reviewer, runtimes),
            )
        )
    return records


def _json_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return None, str(error)
    if not isinstance(parsed, dict):
        return None, "JSON object ではありません"
    return cast(dict[str, Any], parsed), None


def _findings_stem(path: Path) -> str | None:
    match = _FINDINGS_FILENAME.match(path.name)
    return match.group("stem") if match is not None else None


def _saved_model_stem(value: object) -> str | None:
    """保存名に使うモデル stem。review_target.validate_model_name と同じ変換にそろえる。"""
    model = _known_str(value)
    if model is None or model != model.strip():
        return None
    return re.sub(r"\s+", "-", model.replace("/", "-"))


def _expected_stems(rec: _RunRecord) -> set[str]:
    model = _saved_model_stem(rec.reviewer.get("model"))
    reviewed_head = rec.document.get("reviewed_head")
    review_kind = rec.document.get("review_kind")
    if model is None or not isinstance(reviewed_head, str) or not reviewed_head:
        return set()
    review_commit = reviewed_head if review_kind == "commit" else None
    agent_id = _known_str(rec.provenance.get("agent_id"))
    stems: set[str] = set()
    for candidate_agent in (None,) if agent_id is None else (None, agent_id):
        try:
            stems.add(
                cast(str, target.review_artifact_stem(model, agent_id=candidate_agent, review_commit=review_commit))
            )
        except target.TargetError:
            continue
    return stems


def _expected_markdown_names(rec: _RunRecord) -> set[str]:
    return {f"{stem}.md" for stem in _expected_stems(rec)}


def _expected_findings_names(rec: _RunRecord) -> set[str]:
    reviewed_head = rec.document.get("reviewed_head")
    if not isinstance(reviewed_head, str) or len(reviewed_head) < 12:
        return set()
    return {f"{stem}-{reviewed_head[:12]}.json" for stem in _expected_stems(rec)}


def _output_matches_runner_record(
    rec: _RunRecord,
    *,
    output_key: str,
    sha_key: str,
    saved_path: Path,
    saved_name: str,
    runtime: str | None,
) -> bool:
    """パス名の一致だけで現在の成果を照合が必要な担当に帰属させない。

    runtime が不明な成果は従来どおりパス名で帰属させる。runtime が既知の成果は、
    記録のハッシュが現在のファイルと一致するときだけ帰属させる。
    """
    if rec.outputs is None or rec.outputs.get(output_key) != saved_name:
        return False
    return runtime is None or rec.outputs.get(sha_key) == _sha256(saved_path)


def _md_matches_runner_record(md_path: Path, meta: _MarkdownMeta, rec: _RunRecord) -> bool:
    runtime = _known_str(meta.runtime)
    if _output_matches_runner_record(
        rec,
        output_key="review_file",
        sha_key="review_sha256",
        saved_path=md_path,
        saved_name=md_path.name,
        runtime=runtime,
    ):
        return True
    if runtime is not None:
        return False
    if md_path.name in _expected_markdown_names(rec):
        return True
    rec_model = _saved_model_stem(rec.reviewer.get("model"))
    if rec_model is not None and _saved_model_stem(meta.model) == rec_model:
        return True
    return rec_model is None and meta.matches_head(str(rec.document.get("reviewed_head", "")))


def _findings_require_runner_identity(
    path: Path,
    raw_doc: Mapping[str, Any] | None,
    *,
    required_records: list[_RunRecord],
    required_md_names: set[str],
    runtimes: Mapping[str, str],
) -> bool:
    rel = f"findings/{path.name}"
    reviewer = _as_dict(raw_doc.get("reviewer")) if raw_doc is not None else None
    doc_runtime = _known_str(reviewer.get("runtime")) if reviewer is not None else None
    if any(
        _output_matches_runner_record(
            rec,
            output_key="findings_file",
            sha_key="findings_sha256",
            saved_path=path,
            saved_name=rel,
            runtime=doc_runtime,
        )
        for rec in required_records
    ):
        return True
    if reviewer is not None:
        if requires_runner_identity(reviewer.get("runtime")):
            return True
        provenance = _as_dict(reviewer.get("provenance"))
        if provenance is not None:
            agent_id = provenance.get("agent_id")
            if isinstance(agent_id, str) and requires_runner_identity(runtimes.get(agent_id)):
                return True
            binding = _extract_binding(provenance)
            if binding is not None and any(rec.binding == binding for rec in required_records):
                return True
    # 他 runtime（pi 等）が明示されている成果は、同名 <model>.md の存在だけで runner の照合対象にしない。
    if doc_runtime is not None:
        return False
    if any(path.name in _expected_findings_names(rec) for rec in required_records):
        return True
    stem = _findings_stem(path)
    if stem is not None and f"{stem}.md" in required_md_names:
        return True
    if reviewer is not None:
        review_file = reviewer.get("review_file")
        if isinstance(review_file, str) and review_file in required_md_names:
            return True
    return False


def _checked_candidates(
    path: Path,
    raw_doc: dict[str, Any] | None,
    read_error: str | None,
    *,
    repository: str,
    pr_number: int,
    label: str,
) -> tuple[dict[str, Any], dict[str, Any], str, str]:
    """候補一覧の形式・kind・source・PR・reviewer.model・ファイル名を検査する。

    文書・reviewer・model・review_file を返す。
    """
    if raw_doc is None:
        raise ValueError(f"{path}: {label}候補一覧を読めません: {read_error}")
    try:
        doc = findings.validate_document(raw_doc)
    except Exception as error:
        raise ValueError(f"{path}: {label}候補一覧の形式が不正です: {error}") from error
    if doc.get("kind") != "candidates" or doc.get("schema") != findings.PROVENANCE_SCHEMA_ID:
        raise ValueError(f"{path}: {label}候補一覧の kind または schema が不正です")
    if doc.get("source") != "reviewer":
        raise ValueError(f"{path}: {label}候補一覧の source が reviewer ではありません")
    pr = cast(dict[str, Any], doc["pr"])
    if not _same_repository(str(pr["repository"]), repository) or pr["number"] != pr_number:
        raise ValueError(f"{path}: 対象の PR（{repository} #{pr_number}）と一致しません")
    reviewer = cast(dict[str, Any], doc["reviewer"])
    model = _known_str(reviewer.get("model"))
    if model is None:
        raise ValueError(f"{path}: {label}成果に有効な reviewer.model がありません")
    review_file = reviewer.get("review_file")
    reviewed_head = str(doc["reviewed_head"])
    if not isinstance(review_file, str) or path.name != f"{Path(review_file).stem}-{reviewed_head[:12]}.json":
        raise ValueError(f"{path}: ファイル名が review_file・reviewed_head と一致しません")
    return doc, reviewer, model, review_file


def _matches_unobserved_record(
    rec: _RunRecord,
    reviewer: Mapping[str, Any],
    *,
    reviewed_head: object,
    review_name: str,
    review_digest: str | None,
    findings_rel: str | None = None,
    findings_digest: str | None = None,
) -> bool:
    """runner 欄の無い（runner の試行でない）成功した実行記録が、同じ reviewer・HEAD・成果とハッシュを指すか。

    review_digest が None のときは本文のハッシュを照合しない（本文が後の HEAD に上書きされる単独レビューのため）。
    """
    if rec.document.get("status") != "success" or rec.document.get("runner") is not None:
        return False
    if rec.document.get("reviewed_head") != reviewed_head:
        return False
    if rec.reviewer != {key: reviewer.get(key) for key in _REVIEWER_IDENTITY_KEYS}:
        return False
    outputs = rec.outputs
    if outputs is None or outputs.get("review_file") != review_name:
        return False
    if review_digest is not None and outputs.get("review_sha256") != review_digest:
        return False
    return findings_rel is None or (
        outputs.get("findings_file") == findings_rel and outputs.get("findings_sha256") == findings_digest
    )


def _validate_controller_self_findings(
    path: Path,
    raw_doc: dict[str, Any],
    *,
    repository: str,
    pr_number: int,
    records: list[_RunRecord],
    reviews: Mapping[str, Path],
) -> None:
    doc, reviewer, _model, review_file = _checked_candidates(
        path, raw_doc, None, repository=repository, pr_number=pr_number, label="司令塔自身の"
    )
    if review_file not in reviews:
        raise ValueError(f"{path}: 対になるレビューファイル {review_file} がありません")
    findings_digest = _sha256(path)
    if any(
        _matches_unobserved_record(
            rec,
            reviewer,
            reviewed_head=doc["reviewed_head"],
            review_name=review_file,
            review_digest=None,
            findings_rel=f"findings/{path.name}",
            findings_digest=findings_digest,
        )
        for rec in records
    ):
        return
    raise ValueError(
        f"{path}: 司令塔自身の成果に、runner 欄の無い成功した実行記録"
        "（reviewer・HEAD・本文の名前・候補一覧のパスとハッシュ）の一致がありません"
    )


def _controller_self_findings_output_matches(rec: _RunRecord, review_dir: Path) -> bool:
    """実行記録の outputs が指す候補一覧が実在し、記録のハッシュと一致するか。"""
    outputs = rec.outputs
    if outputs is None:
        return False
    findings_rel = outputs.get("findings_file")
    findings_digest = outputs.get("findings_sha256")
    if not isinstance(findings_rel, str) or not isinstance(findings_digest, str):
        return False
    findings_path = review_dir / findings_rel
    try:
        _require_regular_no_symlink(findings_path, parent=review_dir / "findings")
        return _sha256(findings_path) == findings_digest
    except OSError, ValueError:
        return False


def _validate_controller_self_markdown(
    path: Path, execution: Mapping[str, Any], *, records: list[_RunRecord], review_dir: Path
) -> None:
    reviewer = cast(dict[str, Any], execution["reviewer"])
    if _known_str(reviewer.get("model")) is None:
        raise ValueError(f"{path}: 司令塔自身のレビューファイルに有効な reviewer.model がありません")
    digest = _sha256(path)
    if any(
        _matches_unobserved_record(
            rec, reviewer, reviewed_head=execution.get("reviewed_head"), review_name=path.name, review_digest=digest
        )
        and _controller_self_findings_output_matches(rec, review_dir)
        for rec in records
    ):
        return
    raise ValueError(
        f"{path}: 司令塔自身のレビューファイルに、runner 欄の無い成功した実行記録"
        "（reviewer・HEAD・本文のハッシュ・候補一覧の実在とハッシュ）の一致がありません"
    )


def validate_controller_self_pair(
    review_dir: Path, document: Mapping[str, Any], *, findings_path: Path, review_path: Path
) -> None:
    """司令塔自身の来歴の候補一覧と対の本文を、runner 欄の無い成功した実行記録と照合する（再利用の判定の前）。

    document は形式を検査済みの候補一覧。一致する記録が無ければ ValueError。保存済みのファイルは変更しない。
    """
    reviewer = _controller_self_reviewer(document.get("reviewer"))
    if reviewer is None:
        raise ValueError("saved candidates do not carry a controller self-review binding")
    if _known_str(reviewer.get("model")) is None:
        raise ValueError("controller self-review candidates have no known reviewer.model")
    pr = cast(dict[str, Any], document["pr"])
    records = _load_run_records(review_dir, repository=str(pr["repository"]), pr_number=pr["number"], runtimes={})
    try:
        review_digest = _sha256(review_path)
        findings_digest = _sha256(findings_path)
    except OSError as error:
        raise ValueError(f"controller self-review artifacts are unreadable: {error}") from error
    if any(
        _matches_unobserved_record(
            rec,
            reviewer,
            reviewed_head=document.get("reviewed_head"),
            review_name=review_path.name,
            review_digest=review_digest,
            findings_rel=f"findings/{findings_path.name}",
            findings_digest=findings_digest,
        )
        for rec in records
    ):
        return
    raise ValueError(
        "no successful run record without a runner attempt points at these controller self-review artifacts "
        "for the same PR, head, reviewer and hashes"
    )


class ReplacementCandidate(NamedTuple):
    """固定版の一次担当が今の HEAD で置き換えられる対。まだ本人照合には通っていない。"""

    head: str
    agent: str
    review: Path
    review_sha256: str
    findings_sha256: str


def _validate_runner_findings(
    path: Path,
    raw_doc: dict[str, Any] | None,
    read_error: str | None,
    *,
    repository: str,
    pr_number: int,
    records: list[_RunRecord],
    runtimes: Mapping[str, str],
    candidate: ReplacementCandidate | None,
) -> _RunRecord | None:
    doc, reviewer, model, review_file = _checked_candidates(
        path, raw_doc, read_error, repository=repository, pr_number=pr_number, label="runner 照合対象の"
    )
    provenance = cast(dict[str, Any], reviewer["provenance"])
    runtime = reviewer.get("runtime")
    if not requires_runner_identity(runtime):
        raise ValueError(f"{path}: runner 照合対象の成果に対応する reviewer.runtime がありません")
    agent_id = _known_str(provenance.get("agent_id"))
    if agent_id is None:
        raise ValueError(f"{path}: runner 照合対象の成果に有効な agent_id がありません")
    if agent_id in runtimes and runtimes[agent_id] != runtime:
        raise ValueError(f"{path}: 設定上の担当 {agent_id!r} の runtime が {runtime!r} と一致しません")
    session_id = _known_str(provenance.get("session_id"))
    if session_id is None:
        raise ValueError(f"{path}: runner 照合対象の成果に有効な session_id がありません")
    if _extract_binding(provenance) is None:
        raise ValueError(f"{path}: request binding（run_id/request_id/agent_id/role）が不足しています")
    reviewed_head = str(doc["reviewed_head"])

    expected_reviewer = {key: reviewer[key] for key in _REVIEWER_IDENTITY_KEYS}
    digest = _sha256(path)
    expected_rel = f"findings/{path.name}"
    for rec in records:
        if rec.document.get("reviewed_head") != reviewed_head:
            continue
        if rec.reviewer != expected_reviewer:
            continue
        if rec.outputs is None:
            continue
        if rec.outputs.get("review_file") != review_file:
            continue
        if rec.outputs.get("findings_file") != expected_rel:
            continue
        if rec.outputs.get("findings_sha256") != digest:
            continue
        if rec.runner_identity == (model, session_id):
            return None
    # 取り直しの対象は、同じ要求を指す成功記録が一意で runner だけが欠ける対に限定する。
    if (
        candidate is not None
        and reviewed_head == candidate.head
        and candidate.agent == agent_id
        and provenance.get("role") == "inspect"
        and runtimes.get(agent_id) == runtime
        and candidate.review == path.parent.parent / review_file
        and digest == candidate.findings_sha256
    ):
        binding = _extract_binding(provenance)
        matching = [rec for rec in records if rec.binding == binding]
        if (
            len(matching) == 1
            and matching[0].document["review_kind"] == "pr_head"
            and matching[0].document["pr_head"] == candidate.head
            and _matches_unobserved_record(
                matching[0],
                reviewer,
                reviewed_head=reviewed_head,
                review_name=review_file,
                review_digest=candidate.review_sha256,
                findings_rel=expected_rel,
                findings_digest=digest,
            )
        ):
            return matching[0]
    raise ValueError(f"{path}: 対応する停止確認済み成功の {runtime} 実行記録・ハッシュ・session の一致がありません")


def _validate_runner_markdown(
    path: Path,
    meta: _MarkdownMeta,
    text: str,
    *,
    records: list[_RunRecord],
    runtimes: Mapping[str, str],
    pending: _RunRecord | None,
) -> None:
    del text  # meta carries parsed reviewer & Review history outside fences
    runtime = meta.runtime
    if not requires_runner_identity(runtime):
        raise ValueError(f"{path}: runner 照合対象のレビューファイルに対応するランタイムがありません（{runtime!r}）")
    model = _known_str(meta.model)
    if model is None:
        raise ValueError(f"{path}: runner 照合対象のレビューファイルのモデル名が不足または unknown です")
    digest = _sha256(path)
    for rec in records:
        if rec.outputs is None:
            continue
        if rec.outputs.get("review_file") != path.name:
            continue
        if rec.outputs.get("review_sha256") != digest:
            continue
        if rec.reviewer.get("runtime") != runtime or rec.reviewer.get("model") != model:
            continue
        if rec.binding is None:
            continue
        agent_id = _known_str(rec.provenance.get("agent_id"))
        session_id = _known_str(rec.provenance.get("session_id"))
        if agent_id is None or session_id is None:
            continue
        if agent_id in runtimes and runtimes[agent_id] != runtime:
            continue
        if not meta.matches_head(str(rec.document["reviewed_head"])):
            continue
        if rec is pending or (pending is None and rec.runner_identity == (model, session_id)):
            return
    raise ValueError(f"{path}: 停止確認済み成功の {runtime} 実行記録とハッシュ・Review history が一致しません")


def validate_saved_sources(
    review_dir: Path,
    *,
    repository: str,
    pr_number: int,
    runtimes: Mapping[str, str] | None = None,
) -> None:
    """レビューディレクトリ内の全 HEAD の保存済み agy・Muse 成果（JSON・Markdown）を実行記録・runner 観測と照合する。

    司令塔自身の来歴の成果（候補一覧の reviewer.provenance、または本文の実行情報の節の reviewer.provenance が
    is_controller_self）は runtime の分類より先に分け、runtime を問わず runner 欄の無い成功した実行記録との
    一致を必須にする。それ以外の成果は従来どおり（外部担当の agy・Muse は runner の観測と照合する）。
    """
    _check_sources(review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes, candidates={})


def validate_replacement_sources(
    review_dir: Path,
    *,
    repository: str,
    pr_number: int,
    runtimes: Mapping[str, str],
    candidates: Mapping[Path, ReplacementCandidate],
) -> dict[Path, str]:
    """取り直し前の全件照合。保留した両ファイルとそのハッシュを返す。計画前には使わない。"""
    pending = _check_sources(
        review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes, candidates=candidates
    )
    if not pending:
        raise ValueError("取り直しの対象となる未観測の対がありません")
    return pending


def _check_sources(
    review_dir: Path,
    *,
    repository: str,
    pr_number: int,
    runtimes: Mapping[str, str] | None,
    candidates: Mapping[Path, ReplacementCandidate],
) -> dict[Path, str]:
    if review_dir.is_symlink():
        raise ValueError(f"{review_dir}: symlink のレビューディレクトリは許可されません")
    if not review_dir.exists():
        return {}
    if not review_dir.is_dir():
        raise ValueError(f"{review_dir}: レビューディレクトリがディレクトリではありません")

    runtimes_map = dict(runtimes or {})
    records = _load_run_records(review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes_map)
    required_records = [rec for rec in records if rec.requires_identity]

    md_dir_entries = [entry for entry in sorted(review_dir.iterdir()) if entry.suffix == ".md"]
    md_files: list[tuple[Path, _MarkdownMeta, str]] = []
    controller_md: list[tuple[Path, dict[str, Any]]] = []
    for md_path in md_dir_entries:
        _require_regular_no_symlink(md_path, parent=review_dir)
        text = md_path.read_text(encoding="utf-8")
        md_files.append((md_path, _parse_markdown_meta(text), text))
        execution = _execution_info(text)
        if execution is not None and _controller_self_reviewer(execution.get("reviewer")) is not None:
            controller_md.append((md_path, execution))

    findings_dir = review_dir / "findings"
    if findings_dir.is_symlink():
        raise ValueError(f"{findings_dir}: symlink の findings ディレクトリは許可されません")
    findings_entries: list[tuple[Path, dict[str, Any] | None, str | None]] = []
    controller_findings: list[tuple[Path, dict[str, Any]]] = []
    if findings_dir.exists():
        if not findings_dir.is_dir():
            raise ValueError(f"{findings_dir}: findings がディレクトリではありません")
        for f_path in sorted(findings_dir.iterdir()):
            if f_path.suffix != ".json":
                continue
            _require_regular_no_symlink(f_path, parent=findings_dir)
            raw_doc, read_error = _json_object(f_path)
            if raw_doc is not None and _controller_self_reviewer(raw_doc.get("reviewer")) is not None:
                controller_findings.append((f_path, raw_doc))
                continue
            findings_entries.append((f_path, raw_doc, read_error))

    # 司令塔自身の来歴は runner の試行を持たないので、runner の照合対象の判定より先に照合する
    reviews = {md_path.name: md_path for md_path, _meta, _text in md_files}
    for f_path, raw_doc in controller_findings:
        _validate_controller_self_findings(
            f_path, raw_doc, repository=repository, pr_number=pr_number, records=records, reviews=reviews
        )
    for md_path, execution in controller_md:
        _validate_controller_self_markdown(md_path, execution, records=records, review_dir=review_dir)
    controller_md_names = {md_path.name for md_path, _execution in controller_md}

    md_by_name = {md_path.name: (md_path, meta) for md_path, meta, _ in md_files}
    required_md_names: set[str] = {
        md_path.name
        for md_path, meta, _ in md_files
        if requires_runner_identity(meta.runtime)
        or any(_md_matches_runner_record(md_path, meta, rec) for rec in required_records)
    }
    for rec in required_records:
        if rec.outputs is not None:
            name = rec.outputs.get("review_file")
            if isinstance(name, str) and name and name not in md_by_name:
                required_md_names.add(name)

    required_findings_paths: set[Path] = set()
    runner_findings: list[tuple[Path, dict[str, Any] | None, str | None]] = []
    while True:
        added = False
        for f_path, raw_doc, read_error in findings_entries:
            if f_path in required_findings_paths:
                continue
            if not _findings_require_runner_identity(
                f_path,
                raw_doc,
                required_records=required_records,
                required_md_names=required_md_names,
                runtimes=runtimes_map,
            ):
                continue
            required_findings_paths.add(f_path)
            runner_findings.append((f_path, raw_doc, read_error))
            added = True
            reviewer = _as_dict(raw_doc.get("reviewer")) if raw_doc is not None else None
            review_name = reviewer.get("review_file") if reviewer is not None else None
            if isinstance(review_name, str) and review_name:
                md_entry = md_by_name.get(review_name)
                if (
                    md_entry is None
                    or _known_str(md_entry[1].runtime) is None
                    or requires_runner_identity(md_entry[1].runtime)
                ):
                    required_md_names.add(review_name)
        if not added:
            break

    pending: dict[Path, _RunRecord] = {}
    hashes: dict[Path, str] = {}
    for f_path, raw_doc, read_error in sorted(runner_findings, key=lambda item: item[0]):
        candidate = candidates.get(f_path)
        record = _validate_runner_findings(
            f_path,
            raw_doc,
            read_error,
            repository=repository,
            pr_number=pr_number,
            records=records,
            runtimes=runtimes_map,
            candidate=candidate,
        )
        if record is not None and candidate is not None:
            if candidate.review.name in controller_md_names or candidate.review.name not in md_by_name:
                raise ValueError(f"{f_path}: 一次担当の本文と対応していません")
            pending[candidate.review] = record
            hashes[candidate.review] = candidate.review_sha256
            hashes[f_path] = candidate.findings_sha256

    for md_path, meta, text in md_files:
        if md_path.name in required_md_names and md_path.name not in controller_md_names:
            _validate_runner_markdown(
                md_path, meta, text, records=records, runtimes=runtimes_map, pending=pending.get(md_path)
            )
    return hashes
