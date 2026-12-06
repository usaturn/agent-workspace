"""Jev のふるいの比較記録の保存と読み出し（通信しない）。

公開名とシグネチャの説明は ``screening-records.rst`` にある。
"""

import contextlib
import enum
import hashlib
import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from tools.review_triage.screening import PhaseTime, Prediction, ResultRecord
from tools.workspace.errors import WorkspaceError
from tools.workspace.git import main_worktree, reject_git_location_overrides

SHADOW_RECORD_VERSION = 1
RECORDS_DIRNAME = "jev-screening-records"


class _Model(BaseModel):
    """未知フィールド・NaN・inf を拒否し、生成後は変更できない（``screening.py`` と同じ設定）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class FixCheckRef(_Model):
    """実際の判定（保存された fix-check.json）への参照。判定の内容は写さない。"""

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_candidate_id: str = Field(min_length=1)


class ShadowRecord(_Model):
    record_version: StrictInt = Field(
        default=SHADOW_RECORD_VERSION, ge=SHADOW_RECORD_VERSION, le=SHADOW_RECORD_VERSION
    )
    record: ResultRecord
    fix_check: FixCheckRef
    predicted_skip: Prediction | None
    save_time: PhaseTime


class WriteStatus(enum.StrEnum):
    SAVED = "saved"
    EXISTS = "exists"
    FAILED = "failed"


class WriteResult(_Model):
    status: WriteStatus
    path: str | None = None
    reason: str | None = None


def default_records_dir() -> Path:
    """既定の保存先。cwd ではなく、このファイルが属するリポジトリの main worktree の下に決める。"""
    reject_git_location_overrides()
    return main_worktree(Path(__file__).resolve().parent) / "tmp" / "agents" / RECORDS_DIRNAME


def record_key(record: ShadowRecord) -> tuple[str, str, str, int, str]:
    """重複を決めるキー。候補 ID と版は ``record.definition`` の値を使う（元の候補 ID は使わない）。"""
    result = record.record
    return (
        result.run_id,
        result.case_id,
        result.definition.candidate_id,
        result.definition.candidate_version,
        result.case_sha256,
    )


def _file_name(record: ShadowRecord) -> str:
    text = json.dumps(list(record_key(record)), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest() + ".json"


def write_record(record: ShadowRecord, *, directory: Path | None = None) -> WriteResult:
    """記録を 1 ファイルとして保存する。同じキーがあれば何も変えず ``exists`` を返す。

    保存先のファイル操作の失敗は例外にせず ``failed`` と理由で返す。
    """
    data = record.model_dump_json().encode("utf-8")
    name = _file_name(record)
    target: Path | None = None
    try:
        base = default_records_dir() if directory is None else directory
        target = base / name
        base.mkdir(parents=True, exist_ok=True)
        if target.exists():
            return WriteResult(status=WriteStatus.EXISTS, path=str(target))
        fd, temp = tempfile.mkstemp(dir=base, prefix=name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            try:
                os.link(temp, target)
            except FileExistsError:
                return WriteResult(status=WriteStatus.EXISTS, path=str(target))
        finally:
            with contextlib.suppress(OSError):
                os.unlink(temp)
        return WriteResult(status=WriteStatus.SAVED, path=str(target))
    except (OSError, WorkspaceError, ValueError) as error:
        return WriteResult(
            status=WriteStatus.FAILED,
            path=None if target is None else str(target),
            reason=f"{type(error).__name__}: {error}",
        )


def read_shadow_records(directory: Path | None = None) -> list[ShadowRecord]:
    """保存先の記録をファイル名順に読み、同じキーは最初の 1 件だけを残す。読み取りの誤りは例外にする。"""
    base = default_records_dir() if directory is None else directory
    if not base.is_dir():
        return []
    seen: set[tuple[str, str, str, int, str]] = set()
    records: list[ShadowRecord] = []
    for path in sorted(base.glob("*.json")):
        record = ShadowRecord.model_validate_json(path.read_bytes())
        key = record_key(record)
        if key in seen:
            continue
        seen.add(key)
        records.append(record)
    return records
