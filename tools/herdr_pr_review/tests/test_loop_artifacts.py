import hashlib
import json
import subprocess
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review import loop_artifacts
from tools.herdr_pr_review.loop_artifacts import (
    ArtifactError,
    ArtifactReference,
    build_review_manifest,
    load_result,
    save_plan_spec,
    save_result,
    validate_manifest_inputs,
    validate_plan_artifacts,
    validate_spec,
)
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    EffectiveLoopSettings,
    ExecutionStatus,
    ImplementationResult,
    LoopContext,
    LoopPhase,
    LoopPlan,
    PlanFinding,
    PlanStatus,
    ReviewFinding,
    ReviewManifest,
    ReviewReceipt,
    ReviewStatus,
    SettingProvenance,
    VerificationResult,
)
from tools.herdr_pr_review.models import Repository, StrictModel

HEAD = "a" * 40
PARENT_ORIGIN = "https://github.com/usaturn/maatlog-poc.git"


def _git(root: Path, *args: str) -> str:
    completed = subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)
    return completed.stdout.strip()


def _canonical_parent_repo(tmp_path: Path, name: str = "parent") -> Path:
    root = tmp_path / name
    root.mkdir()
    _git(root, "init", "--quiet")
    _git(root, "remote", "add", "origin", PARENT_ORIGIN)
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    (root / "README.md").write_text("fixture\n", encoding="utf-8")
    _git(root, "add", "README.md")
    _git(root, "commit", "--quiet", "-m", "fixture")
    return root


def _source_bound_parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = _canonical_parent_repo(tmp_path)
    source = tmp_path / "feature-source"
    _git(root, "worktree", "add", "--quiet", "-b", "feature-source", str(source))
    module_path = source / "tools/herdr_pr_review/loop_artifacts.py"
    module_path.parent.mkdir(parents=True)
    module_path.write_text("# isolated module source anchor\n", encoding="utf-8")
    monkeypatch.setattr(loop_artifacts, "__file__", str(module_path))
    return root


