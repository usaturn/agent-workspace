from pathlib import Path
from typing import Literal, cast

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review.loop_artifacts import build_review_manifest
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
    FindingClassification,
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
    apply_hold_action,
    resolve_loop_settings,
    validate_plan,
)
from tools.herdr_pr_review.models import Repository, ReviewConfig

HEAD = "a" * 40
REVIEW_SHA = "b" * 64
SPEC_SHA = "c" * 64


def _context(phase: LoopPhase = LoopPhase.REVIEW, *, run_id: str = "run-1", head: str = HEAD) -> LoopContext:
    return LoopContext(
        run_id=run_id,
        round_number=1,
        phase=phase,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=head,
    )


def _review_finding(
    finding_id: str,
    disposition: Disposition | None = None,
    *,
    reason: str | None = None,
    text: str | None = None,
) -> ReviewFinding:
    """Create raw advice; disposition and reason are assigned later by the planner."""
    del disposition, reason
    return ReviewFinding(
        id=finding_id,
        content=text or f"Finding {finding_id}",
        source="review-1",
    )


def _manifest(findings: tuple[ReviewFinding, ...] | None = None) -> ReviewManifest:
    context = _context()
    receipts = (
        ReviewReceipt(
            review_id="review-1",
            slot_id="reviewer-1",
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=context,
            path=Path("reviews/review-1.md"),
            sha256=REVIEW_SHA,
        ),
    )
    return build_review_manifest(
        context=context,
        status=ReviewStatus.COMPLETED,
        reviews=receipts,
        findings=(findings if findings is not None else tuple(_review_finding(f"R-{index}") for index in range(1, 5))),
    )


def _plan(
    manifest: ReviewManifest,
    *,
    findings: tuple[PlanFinding, ...] | None = None,
    context: LoopContext | None = None,
    policy: Literal["skip", "fix"] = "skip",
    provenance: SettingProvenance = SettingProvenance.BUILTIN,
) -> LoopPlan:
    if findings is None:
        dispositions = (Disposition.FIX, Disposition.HOLD, Disposition.SKIP, Disposition.RESOLVED)
        findings = tuple(
            PlanFinding(
                id=finding.id,
                content=finding.content,
                source=finding.source,
                original_disposition=dispositions[index] if index < len(dispositions) else Disposition.SKIP,
                reason=f"Planner triage rationale {finding.id}",
                final_disposition=Disposition(
                    apply_hold_action(
                        (dispositions[index] if index < len(dispositions) else Disposition.SKIP).value,
                        policy,
                    )
                ),
                decision_reason=f"Decision for {finding.id}",
                fix_approach="Correct the reported behavior"
                if apply_hold_action(
                    (dispositions[index] if index < len(dispositions) else Disposition.SKIP).value,
                    policy,
                )
                == "fix"
                else None,
                change_targets=("src/module.py",)
                if apply_hold_action(
                    (dispositions[index] if index < len(dispositions) else Disposition.SKIP).value,
                    policy,
                )
                == "fix"
                else (),
                verification="Run the focused tests"
                if apply_hold_action(
                    (dispositions[index] if index < len(dispositions) else Disposition.SKIP).value,
                    policy,
                )
                == "fix"
                else None,
                verification_argv=(("uv", "run", "pytest", "tests/test_module.py"),)
                if apply_hold_action(
                    (dispositions[index] if index < len(dispositions) else Disposition.SKIP).value,
                    policy,
                )
                == "fix"
                else (),
            )
            for index, finding in enumerate(manifest.findings)
        )
    return LoopPlan(
        context=context or _context(LoopPhase.PLAN),
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=tuple(review.review_id for review in manifest.reviews),
        fixed_policy=policy,
        policy_source=provenance,
        spec_path=Path("docs_draft/superpowers/plan.md"),
        spec_sha256=SPEC_SHA,
        findings=findings,
        cleanup_status=CleanupStatus.SUCCEEDED,
    )


