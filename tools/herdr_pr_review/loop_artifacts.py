"""PR 修正ループの成果物・入力・Spec のハッシュ検証と安全な保存。"""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TypeVar, cast, get_args, get_origin

from pydantic import BaseModel, ValidationError, field_validator

from tools.herdr_pr_review.loop_models import (
    EffectiveLoopSettings,
    LoopContext,
    LoopError,
    LoopPlan,
    ReviewFinding,
    ReviewManifest,
    ReviewReceipt,
    ReviewStatus,
    compute_manifest_sha256,
    one_line_detail,
    validate_plan,
)
from tools.herdr_pr_review.models import StrictModel

_ModelT = TypeVar("_ModelT", bound=StrictModel)


class ArtifactError(LoopError):
    """ループ成果物のパス、形式、ハッシュ、または内容が不正。"""

    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


class ArtifactReference(StrictModel):
    """ルート相対成果物パスと、保存時の内容 SHA-256。"""

    path: Path
    sha256: str

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: Path) -> Path:
        _require_relative_path(value)
        return value

    @field_validator("sha256")
    @classmethod
    def _check_hash(cls, value: str) -> str:
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("sha256 must be a lowercase SHA-256 digest")
        return value


def _require_relative_path(path: Path) -> None:
    if path.is_absolute() or not path.parts or any(part in {".", ".."} for part in path.parts):
        raise ValueError("path must be relative and cannot traverse outside the artifact root")