def _context(phase: LoopPhase = LoopPhase.REVIEW, *, run_id: str = "run-1", head: str = HEAD) -> LoopContext:
    return LoopContext(
        run_id=run_id,
        round_number=1,
        phase=phase,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=head,
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(root: Path, *, findings: tuple[ReviewFinding, ...] | None = None) -> ReviewManifest:
    review_path = root / "reviews/review-1.md"
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text("review content", encoding="utf-8")
    context = _context()
    receipt = ReviewReceipt(
        review_id="review-1",
        slot_id="reviewer-1",
        model_id="model-a",
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=context,
        path=Path("reviews/review-1.md"),
        sha256=_digest(review_path),
    )
    if findings is None:
        findings = (
            ReviewFinding(
                id="R-1",
                content="Fix the bug",
                source="review-1",
            ),
        )
    return build_review_manifest(
        context=context,
        status=ReviewStatus.COMPLETED,
        reviews=(receipt,),
        findings=findings,
    )


def _plan(root: Path, manifest: ReviewManifest, *, context: LoopContext | None = None) -> LoopPlan:
    spec_path = Path("docs_draft/superpowers/plan.md")
    plan = LoopPlan(
        context=context or _context(LoopPhase.PLAN),
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=tuple(review.review_id for review in manifest.reviews),
        fixed_policy="skip",
        policy_source=SettingProvenance.BUILTIN,
        spec_path=spec_path,
        spec_sha256="0" * 64,
        findings=tuple(
            PlanFinding(
                id=finding.id,
                content=finding.content,
                source=finding.source,
                original_disposition=Disposition.FIX,
                reason="The planner triaged this as a reproducible defect",
                final_disposition=Disposition.FIX,
                decision_reason="The planner selected this fix",
                fix_approach="Fix the reported bug",
                change_targets=("src/module.py",),
                verification="Run focused tests",
                verification_argv=(("uv", "run", "pytest", "tests/test_module.py"),),
            )
            for finding in manifest.findings
        ),
        cleanup_status=CleanupStatus.SUCCEEDED,
    )
    reference = save_plan_spec(plan, spec_path, root=root)
    return plan.model_copy(update={"spec_sha256": reference.sha256})


def test_result_round_trip_binds_path_and_content_hash(tmp_path: Path) -> None:
    result = VerificationResult(
        context=_context(LoopPhase.VERIFY),
        status=ExecutionStatus.COMPLETED,
        checked_head_sha=HEAD,
        commands=("pytest -q",),
        detail="Focused tests passed",
    )
    reference = save_result(result, Path("runs/run-1/verification.json"), root=tmp_path)
    assert reference.path == Path("runs/run-1/verification.json")
    assert reference.sha256 == _digest(tmp_path / reference.path)
    assert load_result(reference, root=tmp_path, model_type=VerificationResult) == result


def test_result_rejects_corrupt_json_and_content_hash_mismatch(tmp_path: Path) -> None:
    result = VerificationResult(
        context=_context(LoopPhase.VERIFY),
        status=ExecutionStatus.COMPLETED,
        checked_head_sha=HEAD,
        commands=(),
        detail="done",
    )
    reference = save_result(result, Path("verification.json"), root=tmp_path)
    result_path = tmp_path / reference.path
    result_path.write_text("not json", encoding="utf-8")
    with pytest.raises(ArtifactError, match="hash"):
        load_result(reference, root=tmp_path, model_type=VerificationResult)
    corrupt_reference = ArtifactReference(path=reference.path, sha256=_digest(result_path))
    with pytest.raises(ArtifactError, match="JSON|valid"):
        load_result(corrupt_reference, root=tmp_path, model_type=VerificationResult)


def test_result_rejects_symlinked_paths_and_path_escape(tmp_path: Path) -> None:
    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    link = tmp_path / "linked.json"
    link.symlink_to(target)
    reference = ArtifactReference(path=Path("linked.json"), sha256=_digest(target))
    with pytest.raises(ArtifactError, match="symlink"):
        load_result(reference, root=tmp_path, model_type=VerificationResult)
    with pytest.raises(ValidationError, match="path"):
        ArtifactReference(path=Path("../outside.json"), sha256="a" * 64)
    result = VerificationResult(
        context=_context(LoopPhase.VERIFY),
        status=ExecutionStatus.COMPLETED,
        checked_head_sha=HEAD,
        commands=(),
        detail="done",
    )
    with pytest.raises(ArtifactError, match="symlink"):
        save_result(result, Path("linked.json"), root=tmp_path)


def test_result_loader_rejects_a_previous_run_or_different_head(tmp_path: Path) -> None:
    implementation_context = _context(LoopPhase.IMPLEMENT, run_id="old-run")
    result = ImplementationResult(
        context=implementation_context,
        start_context=implementation_context,
        status=ExecutionStatus.COMPLETED,
        worktree=Path("/tmp/worktree"),
        adopted_finding_ids=("R-1",),
        commit_sha=HEAD,
        changed_files=("src/module.py",),
        detail="implemented",
    )
    reference = save_result(result, Path("implementation.json"), root=tmp_path)
    with pytest.raises(ArtifactError, match="context"):
        load_result(
            reference,
            root=tmp_path,
            model_type=ImplementationResult,
            expected_context=_context(LoopPhase.IMPLEMENT),
        )
    different_head = _context(LoopPhase.IMPLEMENT, run_id="old-run", head="d" * 40)
    with pytest.raises(ArtifactError, match="context"):
        load_result(
            reference,
            root=tmp_path,
            model_type=ImplementationResult,
            expected_context=different_head,
        )


def test_failed_result_is_preserved_as_failed_on_disk(tmp_path: Path) -> None:
    failed = VerificationResult(
        context=_context(LoopPhase.VERIFY),
        status=ExecutionStatus.FAILED,
        checked_head_sha=HEAD,
        commands=("pytest -q",),
        detail="tests failed",
    )
    reference = save_result(failed, Path("failed.json"), root=tmp_path)
    loaded = load_result(reference, root=tmp_path, model_type=VerificationResult)
    assert loaded.status is ExecutionStatus.FAILED
    assert loaded.detail == "tests failed"


def test_result_loader_requires_explicit_schema_versions_recursively(tmp_path: Path) -> None:
    result = VerificationResult(
        context=_context(LoopPhase.VERIFY),
        status=ExecutionStatus.COMPLETED,
        checked_head_sha=HEAD,
        commands=("uv run pytest -q",),
        detail="passed",
    )
    root_missing = result.model_dump(mode="json")
    root_missing.pop("schema_version")
    context_missing = result.model_dump(mode="json")
    cast(dict[str, object], context_missing["context"]).pop("schema_version")

    manifest = _manifest(tmp_path)
    nested_missing = manifest.model_dump(mode="json")
    receipts = cast(list[object], nested_missing["reviews"])
    receipt = cast(dict[str, object], receipts[0])
    cast(dict[str, object], receipt["context"]).pop("schema_version")

    cases: tuple[tuple[type[StrictModel], dict[str, object]], ...] = (
        (VerificationResult, root_missing),
        (VerificationResult, context_missing),
        (ReviewManifest, nested_missing),
    )
    for index, (model_type, payload) in enumerate(cases):
        path = Path(f"incoming-{index}.json")
        contents = json.dumps(payload).encode("utf-8")
        (tmp_path / path).write_bytes(contents)
        reference = ArtifactReference(path=path, sha256=hashlib.sha256(contents).hexdigest())
        with pytest.raises(ArtifactError, match="schema_version"):
            load_result(reference, root=tmp_path, model_type=model_type)


def test_manifest_input_validation_rejects_missing_or_modified_review(
    tmp_path: Path,
) -> None:
    manifest = _manifest(tmp_path)
    assert validate_manifest_inputs(manifest, root=tmp_path) == (tmp_path / "reviews/review-1.md",)
    (tmp_path / "reviews/review-1.md").write_text("changed review", encoding="utf-8")
    with pytest.raises(ArtifactError, match="hash"):
        validate_manifest_inputs(manifest, root=tmp_path)
    (tmp_path / "reviews/review-1.md").unlink()
    with pytest.raises(ArtifactError, match="missing|read"):
        validate_manifest_inputs(manifest, root=tmp_path)


def test_manifest_input_validation_rejects_symlinked_review(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path)
    review = tmp_path / "reviews/review-1.md"
    review.unlink()
    actual = tmp_path / "elsewhere.md"
    actual.write_text("review content", encoding="utf-8")
    review.symlink_to(actual)
    with pytest.raises(ArtifactError, match="symlink"):
        validate_manifest_inputs(manifest, root=tmp_path)


def test_spec_validation_detects_tampering_and_symlink_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _source_bound_parent(tmp_path, monkeypatch)
    manifest = _manifest(root)
    plan = _plan(root, manifest)
    spec = root / plan.spec_path
    expected = plan.spec_sha256
    assert validate_spec(plan.spec_path, expected, plan=plan, root=root).sha256 == expected
    spec.write_text("modified plan", encoding="utf-8")
    with pytest.raises(ArtifactError, match="hash"):
        validate_spec(plan.spec_path, expected, plan=plan, root=root)
    spec.unlink()
    outside = tmp_path / "outside.md"
    outside.write_text("approved plan", encoding="utf-8")
    spec.symlink_to(outside)
    with pytest.raises(ArtifactError, match="symlink"):
        validate_spec(plan.spec_path, expected, plan=plan, root=root)


def test_plan_artifact_validation_binds_manifest_inputs_and_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _source_bound_parent(tmp_path, monkeypatch)
    manifest = _manifest(root)
    plan = _plan(root, manifest)
    settings = EffectiveLoopSettings(
        max_iterations=3,
        hold_action="skip",
        max_iterations_provenance=SettingProvenance.BUILTIN,
        hold_action_provenance=SettingProvenance.BUILTIN,
    )
    assert (
        validate_plan_artifacts(
            plan,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
            root=root,
        )
        == plan
    )
    with pytest.raises(ArtifactError, match="canonical|Git|git"):
        validate_plan_artifacts(
            plan,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
            root=tmp_path,
        )
    (root / "docs_draft/superpowers/plan.md").write_text("altered", encoding="utf-8")
    with pytest.raises(ArtifactError, match="hash"):
        validate_plan_artifacts(
            plan,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
            root=root,
        )


def test_manifest_may_explicitly_contain_no_findings(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, findings=())
    assert manifest.findings == ()
    assert validate_manifest_inputs(manifest, root=tmp_path) == (tmp_path / "reviews/review-1.md",)


def test_artifact_reference_rejects_invalid_sha256() -> None:
    with pytest.raises(ValidationError):
        ArtifactReference(path=Path("result.json"), sha256="not-a-hash")


def test_plan_spec_is_canonical_and_limited_to_superpowers_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _source_bound_parent(tmp_path, monkeypatch)
    manifest = _manifest(root)
    plan = _plan(root, manifest)
    assert hasattr(loop_artifacts, "render_plan_spec")
    assert hasattr(loop_artifacts, "save_plan_spec")
    assert hasattr(loop_artifacts, "validate_plan_spec")
    reference = loop_artifacts.save_plan_spec(plan, Path("docs_draft/superpowers/plan.md"), root=root)
    assert loop_artifacts.validate_plan_spec(reference.path, reference.sha256, plan=plan, root=root) == reference
    assert '"verification_argv"' in (root / reference.path).read_text(encoding="utf-8")

    altered = root / reference.path
    altered.write_text("different content", encoding="utf-8")
    altered_reference = ArtifactReference(path=reference.path, sha256=_digest(altered))
    with pytest.raises(ArtifactError, match="plan|canonical"):
        loop_artifacts.validate_plan_spec(altered_reference.path, altered_reference.sha256, plan=plan, root=root)

    with pytest.raises(ArtifactError, match="superpowers"):
        loop_artifacts.save_plan_spec(plan, Path("docs_draft/elsewhere/plan.md"), root=root)
    with pytest.raises(ArtifactError, match="superpowers"):
        loop_artifacts.validate_plan_spec(Path("outside/plan.md"), "a" * 64, plan=plan, root=root)


def test_spec_artifact_root_must_be_canonical_parent_main_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canonical = _source_bound_parent(tmp_path, monkeypatch)
    manifest = _manifest(canonical)
    plan = _plan(canonical, manifest)
    reference = ArtifactReference(path=plan.spec_path, sha256=plan.spec_sha256)
    assert loop_artifacts.validate_plan_spec(plan.spec_path, reference.sha256, plan=plan, root=canonical) == reference

    arbitrary = tmp_path / "arbitrary"
    arbitrary.mkdir()
    with pytest.raises(ArtifactError, match="canonical|Git|git"):
        loop_artifacts.save_plan_spec(plan, plan.spec_path, root=arbitrary)
    with pytest.raises(ArtifactError, match="canonical|Git|git"):
        loop_artifacts.validate_plan_spec(plan.spec_path, reference.sha256, plan=plan, root=arbitrary)

    foreign = _canonical_parent_repo(tmp_path, "foreign")
    _git(foreign, "remote", "set-url", "origin", "https://github.com/other/project.git")
    with pytest.raises(ArtifactError, match="origin|parent"):
        loop_artifacts.save_plan_spec(plan, plan.spec_path, root=foreign)
    with pytest.raises(ArtifactError, match="origin|parent"):
        loop_artifacts.validate_plan_spec(plan.spec_path, reference.sha256, plan=plan, root=foreign)

    same_origin_clone = _canonical_parent_repo(tmp_path, "same-origin-clone")
    clone_spec = same_origin_clone / plan.spec_path
    clone_spec.parent.mkdir(parents=True)
    clone_spec.write_bytes((canonical / plan.spec_path).read_bytes())
    with pytest.raises(ArtifactError, match="source|canonical|checkout"):
        loop_artifacts.validate_plan_spec(plan.spec_path, reference.sha256, plan=plan, root=same_origin_clone)

    linked = tmp_path / "linked"
    _git(canonical, "worktree", "add", "--quiet", "-b", "linked-fixture", str(linked))
    with pytest.raises(ArtifactError, match="main|linked|canonical|worktree"):
        loop_artifacts.validate_plan_spec(plan.spec_path, reference.sha256, plan=plan, root=linked)


def test_completed_implementation_result_is_precommit_and_binds_adopted_ids_and_start_context() -> None:
    start_context = _context(LoopPhase.IMPLEMENT)
    result = ImplementationResult(
        schema_version=1,
        context=start_context,
        start_context=start_context,
        status=ExecutionStatus.COMPLETED,
        worktree=Path("/tmp/maatlog-worktree"),
        adopted_finding_ids=("R-1",),
        changed_files=("src/module.py",),
    )
    assert result.commit_sha is None
    assert result.adopted_finding_ids == ("R-1",)
    assert result.start_context == start_context