def test_loop_settings_have_strict_defaults_and_preserve_legacy_config() -> None:
    legacy = ReviewConfig.model_validate({"reviewers": ["launch-a"], "planner": "launch-a"})
    assert legacy.loop.max_iterations == 3
    assert legacy.loop.hold_action == "skip"
    effective = resolve_loop_settings(legacy.loop)
    assert effective.max_iterations == 3
    assert effective.hold_action == "skip"
    assert effective.max_iterations_provenance is SettingProvenance.BUILTIN
    assert effective.hold_action_provenance is SettingProvenance.BUILTIN


@pytest.mark.parametrize(
    ("config_data", "overrides", "expected", "expected_sources"),
    [
        ({"max_iterations": 5}, {}, (5, "skip"), ("config", "builtin")),
        ({"hold_action": "fix"}, {}, (3, "fix"), ("builtin", "config")),
        (
            {"max_iterations": 5, "hold_action": "fix"},
            {},
            (5, "fix"),
            ("config", "config"),
        ),
        (
            {"max_iterations": 5, "hold_action": "fix"},
            {"max_iterations": 2},
            (2, "fix"),
            ("runtime", "config"),
        ),
        ({}, {"hold_action": "fix"}, (3, "fix"), ("builtin", "runtime")),
    ],
)
def test_loop_setting_provenance_is_tracked_per_field(
    config_data: dict[str, object],
    overrides: dict[str, object],
    expected: tuple[int, str],
    expected_sources: tuple[str, str],
) -> None:
    config = ReviewConfig.model_validate({"reviewers": ["launch-a"], "planner": "launch-a", "loop": config_data})
    effective = resolve_loop_settings(
        config.loop,
        max_iterations=cast(int | None, overrides.get("max_iterations")),
        hold_action=cast(str | None, overrides.get("hold_action")),
    )
    assert (effective.max_iterations, effective.hold_action) == expected
    assert (
        effective.max_iterations_provenance.value,
        effective.hold_action_provenance.value,
    ) == expected_sources


@pytest.mark.parametrize("value", [True, False, "3", 0, -1, 1.5])
def test_loop_settings_reject_non_positive_or_non_integer_iterations(
    value: object,
) -> None:
    with pytest.raises(ValidationError):
        ReviewConfig.model_validate(
            {
                "reviewers": ["launch-a"],
                "planner": "launch-a",
                "loop": {"max_iterations": value},
            }
        )


@pytest.mark.parametrize("value", [True, 1, "unexpected", "SKIP", None])
def test_loop_settings_reject_unknown_hold_action(value: object) -> None:
    with pytest.raises(ValidationError):
        ReviewConfig.model_validate(
            {
                "reviewers": ["launch-a"],
                "planner": "launch-a",
                "loop": {"hold_action": value},
            }
        )


def test_loop_settings_reject_unknown_fields_and_runtime_coercions() -> None:
    with pytest.raises(ValidationError):
        ReviewConfig.model_validate(
            {
                "reviewers": ["launch-a"],
                "planner": "launch-a",
                "loop": {"max_iteration": 2},
            }
        )
    config = ReviewConfig.model_validate({"reviewers": ["launch-a"], "planner": "launch-a"})
    for value in (True, "2", 0, 1.5):
        with pytest.raises(ValidationError):
            resolve_loop_settings(config.loop, max_iterations=cast(int, value))


@pytest.mark.parametrize(
    ("original", "action", "expected"),
    [
        ("fix", "fix", "fix"),
        ("skip", "fix", "skip"),
        ("resolved", "skip", "resolved"),
        ("hold", "fix", "fix"),
        ("hold", "skip", "skip"),
    ],
)
def test_hold_action_converts_only_hold_findings(original: str, action: str, expected: str) -> None:
    assert apply_hold_action(original, action) == expected


@pytest.mark.parametrize(("original", "action"), [("unknown", "skip"), ("hold", "unknown")])
def test_hold_action_rejects_unknown_classifications(original: str, action: str) -> None:
    with pytest.raises(ValueError):
        apply_hold_action(original, action)