def sha256_file(path: Path) -> str:
    """既存ファイルの内容を SHA-256 で識別する。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_review_manifest(
    *,
    context: LoopContext,
    status: ReviewStatus,
    reviews: tuple[ReviewReceipt, ...],
    findings: tuple[ReviewFinding, ...],
    failure_detail: str = "",
) -> ReviewManifest:
    """レビュー入力一覧と元分類をまとめ、決定的な manifest hash を付ける。

    ``failure_detail`` は失敗時の診断用で、入力一覧の同一性を表す hash には含めない。
    """
    digest = compute_manifest_sha256(context, status, reviews, findings)
    return ReviewManifest(
        context=context,
        status=status,
        manifest_sha256=digest,
        reviews=reviews,
        findings=findings,
        failure_detail=one_line_detail(failure_detail),
    )


def _root_path(root: Path) -> Path:
    try:
        resolved = root.resolve(strict=True)
    except OSError as error:
        raise ArtifactError(root, "artifact root does not exist or cannot be read") from error
    if not resolved.is_dir():
        raise ArtifactError(root, "artifact root is not a directory")
    return resolved


def _git_read(root: Path, *args: str) -> str:
    environment = os.environ.copy()
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CEILING_DIRECTORIES",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
    ):
        environment.pop(name, None)
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
            env=environment,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise ArtifactError(root, "could not verify the canonical parent Git checkout") from error
    return completed.stdout.strip()


def _is_parent_origin(origin: str) -> bool:
    value = origin.strip().lower()
    if value.startswith("git@github.com:"):
        repository = value.removeprefix("git@github.com:")
    elif value.startswith(("https://github.com/", "http://github.com/", "ssh://git@github.com/")):
        repository = value.rsplit("github.com/", maxsplit=1)[-1]
    else:
        return False
    return repository.removesuffix(".git").rstrip("/") == "usaturn/maatlog-poc"


def _source_primary_worktree() -> Path:
    """Resolve the primary worktree sharing this module's Git common directory."""
    try:
        source_file = Path(__file__).resolve(strict=True)
    except OSError as error:
        raise ArtifactError(Path(__file__), "module source is not available in a Git checkout") from error
    source_root = Path(_git_read(source_file.parent, "rev-parse", "--show-toplevel")).resolve()
    common_dir = Path(_git_read(source_root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    records = _git_read(source_root, "worktree", "list", "--porcelain").split("\n\n")
    entries = [record.splitlines() for record in records if record.strip()]
    source_entry = next(
        (entry for entry in entries if f"worktree {source_root}" in entry),
        None,
    )
    primary_entry = next(
        (
            entry
            for entry in entries
            if any(line.startswith("worktree ") for line in entry)
            and not any(line.startswith("gitdir ") for line in entry)
        ),
        None,
    )
    if source_entry is None or primary_entry is None:
        raise ArtifactError(source_file, "module source is not in a registered Git worktree")
    primary_line = next(line for line in primary_entry if line.startswith("worktree "))
    primary_root = Path(primary_line.removeprefix("worktree ")).resolve()
    if not (primary_root / ".git").is_dir() or (primary_root / ".git").is_symlink():
        raise ArtifactError(source_file, "module source's primary Git worktree is unavailable")
    if (primary_root / ".git").resolve() != common_dir:
        raise ArtifactError(source_file, "module source's primary worktree does not match its Git common directory")
    return primary_root


def _require_canonical_parent_root(root: Path) -> Path:
    """Require the primary, non-linked checkout for the parent repository."""
    base = _root_path(root)
    top_level = Path(_git_read(base, "rev-parse", "--show-toplevel")).resolve()
    git_dir = Path(_git_read(base, "rev-parse", "--absolute-git-dir")).resolve()
    common_dir = Path(_git_read(base, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    if top_level != base:
        raise ArtifactError(root, "artifact root must be the canonical parent repository root")
    if git_dir != common_dir or not (base / ".git").is_dir() or (base / ".git").is_symlink():
        raise ArtifactError(root, "artifact root must be the parent main checkout, not a linked worktree")
    if git_dir != (base / ".git").resolve():
        raise ArtifactError(root, "artifact root is not the canonical parent main checkout")

    records = _git_read(base, "worktree", "list", "--porcelain").split("\n\n")
    primary_entry = next(
        (record.splitlines() for record in records if f"worktree {base}" in record.splitlines()),
        None,
    )
    if primary_entry is None or any(line.startswith("gitdir ") for line in primary_entry):
        raise ArtifactError(root, "artifact root is not the parent main worktree")
    origin = _git_read(base, "config", "--local", "--get", "remote.origin.url")
    if not _is_parent_origin(origin):
        raise ArtifactError(root, "artifact root origin is not usaturn/maatlog-poc")
    if base != _source_primary_worktree():
        raise ArtifactError(root, "artifact root does not match this module source's canonical checkout")
    return base


def _model_types(annotation: object) -> tuple[type[BaseModel], ...]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return (annotation,)
    return tuple(model for argument in get_args(annotation) for model in _model_types(argument))


def _require_explicit_schema_versions(
    payload: object,
    model_type: type[BaseModel],
    *,
    path: Path,
    location: str = "$",
) -> None:
    if not isinstance(payload, dict):
        return
    mapping = cast(dict[str, object], payload)
    if "schema_version" in model_type.model_fields and "schema_version" not in mapping:
        raise ArtifactError(path, f"{location} is missing required schema_version")
    for field_name, field_info in model_type.model_fields.items():
        if field_name not in mapping:
            continue
        value: object = mapping[field_name]
        nested_models = _model_types(field_info.annotation)
        if not nested_models:
            continue
        children: tuple[tuple[object, str], ...]
        if get_origin(field_info.annotation) in (list, tuple, set, frozenset):
            if not isinstance(value, (list, tuple)):
                continue
            elements = cast(list[object] | tuple[object, ...], value)
            children = tuple((item, f"{location}.{field_name}[{index}]") for index, item in enumerate(elements))
        else:
            children = ((value, f"{location}.{field_name}"),)
        for child, child_location in children:
            for nested_model in nested_models:
                _require_explicit_schema_versions(child, nested_model, path=path, location=child_location)


def _safe_path(root: Path, relative: Path, *, create_parent: bool = False) -> Path:
    _require_relative_path(relative)
    base = _root_path(root)
    current = base
    for part in relative.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise ArtifactError(relative, "symlink in artifact path is not allowed")
        if current.exists():
            if not current.is_dir():
                raise ArtifactError(relative, "an artifact path component is not a directory")
        elif create_parent:
            current.mkdir()
        else:
            raise ArtifactError(relative, "artifact path is missing")
    destination = current / relative.parts[-1]
    if destination.is_symlink():
        raise ArtifactError(relative, "symlink artifact path is not allowed")
    try:
        destination.parent.resolve(strict=True).relative_to(base)
    except (OSError, ValueError) as error:
        raise ArtifactError(relative, "artifact path escapes its root") from error
    return destination


def _read_verified(path: Path, *, root: Path, expected_sha256: str) -> bytes:
    destination = _safe_path(root, path)
    try:
        if not destination.is_file():
            raise ArtifactError(path, "artifact is missing or is not a regular file")
        contents = destination.read_bytes()
    except ArtifactError:
        raise
    except OSError as error:
        raise ArtifactError(path, "artifact is missing or cannot be read") from error
    actual_sha256 = hashlib.sha256(contents).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ArtifactError(path, "artifact content hash does not match")
    return contents


def validate_manifest_inputs(manifest: ReviewManifest, *, root: Path) -> tuple[Path, ...]:
    """全レビュー入力が存在し、symlink を経由せず記録済み hash と一致することを検証する。"""
    if manifest.status is not ReviewStatus.COMPLETED:
        raise ArtifactError(Path("."), "review manifest is not completed")
    verified: list[Path] = []
    for review in manifest.reviews:
        _read_verified(review.path, root=root, expected_sha256=review.sha256)
        verified.append(_safe_path(root, review.path))
    if not verified:
        raise ArtifactError(Path("."), "review manifest has no input files")
    return tuple(verified)


def _require_spec_path(path: Path) -> None:
    try:
        _require_relative_path(path)
    except ValueError as error:
        raise ArtifactError(path, str(error)) from error
    if len(path.parts) < 3 or path.parts[:2] != ("docs_draft", "superpowers"):
        raise ArtifactError(path, "Spec path must be under docs_draft/superpowers")


def render_plan_spec(plan: LoopPlan) -> str:
    """計画メタデータ・分類・方針・検証を一意な Markdown/JSON として描画する。"""
    payload = {
        "schema_version": plan.schema_version,
        "context": plan.context.model_dump(mode="json"),
        "status": plan.status.value,
        "manifest_sha256": plan.manifest_sha256,
        "reviewed_review_ids": list(plan.reviewed_review_ids),
        "policy": {
            "hold_action": plan.fixed_policy,
            "source": plan.policy_source.value,
        },
        "spec_path": plan.spec_path.as_posix(),
        "cleanup": {
            "status": plan.cleanup_status.value,
            "detail": plan.cleanup_detail,
        },
        "findings": [finding.model_dump(mode="json") for finding in plan.findings],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)
    return f"# PR 修正計画\n\n```json\n{encoded}\n```\n"


def save_plan_spec(plan: LoopPlan, path: Path, *, root: Path) -> ArtifactReference:
    """唯一の計画 renderer の出力を、指定ディレクトリ内へ安全に保存する。"""
    _require_spec_path(path)
    if path != plan.spec_path:
        raise ArtifactError(path, "Spec path does not match the plan")
    artifact_root = _require_canonical_parent_root(root)
    destination = _safe_path(artifact_root, path, create_parent=True)
    contents = render_plan_spec(plan).encode("utf-8")
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        if destination.is_symlink():
            raise ArtifactError(path, "symlink artifact path is not allowed")
        os.replace(temporary, destination)
        temporary = None
        directory_fd = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except ArtifactError:
        raise
    except OSError as error:
        raise ArtifactError(path, "Spec could not be saved") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return ArtifactReference(path=path, sha256=hashlib.sha256(contents).hexdigest())


def _validate_plan_spec_at_root(
    path: Path,
    expected_sha256: str,
    *,
    plan: LoopPlan,
    artifact_root: Path,
) -> ArtifactReference:
    _require_spec_path(path)
    if path != plan.spec_path:
        raise ArtifactError(path, "Spec path does not match the plan")
    contents = _read_verified(path, root=artifact_root, expected_sha256=expected_sha256)
    if contents != render_plan_spec(plan).encode("utf-8"):
        raise ArtifactError(path, "Spec content does not match canonical plan rendering")
    return ArtifactReference(path=path, sha256=expected_sha256)


def validate_plan_spec(
    path: Path,
    expected_sha256: str,
    *,
    plan: LoopPlan,
    root: Path,
) -> ArtifactReference:
    """path/hash に加え、Spec 全文が canonical renderer の出力と一致することを検証する。"""
    artifact_root = _require_canonical_parent_root(root)
    return _validate_plan_spec_at_root(path, expected_sha256, plan=plan, artifact_root=artifact_root)


# Existing callers retain the general validator name; both names use the same implementation.
validate_spec = validate_plan_spec


def save_result(result: StrictModel, path: Path, *, root: Path) -> ArtifactReference:
    """型検証済み結果を一時ファイルから replace し、保存内容への参照を返す。"""
    destination = _safe_path(root, path, create_parent=True)
    try:
        contents = result.model_dump_json(indent=2).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ArtifactError(path, "result cannot be serialized") from error
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        if destination.is_symlink():
            raise ArtifactError(path, "symlink artifact path is not allowed")
        os.replace(temporary, destination)
        temporary = None
        directory_fd = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except ArtifactError:
        raise
    except OSError as error:
        raise ArtifactError(path, "result could not be saved") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return ArtifactReference(path=path, sha256=hashlib.sha256(contents).hexdigest())


def load_result(
    reference: ArtifactReference,
    *,
    root: Path,
    model_type: type[_ModelT],
    expected_context: LoopContext | None = None,
) -> _ModelT:
    """参照先の hash を検証してから JSON を型検証し、必要なら run/head も照合する。"""
    contents = _read_verified(reference.path, root=root, expected_sha256=reference.sha256)
    try:
        payload = json.loads(contents)
    except ValueError as error:
        raise ArtifactError(reference.path, "result JSON is invalid") from error
    _require_explicit_schema_versions(payload, model_type, path=reference.path)
    try:
        result = model_type.model_validate(payload)
    except (ValidationError, ValueError, TypeError) as error:
        raise ArtifactError(reference.path, "result JSON is invalid") from error
    if expected_context is not None:
        result_context = getattr(result, "context", None)
        if result_context != expected_context:
            raise ArtifactError(reference.path, "result context does not match requested run and head")
    return result


def validate_plan_artifacts(
    plan: LoopPlan,
    *,
    context: LoopContext,
    settings: EffectiveLoopSettings,
    manifest: ReviewManifest,
    root: Path,
) -> LoopPlan:
    """計画の意味を検証した後、レビュー入力と Spec の実ファイル hash を確認する。"""
    artifact_root = _require_canonical_parent_root(root)
    checked = validate_plan(plan, context=context, settings=settings, manifest=manifest)
    validate_manifest_inputs(manifest, root=artifact_root)
    _validate_plan_spec_at_root(
        plan.spec_path,
        plan.spec_sha256,
        plan=plan,
        artifact_root=artifact_root,
    )
    return checked
