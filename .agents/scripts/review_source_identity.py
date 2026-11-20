#!/usr/bin/env python3
"""保存済みレビュー成果と実行記録の共通照合（標準ライブラリのみ）。

通常入口（review_target --for-planning）と PR 修正ループ（cycle_begin・planning 移行前）の両方から呼ばれ、
過去の HEAD を含む未照合の agy 成果と、固定した run の batch が残した未受け付けの成果を候補収集・計画へ
通さずに停止する。保存済みファイルは変更・削除しない。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, cast

BINDING_KEYS = ("run_id", "request_id", "agent_id", "role")
_REVIEWER_LINE = re.compile(
    r"^-\s*レビュアー\s*[:：]\s*(?P<model>.+?)\s*[（(]ランタイム\s*[:：]\s*(?P<runtime>[^）)\s]+)\s*[）)]\s*$"
)
_HISTORY_ROW = re.compile(r"^\|[^|\n]*\|\s*`?(?P<head>[0-9a-f]+)`?\s*\|\s*(?:Initial|Update)\s*\|\s*$")
_FINDINGS_FILENAME = re.compile(r"^(?P<stem>.+)-(?P<head>[0-9a-f]{12})\.json$")
_FULL_HEAD = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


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
        is_agy: bool,
    ) -> None:
        self.path = path
        self.document = document
        self.reviewer = reviewer
        self.provenance = provenance
        self.outputs = outputs
        self.binding = binding
        self.runner_identity = runner_identity
        self.is_agy = is_agy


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


def _record_is_agy(reviewer: Mapping[str, Any], runtimes: Mapping[str, str]) -> bool:
    if reviewer.get("runtime") == "agy":
        return True
    provenance = _as_dict(reviewer.get("provenance"))
    if provenance is not None:
        agent_id = provenance.get("agent_id")
        if isinstance(agent_id, str) and runtimes.get(agent_id) == "agy":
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
                is_agy=_record_is_agy(reviewer, runtimes),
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


def _output_matches_agy_record(
    rec: _RunRecord,
    *,
    output_key: str,
    sha_key: str,
    saved_path: Path,
    saved_name: str,
    runtime: str | None,
) -> bool:
    """パス名の一致だけで現在の成果を agy に帰属させない。

    runtime が不明な成果は従来どおりパス名で帰属させる。runtime が既知の成果は、
    記録のハッシュが現在のファイルと一致するときだけ帰属させる。
    """
    if rec.outputs is None or rec.outputs.get(output_key) != saved_name:
        return False
    return runtime is None or rec.outputs.get(sha_key) == _sha256(saved_path)


def _md_matches_agy_record(md_path: Path, meta: _MarkdownMeta, rec: _RunRecord) -> bool:
    runtime = _known_str(meta.runtime)
    if _output_matches_agy_record(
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


def _findings_is_agy(
    path: Path,
    raw_doc: Mapping[str, Any] | None,
    *,
    agy_records: list[_RunRecord],
    agy_md_names: set[str],
    runtimes: Mapping[str, str],
) -> bool:
    rel = f"findings/{path.name}"
    reviewer = _as_dict(raw_doc.get("reviewer")) if raw_doc is not None else None
    doc_runtime = _known_str(reviewer.get("runtime")) if reviewer is not None else None
    if any(
        _output_matches_agy_record(
            rec,
            output_key="findings_file",
            sha_key="findings_sha256",
            saved_path=path,
            saved_name=rel,
            runtime=doc_runtime,
        )
        for rec in agy_records
    ):
        return True
    if reviewer is not None:
        if reviewer.get("runtime") == "agy":
            return True
        provenance = _as_dict(reviewer.get("provenance"))
        if provenance is not None:
            agent_id = provenance.get("agent_id")
            if isinstance(agent_id, str) and runtimes.get(agent_id) == "agy":
                return True
            binding = _extract_binding(provenance)
            if binding is not None and any(rec.binding == binding for rec in agy_records):
                return True
    # 他 runtime（pi 等）が明示されている成果は、同名 <model>.md の存在だけで agy 扱いしない。
    if doc_runtime is not None:
        return False
    if any(path.name in _expected_findings_names(rec) for rec in agy_records):
        return True
    stem = _findings_stem(path)
    if stem is not None and f"{stem}.md" in agy_md_names:
        return True
    if reviewer is not None:
        review_file = reviewer.get("review_file")
        if isinstance(review_file, str) and review_file in agy_md_names:
            return True
    return False


def _validate_agy_findings(
    path: Path,
    raw_doc: dict[str, Any] | None,
    read_error: str | None,
    *,
    repository: str,
    pr_number: int,
    records: list[_RunRecord],
    runtimes: Mapping[str, str],
) -> None:
    if raw_doc is None:
        raise ValueError(f"{path}: agy 候補一覧を読めません: {read_error}")
    try:
        doc = findings.validate_document(raw_doc)
    except Exception as error:
        raise ValueError(f"{path}: agy 候補一覧の形式が不正です: {error}") from error
    if doc.get("kind") != "candidates" or doc.get("schema") != findings.PROVENANCE_SCHEMA_ID:
        raise ValueError(f"{path}: agy 候補一覧の kind または schema が不正です")
    if doc.get("source") != "reviewer":
        raise ValueError(f"{path}: agy 候補一覧の source が reviewer ではありません")
    pr = cast(dict[str, Any], doc["pr"])
    if not _same_repository(str(pr["repository"]), repository) or pr["number"] != pr_number:
        raise ValueError(f"{path}: 対象の PR（{repository} #{pr_number}）と一致しません")
    reviewer = cast(dict[str, Any], doc["reviewer"])
    provenance = cast(dict[str, Any], reviewer["provenance"])
    model = _known_str(reviewer.get("model"))
    if model is None:
        raise ValueError(f"{path}: agy 成果に有効な reviewer.model がありません")
    if reviewer.get("runtime") != "agy":
        raise ValueError(f"{path}: agy 成果の reviewer.runtime が agy ではありません")
    agent_id = _known_str(provenance.get("agent_id"))
    if agent_id is None:
        raise ValueError(f"{path}: agy 成果に有効な agent_id がありません")
    if agent_id in runtimes and runtimes[agent_id] != "agy":
        raise ValueError(f"{path}: 設定上の担当 {agent_id!r} は agy ではありません")
    session_id = _known_str(provenance.get("session_id"))
    if session_id is None:
        raise ValueError(f"{path}: agy 成果に有効な session_id がありません")
    if _extract_binding(provenance) is None:
        raise ValueError(f"{path}: agy 成果に有効な request binding（run_id/request_id/agent_id/role）がありません")
    review_file = reviewer.get("review_file")
    reviewed_head = str(doc["reviewed_head"])
    if not isinstance(review_file, str) or path.name != f"{Path(review_file).stem}-{reviewed_head[:12]}.json":
        raise ValueError(f"{path}: ファイル名が review_file・reviewed_head と一致しません")

    expected_reviewer = {key: reviewer[key] for key in ("model", "runtime", "provenance")}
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
            return
    raise ValueError(f"{path}: 対応する停止確認済み成功の agy 実行記録・ハッシュ・session の一致がありません")


def _validate_agy_markdown(
    path: Path,
    meta: _MarkdownMeta,
    text: str,
    *,
    records: list[_RunRecord],
    runtimes: Mapping[str, str],
) -> None:
    del text  # meta carries parsed reviewer & Review history outside fences
    if meta.runtime != "agy":
        raise ValueError(f"{path}: agy レビューファイルのランタイム宣言が agy ではありません（{meta.runtime!r}）")
    model = _known_str(meta.model)
    if model is None:
        raise ValueError(f"{path}: agy レビューファイルのモデル名が不足または unknown です")
    digest = _sha256(path)
    for rec in records:
        if rec.outputs is None:
            continue
        if rec.outputs.get("review_file") != path.name:
            continue
        if rec.outputs.get("review_sha256") != digest:
            continue
        if rec.reviewer.get("runtime") != "agy" or rec.reviewer.get("model") != model:
            continue
        if rec.binding is None:
            continue
        agent_id = _known_str(rec.provenance.get("agent_id"))
        session_id = _known_str(rec.provenance.get("session_id"))
        if agent_id is None or session_id is None:
            continue
        if agent_id in runtimes and runtimes[agent_id] != "agy":
            continue
        if not meta.matches_head(str(rec.document["reviewed_head"])):
            continue
        if rec.runner_identity == (model, session_id):
            return
    raise ValueError(f"{path}: 対応する停止確認済み成功の agy 実行記録・ハッシュ・Review history の一致がありません")


def validate_saved_sources(
    review_dir: Path,
    *,
    repository: str,
    pr_number: int,
    runtimes: Mapping[str, str] | None = None,
) -> None:
    """レビューディレクトリ内の全 HEAD の保存済み agy 成果（JSON・Markdown）を実行記録・runner 観測と照合する。"""
    if review_dir.is_symlink():
        raise ValueError(f"{review_dir}: symlink のレビューディレクトリは許可されません")
    if not review_dir.exists():
        return
    if not review_dir.is_dir():
        raise ValueError(f"{review_dir}: レビューディレクトリがディレクトリではありません")

    runtimes_map = dict(runtimes or {})
    records = _load_run_records(review_dir, repository=repository, pr_number=pr_number, runtimes=runtimes_map)
    agy_records = [rec for rec in records if rec.is_agy]

    md_dir_entries = [entry for entry in sorted(review_dir.iterdir()) if entry.suffix == ".md"]
    md_files: list[tuple[Path, _MarkdownMeta, str]] = []
    for md_path in md_dir_entries:
        _require_regular_no_symlink(md_path, parent=review_dir)
        text = md_path.read_text(encoding="utf-8")
        md_files.append((md_path, _parse_markdown_meta(text), text))

    findings_dir = review_dir / "findings"
    if findings_dir.is_symlink():
        raise ValueError(f"{findings_dir}: symlink の findings ディレクトリは許可されません")
    findings_entries: list[tuple[Path, dict[str, Any] | None, str | None]] = []
    if findings_dir.exists():
        if not findings_dir.is_dir():
            raise ValueError(f"{findings_dir}: findings がディレクトリではありません")
        for f_path in sorted(findings_dir.iterdir()):
            if f_path.suffix != ".json":
                continue
            _require_regular_no_symlink(f_path, parent=findings_dir)
            raw_doc, read_error = _json_object(f_path)
            findings_entries.append((f_path, raw_doc, read_error))

    md_by_name = {md_path.name: (md_path, meta) for md_path, meta, _ in md_files}
    agy_md_names: set[str] = {
        md_path.name
        for md_path, meta, _ in md_files
        if meta.runtime == "agy" or any(_md_matches_agy_record(md_path, meta, rec) for rec in agy_records)
    }
    for rec in agy_records:
        if rec.outputs is not None:
            name = rec.outputs.get("review_file")
            if isinstance(name, str) and name and name not in md_by_name:
                agy_md_names.add(name)

    agy_findings_paths: set[Path] = set()
    agy_findings: list[tuple[Path, dict[str, Any] | None, str | None]] = []
    while True:
        added = False
        for f_path, raw_doc, read_error in findings_entries:
            if f_path in agy_findings_paths:
                continue
            if not _findings_is_agy(
                f_path, raw_doc, agy_records=agy_records, agy_md_names=agy_md_names, runtimes=runtimes_map
            ):
                continue
            agy_findings_paths.add(f_path)
            agy_findings.append((f_path, raw_doc, read_error))
            added = True
            reviewer = _as_dict(raw_doc.get("reviewer")) if raw_doc is not None else None
            review_name = reviewer.get("review_file") if reviewer is not None else None
            if isinstance(review_name, str) and review_name:
                md_entry = md_by_name.get(review_name)
                if md_entry is None or _known_str(md_entry[1].runtime) is None or md_entry[1].runtime == "agy":
                    agy_md_names.add(review_name)
        if not added:
            break

    for f_path, raw_doc, read_error in sorted(agy_findings, key=lambda item: item[0]):
        _validate_agy_findings(
            f_path,
            raw_doc,
            read_error,
            repository=repository,
            pr_number=pr_number,
            records=records,
            runtimes=runtimes_map,
        )

    for md_path, meta, text in md_files:
        if md_path.name in agy_md_names:
            _validate_agy_markdown(md_path, meta, text, records=records, runtimes=runtimes_map)


# --- 固定した run の batch と保存成果の対応（pr-review-fix-loop） ---------------------------------------------------


def _cycle_documents(run_dir: Path) -> list[dict[str, Any]]:
    """cycle-<n>.json を 1 から順に読む。読めない記録が出たら、そこまでを返す（内容の破損は検知しない）。"""
    documents: list[dict[str, Any]] = []
    number = 1
    while True:
        path = run_dir / f"cycle-{number}.json"
        if not path.exists():
            return documents
        document, error = _json_object(path)
        if document is None or error is not None:
            return documents
        documents.append(document)
        number += 1


def _part_batch_ids(part: Mapping[str, Any]) -> set[str]:
    """レビューの記録（1 回目・再実行）が持つ runner の run ID。起動前の予約と実行後の batch の両方。"""
    ids: set[str] = set()
    reserved = part.get("reserved_run_id")
    if isinstance(reserved, str) and reserved:
        ids.add(reserved)
    batch = _as_dict(part.get("batch"))
    if batch is not None:
        run_id = batch.get("run_id")
        if isinstance(run_id, str) and run_id:
            ids.add(run_id)
    return ids


def _accepted_pairs(part: Mapping[str, Any]) -> set[tuple[str | None, str]]:
    """そのサイクルが受け付けた成果 2 件の SHA-256 の組。"""
    reviewers = part.get("reviewers")
    if not isinstance(reviewers, list):
        return set()
    pairs: set[tuple[str | None, str]] = set()
    for entry in cast(list[Any], reviewers):
        if not isinstance(entry, dict):
            continue
        entry = cast(dict[str, Any], entry)
        if entry.get("verdict") != "accepted":
            continue
        findings_sha256 = _known_str(entry.get("findings_sha256"))
        if findings_sha256 is None:
            continue
        pairs.add((_known_str(entry.get("review_sha256")), findings_sha256))
    return pairs


def pinned_batches(review_dir: Path) -> dict[str, frozenset[tuple[str | None, str]]]:
    """固定した run の batch の run ID ごとに、そのサイクルが受け付けた成果 2 件の SHA-256 の組を返す。

    run ID は、レビュー成果が最初に保存されるより前に cycle 記録へ保存した予約（`reserved_run_id`）と、
    実行後に記録する batch の `run_id` の両方から集める。予約だけで batch の記録が無い run の成果も、
    その run のものとして区別できる（受け付けの組は空なので、未照合として止まる）。固定の印の無い旧 run は
    含めない。読めない記録は読み飛ばし、その先のサイクルも読まない。
    """
    batches: dict[str, set[tuple[str | None, str]]] = {}
    folder = review_dir / "loop"
    if folder.is_symlink() or not folder.is_dir():
        return {}
    for run_dir in sorted(folder.iterdir()):
        if run_dir.is_symlink() or not run_dir.is_dir():
            continue
        run, error = _json_object(run_dir / "run.json")
        if run is None or error is not None or run.get("pinned_review_tools") is not True:
            continue
        for cycle in _cycle_documents(run_dir):
            review = _as_dict(cycle.get("review"))
            if review is None:
                continue
            accepted = _accepted_pairs(review)
            parts = [review, _as_dict(review.get("rerun"))]
            for part in parts:
                if part is None:
                    continue
                for run_id in _part_batch_ids(part):
                    batches.setdefault(run_id, set()).update(accepted)
    return {run_id: frozenset(pairs) for run_id, pairs in batches.items()}


def pinned_acceptance(
    batches: Mapping[str, frozenset[tuple[str | None, str]]],
    batch_run_id: object,
    *,
    review_sha256: str,
    findings_sha256: str,
) -> bool | None:
    """成果を残した batch が固定した run のものなら、その run のサイクル記録が受け付けた成果かを返す。

    対応する batch が無い成果（固定の印の無い旧 run を含む）は None（従来の照合だけを行う）。固定した run の
    batch の成果は、そのサイクルで `accepted` になり、成果 2 件の SHA-256 が一致するものだけを受け付ける。
    """
    if not isinstance(batch_run_id, str) or not batch_run_id:
        return None
    accepted = batches.get(batch_run_id)
    if accepted is None:
        return None
    return any(
        saved_findings == findings_sha256 and saved_review in (None, review_sha256)
        for saved_review, saved_findings in accepted
    )


def _saved_review_markdown(review_dir: Path, review_name: object) -> Path | None:
    """候補一覧の review_file から、レビュー直下の通常の Markdown だけを返す。"""
    if not isinstance(review_name, str) or not review_name.endswith(".md"):
        return None
    if "/" in review_name or "\\" in review_name:
        return None
    review = review_dir / review_name
    if review.is_symlink() or not review.is_file():
        return None
    if review.resolve().parent != review_dir.resolve():
        return None
    return review


def _load_run_outputs(review_dir: Path) -> list[_RunRecord]:
    """runs/*.json から outputs を持つ検証済み実行記録を読む（生成元の照合の補助用）。"""
    runs_dir = review_dir / "runs"
    if runs_dir.is_symlink() or not runs_dir.is_dir():
        return []
    runs_resolved = runs_dir.resolve()
    records: list[_RunRecord] = []
    for path in sorted(runs_dir.iterdir()):
        if path.suffix != ".json" or path.is_symlink() or path.resolve().parent != runs_resolved:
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
        outputs = _as_dict(doc.get("outputs"))
        if outputs is None:
            continue
        reviewer = cast(dict[str, Any], doc["reviewer"])
        provenance = cast(dict[str, Any], reviewer["provenance"])
        records.append(
            _RunRecord(
                path=path,
                document=doc,
                reviewer=reviewer,
                provenance=provenance,
                outputs=outputs,
                binding=_extract_binding(provenance),
                runner_identity=None,
                is_agy=False,
            )
        )
    return records


def _same_review_generation(
    markdown: str,
    document: Mapping[str, Any],
    *,
    review_path: Path | None = None,
    records: Sequence[_RunRecord] = (),
) -> bool:
    """レビュー本文と候補一覧が同じ世代・実行に対応するか。

    判定できない場合や矛盾がある場合は保全側に倒して True（pinned_acceptance へ進む）を返す。
    1. helper が生成した ``<!-- pr-review:execution -->`` がある現行形式では、手書きの Review history 行だけで
       別世代と判定せず、実行情報の reviewed_head・provenance・timing を使う。
    2. 実行情報が無く、同じ本文の SHA-256 を持つ ``runs/*.json`` がある場合はその記録を参照する。
    3. どちらも無い旧形式・既存 fixture では、最後の Review history 行の HEAD との一致を見る。
    """
    blocks, has_invalid = findings.parse_execution_blocks(markdown)
    if has_invalid or len(blocks) > 1:
        return True

    doc_head = document.get("reviewed_head")
    doc_reviewer = _as_dict(document.get("reviewer"))
    doc_prov = _as_dict(doc_reviewer.get("provenance")) if doc_reviewer else None
    doc_review_file = doc_reviewer.get("review_file") if doc_reviewer else None
    doc_run_id = _known_str(doc_prov.get("run_id")) if doc_prov else None
    doc_req_id = _known_str(doc_prov.get("request_id")) if doc_prov else None

    def review_digest() -> str | None:
        if review_path is None:
            return None
        try:
            return _sha256(review_path)
        except OSError:
            return None

    if len(blocks) == 1:
        execution = blocks[0]
        exec_head = execution.get("reviewed_head")
        exec_reviewer = _as_dict(execution.get("reviewer"))
        exec_prov = _as_dict(exec_reviewer.get("provenance")) if exec_reviewer else None
        exec_timing = _as_dict(execution.get("timing"))
        if (
            not isinstance(exec_head, str)
            or _FULL_HEAD.fullmatch(exec_head) is None
            or exec_reviewer is None
            or exec_prov is None
            or exec_timing is None
            or exec_reviewer.get("review_file") != doc_review_file
            or any(
                not isinstance(exec_prov.get(key), str) or not str(exec_prov.get(key)).strip() for key in BINDING_KEYS
            )
        ):
            return True
        if not isinstance(doc_head, str) or exec_head == doc_head:
            return True
        exec_run_id = _known_str(exec_prov.get("run_id"))
        exec_req_id = _known_str(exec_prov.get("request_id"))
        if doc_run_id is not None and exec_run_id == doc_run_id:
            return True
        if doc_req_id is not None and exec_req_id == doc_req_id:
            return True
        if review_path is not None and records:
            digest = review_digest()
            if digest is None:
                return True
            for rec in records:
                if (
                    rec.outputs is not None
                    and rec.outputs.get("review_file") == review_path.name
                    and rec.outputs.get("review_sha256") == digest
                ):
                    if rec.document.get("reviewed_head") == doc_head or (
                        doc_run_id is not None and _known_str(rec.provenance.get("run_id")) == doc_run_id
                    ):
                        return True
        return False

    if review_path is not None and records:
        digest = review_digest()
        if digest is None:
            return True
        for rec in records:
            if (
                rec.outputs is not None
                and rec.outputs.get("review_file") == review_path.name
                and rec.outputs.get("review_sha256") == digest
            ):
                rec_head = rec.document.get("reviewed_head")
                if rec_head == doc_head or (
                    doc_run_id is not None and _known_str(rec.provenance.get("run_id")) == doc_run_id
                ):
                    return True
                if isinstance(rec_head, str) and rec_head != doc_head:
                    return False

    heads = _parse_markdown_meta(markdown).history_heads
    if not isinstance(doc_head, str) or not heads:
        return True
    history_head = heads[-1]
    if len(history_head) < 12 or len(doc_head) < 12:
        return True
    return doc_head.startswith(history_head) or history_head.startswith(doc_head)


def rejected_pinned_artifact(review_dir: Path) -> Path | None:
    """固定した run が残した保存成果のうち、その run のサイクル記録で受け付けられていないものを探す。

    計画担当は review ディレクトリ直下のレビュー本文をすべて読むので、現在の HEAD 以外の成果も
    収集の前に止める。ただし、計画が読む本文と対応する世代の候補一覧だけを調べる（更新で本文が
    新しい HEAD に置き換わった古い候補一覧は履歴で、計画の入力ではない）。固定の印の無い旧 run は見ない。
    """
    folder = review_dir / "findings"
    if folder.is_symlink() or not folder.is_dir():
        return None
    batches = pinned_batches(review_dir)
    records = _load_run_outputs(review_dir)
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.resolve():
            continue
        document, error = _json_object(path)
        if document is None or error is not None:
            continue
        reviewer = _as_dict(document.get("reviewer"))
        if reviewer is None:
            continue
        review = _saved_review_markdown(review_dir, reviewer.get("review_file"))
        if review is None:
            continue
        provenance = _as_dict(reviewer.get("provenance"))
        if provenance is None:
            continue
        try:
            markdown = review.read_text(encoding="utf-8")
        except OSError:
            continue
        if not _same_review_generation(markdown, document, review_path=review, records=records):
            continue
        try:
            review_sha256 = _sha256(review)
            findings_sha256 = _sha256(path)
        except OSError:
            continue
        if (
            pinned_acceptance(
                batches, provenance.get("run_id"), review_sha256=review_sha256, findings_sha256=findings_sha256
            )
            is False
        ):
            return path
    return None


def validate_pinned_sources(review_dir: Path) -> None:
    """固定した run の未受け付けの保存成果があれば止める（計画・確認の入口から呼ぶ）。"""
    rejected = rejected_pinned_artifact(review_dir)
    if rejected is not None:
        raise ValueError(
            f"{rejected}: 固定した run の保存済み成果が、その run のサイクル記録で受け付けられていない"
            "（pr-review-fix-loop で同じ担当を再実行して置き換えるか、新しい run でレビュー起動前に "
            f"archive-rejected --run <run_dir> --findings {rejected} で本文を保全する）"
        )