@pytest.mark.parametrize(
    "argv",
    [
        ("uv", "run", "pytest", "tests/test_module.py"),
        ("uv", "run", "--project", "tools/devenv", "--locked", "ruff", "check", "tools/herdr_pr_review"),
        ("uv", "run", "pyright", "--project", "tools/devenv/pyproject.toml"),
        ("./scripts/ci/verify-devenv.sh",),
        ("./scripts/ci/verify.sh", "quick"),
    ],
)
def test_fix_finding_accepts_documented_verification_commands(argv: tuple[str, ...]) -> None:
    finding = PlanFinding(
        id="R-1",
        content="Finding R-1",
        source="review-1",
        original_disposition=Disposition.FIX,
        reason="Triage rationale",
        final_disposition=Disposition.FIX,
        decision_reason="Implement the fix",
        fix_approach="Correct the behavior",
        change_targets=("src/module.py",),
        verification="Run verification",
        verification_argv=(argv,),
    )
    assert finding.verification_argv == (argv,)


@pytest.mark.parametrize(
    "argv",
    [
        ("sh", "-c", "echo unsafe"),
        ("bash", "-c", "echo unsafe"),
        ("python", "-c", "print('unsafe')"),
        ("uv", "run", "sh", "-c", "echo unsafe"),
        ("uv", "run", "bash", "-c", "echo unsafe"),
        ("uv", "run", "python", "-c", "print('unsafe')"),
        ("uv", "run", "python", "-m", "pytest"),
        ("uv", "run", "unknown-tool", "--version"),
        ("uv", "run", "--no-sync", "pytest"),
        ("uv", "run", "--project", "tools/devenv", "--no-sync", "pytest", "-q"),
        ("./scripts/ci/verify.sh", "not-a-profile"),
        ("./scripts/ci/verify-devenv.sh", "extra"),
    ],
)
def test_fix_finding_rejects_unsupported_or_shell_evaluating_verification_commands(argv: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError, match="verification|command"):
        PlanFinding(
            id="R-1",
            content="Finding R-1",
            source="review-1",
            original_disposition=Disposition.FIX,
            reason="Triage rationale",
            final_disposition=Disposition.FIX,
            decision_reason="Implement the fix",
            fix_approach="Correct the behavior",
            change_targets=("src/module.py",),
            verification="Run verification",
            verification_argv=(argv,),
        )


_PLAN_TEXT_FIELDS = ("content", "reason", "decision_reason", "fix_approach", "verification")


def _fix_finding_values() -> dict[str, object]:
    return {
        "id": "R-1",
        "content": "Finding R-1",
        "source": "review-1",
        "original_disposition": Disposition.FIX,
        "reason": "Triage rationale",
        "final_disposition": Disposition.FIX,
        "decision_reason": "Implement the fix",
        "fix_approach": "Correct the behavior",
        "change_targets": ("src/module.py",),
        "verification": "Run verification",
        "verification_argv": (("uv", "run", "pytest"),),
    }


@pytest.mark.parametrize("text", ["issue\nevidence line", "column\tvalue", "windows\r\nline"])
def test_finding_text_fields_accept_line_breaks_and_tabs(text: str) -> None:
    review = ReviewFinding(id="reviewer-1:F1", content=text, source="review-1")
    finding = PlanFinding.model_validate({**_fix_finding_values(), **dict.fromkeys(_PLAN_TEXT_FIELDS, text)})
    classification = FindingClassification(
        finding_id="R-1",
        original_disposition=Disposition.FIX,
        original_reason=text,
        final_disposition=Disposition.FIX,
        decision_reason=text,
    )

    assert review.content == text
    assert all(getattr(finding, field) == text for field in _PLAN_TEXT_FIELDS)
    assert classification.original_reason == classification.decision_reason == text


@pytest.mark.parametrize("text", ["\x1b[31missue", "issue\x00detail", "issue\x85detail", "   ", "\n\t"])
def test_finding_text_fields_reject_other_control_characters_and_blank_text(text: str) -> None:
    with pytest.raises(ValidationError):
        ReviewFinding(id="reviewer-1:F1", content=text, source="review-1")
    for field in _PLAN_TEXT_FIELDS:
        with pytest.raises(ValidationError):
            PlanFinding.model_validate({**_fix_finding_values(), field: text})
    with pytest.raises(ValidationError):
        FindingClassification(
            finding_id="R-1",
            original_disposition=Disposition.FIX,
            original_reason=text,
            final_disposition=Disposition.FIX,
            decision_reason="Implement the fix",
        )


