from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from tools.herdr_pr_review.loop_artifacts import build_review_manifest
from tools.herdr_pr_review.loop_models import (
    CleanupStatus,
    Disposition,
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
    disposition: Disposition,
    *,
    reason: str | None = None,
    text: str | None = None,
) -> ReviewFinding:
    return ReviewFinding(
        id=finding_id,
        content=text or f"Finding {finding_id}",
        source="review-1",
        original_disposition=disposition,
        reason=reason or f"Original rationale {finding_id}",
    )


def _manifest(findings: tuple[ReviewFinding, ...] | None = None) -> ReviewManifest:
    context = _context()
    receipts = (
        ReviewReceipt(
            review_id="review-1",
            context=context,
            path=Path("reviews/review-1.md"),
            sha256=REVIEW_SHA,
        ),
    )
    return build_review_manifest(
        context=context,
        status=ReviewStatus.COMPLETED,
        reviews=receipts,
        findings=(
            findings
            if findings is not None
            else (
                _review_finding("R-1", Disposition.FIX),
                _review_finding("R-2", Disposition.HOLD),
                _review_finding("R-3", Disposition.SKIP),
                _review_finding("R-4", Disposition.RESOLVED),
            )
        ),
    )


def _plan(
    manifest: ReviewManifest,
    *,
    findings: tuple[PlanFinding, ...] | None = None,
    context: LoopContext | None = None,
) -> LoopPlan:
    if findings is None:
        findings = tuple(
            PlanFinding(
                id=finding.id,
                content=finding.content,
                source=finding.source,
                original_disposition=finding.original_disposition,
                reason=finding.reason,
                final_disposition=Disposition(apply_hold_action(finding.original_disposition.value, "skip")),
                decision_reason=f"Decision for {finding.id}",
                fix_approach="Correct the reported behavior"
                if finding.original_disposition is Disposition.FIX
                else None,
                change_targets=("src/module.py",) if finding.original_disposition is Disposition.FIX else (),
                verification="Run the focused tests" if finding.original_disposition is Disposition.FIX else None,
            )
            for finding in manifest.findings
        )
    return LoopPlan(
        context=context or _context(LoopPhase.PLAN),
        status=PlanStatus.COMPLETED,
        manifest_sha256=manifest.manifest_sha256,
        reviewed_review_ids=tuple(review.review_id for review in manifest.reviews),
        fixed_policy="Only reproduceable defects are fixed",
        policy_source="review-fix-planning policy",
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


def test_plan_requires_exact_manifest_findings_and_hold_policy() -> None:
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
    changed_reason = valid.model_copy(
        update={
            "findings": (
                valid.findings[0].model_copy(update={"reason": "rewritten"}),
                *valid.findings[1:],
            )
        }
    )
    with pytest.raises(ValueError, match="original"):
        validate_plan(
            changed_reason,
            context=_context(LoopPhase.PLAN),
            settings=settings,
            manifest=manifest,
        )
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
        original_disposition=original.original_disposition,
        reason=original.reason,
        final_disposition=Disposition.FIX,
        decision_reason="The user selected the Hold action",
        fix_approach="Remove the latent bug",
        change_targets=("src/module.py",),
        verification="Run the focused tests",
    )
    plan = _plan(manifest, findings=(finding,))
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
        ReviewReceipt(review_id="review-1", context=context, path=Path("a.md"), sha256=REVIEW_SHA),
        ReviewReceipt(review_id="review-1", context=context, path=Path("b.md"), sha256=REVIEW_SHA),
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