@pytest.mark.parametrize("field", ["id", "source"])
def test_review_finding_identifiers_still_reject_line_breaks(field: str) -> None:
    values = {"id": "reviewer-1:F1", "content": "issue", "source": "review-1", field: "line1\nline2"}
    with pytest.raises(ValidationError, match="control characters"):
        ReviewFinding.model_validate(values)


@pytest.mark.parametrize("target", ["src/module.py", "tools/herdr_pr_review/"])
def test_fix_finding_accepts_repository_relative_change_targets(target: str) -> None:
    finding = PlanFinding(
        id="R-1",
        content="Finding R-1",
        source="review-1",
        original_disposition=Disposition.FIX,
        reason="Triage rationale",
        final_disposition=Disposition.FIX,
        decision_reason="Implement the fix",
        fix_approach="Correct the behavior",
        change_targets=(target,),
        verification="Run verification",
        verification_argv=(("uv", "run", "pytest"),),
    )
    assert finding.change_targets == (target,)


@pytest.mark.parametrize(
    "target",
    [
        "../outside.txt",
        "tools/../outside.txt",
        "/etc/passwd",
        "./tools/a.py",
        "tools/./a.py",
        "tools//a.py",
        "tools/herdr_pr_review//",
        ".git/config",
        "-rf",
        "tools\\a.py",
    ],
)
def test_fix_finding_rejects_change_targets_that_leave_the_worktree_or_never_match_a_diff(target: str) -> None:
    with pytest.raises(ValidationError, match="change target"):
        PlanFinding(
            id="R-1",
            content="Finding R-1",
            source="review-1",
            original_disposition=Disposition.FIX,
            reason="Triage rationale",
            final_disposition=Disposition.FIX,
            decision_reason="Implement the fix",
            fix_approach="Correct the behavior",
            change_targets=("src/module.py", target),
            verification="Run verification",
            verification_argv=(("uv", "run", "pytest"),),
        )


def test_plan_requires_exact_raw_manifest_findings_and_preserves_planner_triage() -> None:
    manifest = _manifest()
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    valid = _plan(manifest)
    assert (
        validate_plan(
            valid,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )
        == valid
    )
    assert valid.findings[0].original_disposition is Disposition.FIX
    assert valid.findings[0].reason == "Planner triage rationale R-1"
    changed_hold = valid.model_copy(
        update={
            "findings": (
                valid.findings[0],
                valid.findings[1].model_copy(
                    update={
                        "final_disposition": "fix",
                        "fix_approach": "x",
                        "change_targets": ("x.py",),
                        "verification": "test",
                    }
                ),
                *valid.findings[2:],
            )
        }
    )
    with pytest.raises(ValueError, match="hold"):
        validate_plan(
            changed_hold,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )


@pytest.mark.parametrize("mutation", ["manifest", "review_ids", "duplicate_finding", "missing_finding"])
def test_plan_rejects_manifest_mismatch_and_duplicate_ids(mutation: str) -> None:
    manifest = _manifest()
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    plan = _plan(manifest)
    if mutation == "manifest":
        plan = plan.model_copy(update={"manifest_sha256": "d" * 64})
    elif mutation == "review_ids":
        plan = plan.model_copy(update={"reviewed_review_ids": ()})
    elif mutation == "duplicate_finding":
        plan = plan.model_copy(update={"findings": (plan.findings[0], plan.findings[0], *plan.findings[2:])})
    else:
        plan = plan.model_copy(update={"findings": plan.findings[:-1]})
    with pytest.raises(ValueError):
        validate_plan(plan, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest)


@pytest.mark.parametrize(
    "context",
    [
        _context(LoopPhase.PLAN, run_id="old-run"),
        _context(LoopPhase.PLAN, head="d" * 40),
    ],
)
def test_plan_rejects_different_run_or_head(context: LoopContext) -> None:
    manifest = _manifest()
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    with pytest.raises(ValueError, match="context"):
        validate_plan(
            _plan(manifest, context=context),
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )


def test_plan_rejects_incomplete_fix_and_failed_status() -> None:
    manifest = _manifest((_review_finding("R-1", Disposition.FIX),))
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    with pytest.raises(ValidationError, match="verification argv"):
        PlanFinding(
            id="R-1",
            content="Finding R-1",
            source="review-1",
            original_disposition=Disposition.FIX,
            reason="Planner triage rationale",
            final_disposition=Disposition.FIX,
            decision_reason="Fix it",
            fix_approach="Correct it",
            change_targets=("src/module.py",),
            verification="Run pytest",
        )
    with pytest.raises(ValidationError, match="fix"):
        PlanFinding(
            id="R-1",
            content="Finding R-1",
            source="review-1",
            original_disposition=Disposition.FIX,
            reason="Original rationale R-1",
            final_disposition=Disposition.FIX,
            decision_reason="Fix it",
        )
    failed = _plan(manifest).model_copy(update={"status": PlanStatus.FAILED})
    with pytest.raises(ValueError, match="failed"):
        validate_plan(
            failed,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )


def test_validate_plan_converts_hold_to_fix_when_selected() -> None:
    manifest = _manifest((_review_finding("R-1", Disposition.HOLD),))
    original = manifest.findings[0]
    finding = PlanFinding(
        id=original.id,
        content=original.content,
        source=original.source,
        original_disposition=Disposition.HOLD,
        reason="Planner triage selected Hold",
        final_disposition=Disposition.FIX,
        decision_reason="The user selected the Hold action",
        fix_approach="Remove the latent bug",
        change_targets=("src/module.py",),
        verification="Run the focused tests",
        verification_argv=(("uv", "run", "pytest", "-q"),),
    )
    plan = _plan(manifest, findings=(finding,), policy="fix", provenance=SettingProvenance.CONFIG)
    settings = resolve_loop_settings(
        ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a", "loop": {"hold_action": "fix"}}).loop
    )
    assert validate_plan(plan, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest) == plan


def test_plan_accepts_an_explicit_zero_finding_manifest() -> None:
    manifest = _manifest(())
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    plan = _plan(manifest, findings=())
    assert manifest.findings == ()
    assert validate_plan(plan, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest) == plan


def test_manifest_rejects_duplicate_review_and_finding_ids() -> None:
    context = _context()
    duplicate_receipts = (
        ReviewReceipt(
            review_id="review-1",
            slot_id="reviewer-1",
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=context,
            path=Path("a.md"),
            sha256=REVIEW_SHA,
        ),
        ReviewReceipt(
            review_id="review-1",
            slot_id="reviewer-2",
            model_id="model-b",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=context,
            path=Path("b.md"),
            sha256=REVIEW_SHA,
        ),
    )
    with pytest.raises(ValidationError, match="duplicate"):
        build_review_manifest(
            context=context,
            status=ReviewStatus.COMPLETED,
            reviews=duplicate_receipts,
            findings=(),
        )
    duplicate_findings = (
        _review_finding("same", Disposition.SKIP),
        _review_finding("same", Disposition.FIX),
    )
    with pytest.raises(ValidationError, match="duplicate"):
        _manifest(duplicate_findings)


def test_loop_context_requires_a_full_commit_hash() -> None:
    with pytest.raises(ValidationError):
        _context(head="deadbeef")


def test_loop_context_starts_at_round_zero_and_rejects_unknown_schema_versions() -> None:
    context = LoopContext(
        schema_version=1,
        run_id="run-1",
        round_number=0,
        phase=LoopPhase.REVIEW,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha=HEAD,
    )
    assert context.round_number == 0
    assert context.schema_version == 1
    with pytest.raises(ValidationError, match="schema_version"):
        LoopContext.model_validate(
            {
                "schema_version": 99,
                "run_id": "run-1",
                "round_number": 0,
                "phase": LoopPhase.REVIEW,
                "repository": Repository.PARENT,
                "pr_number": 482,
                "head_sha": HEAD,
            }
        )


def test_loop_plan_rejects_unknown_schema_versions() -> None:
    manifest = _manifest(())
    with pytest.raises(ValidationError, match="schema_version"):
        LoopPlan.model_validate(
            {
                "schema_version": 2,
                "context": _context(LoopPhase.PLAN),
                "status": PlanStatus.COMPLETED,
                "manifest_sha256": manifest.manifest_sha256,
                "reviewed_review_ids": ("review-1",),
                "fixed_policy": "skip",
                "policy_source": SettingProvenance.BUILTIN,
                "spec_path": Path("docs_draft/superpowers/plan.md"),
                "spec_sha256": SPEC_SHA,
                "findings": (),
                "cleanup_status": CleanupStatus.SUCCEEDED,
            }
        )


def test_review_receipt_records_review_slot_model_save_and_cleanup_evidence() -> None:
    receipt = ReviewReceipt(
        review_id="review-1",
        slot_id="reviewer-1",
        model_id="model-a",
        status=ReviewStatus.COMPLETED,
        saved=True,
        cleanup_status=CleanupStatus.SUCCEEDED,
        context=_context(),
        path=Path("reviews/review-1.md"),
        sha256=REVIEW_SHA,
    )
    assert receipt.model_id == "model-a"
    with pytest.raises(ValidationError, match="cleanup"):
        ReviewReceipt(
            review_id="review-1",
            slot_id="reviewer-1",
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.FAILED,
            context=_context(),
            path=Path("reviews/review-1.md"),
            sha256=REVIEW_SHA,
        )
    with pytest.raises(ValidationError, match="phase"):
        ReviewReceipt(
            review_id="review-1",
            slot_id="reviewer-1",
            model_id="model-a",
            status=ReviewStatus.COMPLETED,
            saved=True,
            cleanup_status=CleanupStatus.SUCCEEDED,
            context=_context(LoopPhase.PLAN),
            path=Path("reviews/review-1.md"),
            sha256=REVIEW_SHA,
        )


def test_planner_triages_raw_review_advice_and_policy_matches_effective_settings() -> None:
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
        sha256=REVIEW_SHA,
    )
    manifest = build_review_manifest(
        context=context,
        status=ReviewStatus.COMPLETED,
        reviews=(receipt,),
        findings=(ReviewFinding(id="R-1", content="Advice", source="review-1"),),
    )
    planned = PlanFinding(
        id="R-1",
        content="Advice",
        source="review-1",
        original_disposition=Disposition.HOLD,
        reason="Needs more evidence",
        final_disposition=Disposition.SKIP,
        decision_reason="Hold policy is skip",
    )
    plan = LoopPlan(
        schema_version=1,
        context=_context(LoopPhase.PLAN),
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=("review-1",),
        fixed_policy="skip",
        policy_source=SettingProvenance.BUILTIN,
        spec_path=Path("docs_draft/superpowers/plan.md"),
        spec_sha256=SPEC_SHA,
        findings=(planned,),
        cleanup_status=CleanupStatus.SUCCEEDED,
    )
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    assert (
        validate_plan(
            plan,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )
        == plan
    )

    untraced = plan.model_copy(update={"findings": (planned.model_copy(update={"source": "old-review"}),)})
    with pytest.raises(ValueError, match="source"):
        validate_plan(untraced, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest)

    wrong_policy = plan.model_copy(update={"fixed_policy": "fix"})
    with pytest.raises(ValueError, match="policy"):
        validate_plan(wrong_policy, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest)
    wrong_source = plan.model_copy(update={"policy_source": SettingProvenance.RUNTIME})
    with pytest.raises(ValueError, match="provenance"):
        validate_plan(wrong_source, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest)


def test_failed_plan_cleanup_is_rejected() -> None:
    manifest = _manifest()
    settings = resolve_loop_settings(ReviewConfig.model_validate({"reviewers": ["a"], "planner": "a"}).loop)
    failed_cleanup = _plan(manifest).model_copy(update={"cleanup_status": CleanupStatus.FAILED})
    with pytest.raises(ValueError, match="cleanup"):
        validate_plan(failed_cleanup, context=_context(LoopPhase.PLAN), settings=settings, manifest=manifest)
