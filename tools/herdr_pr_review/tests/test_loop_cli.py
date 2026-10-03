from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import pytest

import tools.herdr_pr_review.cli as cli
from tools.herdr_pr_review.fake_herdr import FakeClock
from tools.herdr_pr_review.herdr import HerdrClient
from tools.herdr_pr_review.loop_models import (
    Disposition,
    DispositionCount,
    EffectiveLoopSettings,
    FindingClassification,
    LoopContext,
    LoopPhase,
    LoopRoundSummary,
    LoopStatus,
    LoopSummary,
    SettingProvenance,
    VerificationCommandResult,
)
from tools.herdr_pr_review.models import PullRequestTarget, Repository


@pytest.fixture
def runtime(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "checkout"
    root.mkdir()
    home = tmp_path / "home"
    config = home / ".config/herdr-pr-review/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        'reviewers = ["reviewer"]\nplanner = "planner"\n[loop]\nmax_iterations = 7\nhold_action = "fix"\n',
        encoding="utf-8",
    )
    return root, home


def _run(argv: list[str], *, root: Path, home: Path, make_client: Callable[[str], HerdrClient]) -> int:
    env: Mapping[str, str] = {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w1"}
    return cli.run(argv, env=env, cwd=root, home=home, make_client=make_client, clock=FakeClock())


@pytest.mark.parametrize("option", ["--max-iterations", "--hold-action"])
def test_loop_specific_options_are_rejected_without_loop_before_creating_herdr(
    runtime: tuple[Path, Path], option: str, capsys: pytest.CaptureFixture[str]
) -> None:
    root, home = runtime
    created: list[str] = []

    def make_client(workspace_id: str) -> HerdrClient:
        created.append(workspace_id)
        raise AssertionError("Herdr must not be created for invalid CLI input")

    value = "2" if option == "--max-iterations" else "fix"
    code = _run(["482", option, value], root=root, home=home, make_client=make_client)

    assert code == cli.EXIT_USAGE
    assert created == []
    assert "--loop" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "nope"])
def test_invalid_iteration_count_is_rejected_before_herdr_creation(
    runtime: tuple[Path, Path], value: str, capsys: pytest.CaptureFixture[str]
) -> None:
    root, home = runtime
    created: list[str] = []

    def make_client(workspace_id: str) -> HerdrClient:
        created.append(workspace_id)
        raise AssertionError("Herdr must not be created for an invalid loop setting")

    code = _run(["482", "--loop", "--max-iterations", value], root=root, home=home, make_client=make_client)

    assert code == cli.EXIT_USAGE
    assert created == []
    assert "正の整数" in capsys.readouterr().err


def test_loop_cli_applies_runtime_over_config_and_reports_the_source(
    runtime: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    checkout, home = runtime
    source_root = Path(cli.__file__).resolve().parents[2]
    session_dir = checkout.parent / "fake-loop-session"
    session_dir.mkdir()
    calls: dict[str, object] = {}

    class Store:
        def __init__(self, root: Path) -> None:
            self.main_root = root
            self.session_dir = session_dir
            self.common_dir = root / ".git"
            calls["store_root"] = root

        def ledger_path(self, run_id: str) -> Path:
            return self.session_dir / f"{run_id}.json"

    class GitAdapter:
        def __init__(self, root: Path, **kwargs: object) -> None:
            calls["git_root"] = root
            calls["git_kwargs"] = kwargs

    class Phases:
        def __init__(self, **kwargs: object) -> None:
            calls["phase_kwargs"] = kwargs

    def make_client(workspace_id: str) -> HerdrClient:
        calls["workspace"] = workspace_id
        return cast(HerdrClient, object())

    def fake_run_loop(**kwargs: object) -> LoopSummary:
        settings = cast(EffectiveLoopSettings, kwargs["settings"])
        calls["settings"] = settings
        target = cast(PullRequestTarget, kwargs["target"])
        context = LoopContext(
            run_id="cli-run",
            round_number=0,
            phase=LoopPhase.REVIEW,
            repository=target.repository,
            pr_number=target.number,
            head_sha="a" * 40,
        )
        return LoopSummary(
            context=context,
            status=LoopStatus.COMPLETED,
            rounds_completed=1,
            final_head_sha="a" * 40,
            last_reviewed_head_sha="a" * 40,
            settings=settings,
            final_review_completed=True,
            stop_reason="no_actionable_fixes",
            rounds=(
                LoopRoundSummary(
                    round_number=0,
                    head_sha="a" * 40,
                    classifications=(
                        FindingClassification(
                            finding_id="finding-skip",
                            original_disposition=Disposition.SKIP,
                            original_reason="not verified",
                            final_disposition=Disposition.SKIP,
                            decision_reason="leave untouched",
                        ),
                    ),
                    hold_action=settings.hold_action,
                    policy_source=settings.hold_action_provenance,
                    max_iterations=settings.max_iterations,
                    max_iterations_source=settings.max_iterations_provenance,
                    stop_reason="no_actionable_fixes",
                    verification_results=(
                        VerificationCommandResult(
                            argv=("uv", "run", "pytest", "tests/test_loop.py"),
                            returncode=0,
                            stdout="",
                            stderr="",
                            stdout_log=Path("/tmp/verify.stdout.log"),
                        ),
                    ),
                ),
            ),
            disposition_counts=(DispositionCount(disposition=Disposition.SKIP, count=1),),
        )

    def resolve_repo_root(_cwd: Path) -> Path:
        return source_root

    monkeypatch.setattr(cli, "resolve_repo_root", resolve_repo_root)
    monkeypatch.setattr(cli, "LoopStore", Store, raising=False)
    monkeypatch.setattr(cli, "GitPrAdapter", GitAdapter, raising=False)
    monkeypatch.setattr(cli, "HerdrLoopPhases", Phases, raising=False)
    monkeypatch.setattr(cli, "run_loop", fake_run_loop, raising=False)

    code = _run(
        ["482", "--loop", "--max-iterations", "2"],
        root=source_root,
        home=home,
        make_client=make_client,
    )

    output = capsys.readouterr().out
    assert code == 0
    effective = cast(EffectiveLoopSettings, calls["settings"])
    assert effective.max_iterations == 2
    assert effective.max_iterations_provenance is SettingProvenance.RUNTIME
    assert effective.hold_action == "fix"
    assert effective.hold_action_provenance is SettingProvenance.CONFIG
    assert "max_iterations=2 (runtime)" in output
    assert "hold_action=fix (config)" in output
    assert "Skip=1" in output
    assert "all findings resolved" not in output.lower()
    assert "tests/test_loop.py" in output
    assert "returncode=0" in output
    assert "/tmp/verify.stdout.log" in output
    assert calls["git_root"] == source_root
    git_kwargs = cast(dict[str, object], calls["git_kwargs"])
    assert git_kwargs["verification_timeout_seconds"] == 3600
    assert git_kwargs["log_directory"] == session_dir / "logs"
    assert (session_dir / "logs").is_dir()
    phase_kwargs = cast(dict[str, object], calls["phase_kwargs"])
    assert phase_kwargs["code_root"] == source_root
    assert phase_kwargs["main_root"] == source_root
    assert phase_kwargs["store"] is not None


@pytest.mark.parametrize(
    ("status", "reason", "expected"),
    [
        (LoopStatus.COMPLETED, "no_actionable_fixes", 0),
        (LoopStatus.STOPPED, "max_iterations", 5),
        (LoopStatus.STOPPED, "unexpected_stop", 6),
        (LoopStatus.FAILED, "verification_failed", 6),
    ],
)
def test_loop_exit_code_distinguishes_no_actionable_limit_and_failure(
    status: LoopStatus, reason: str, expected: int
) -> None:
    exit_code = getattr(cli, "_loop_exit_code", None)
    assert callable(exit_code), "CLI needs an explicit loop result-to-exit-code mapping"
    summary = LoopSummary(
        context=LoopContext(
            run_id="exit-test",
            round_number=0,
            phase=LoopPhase.REVIEW,
            repository=Repository.PARENT,
            pr_number=482,
            head_sha="a" * 40,
        ),
        status=status,
        rounds_completed=0,
        final_head_sha="a" * 40,
        stop_reason=reason,
    )
    assert exit_code(summary) == expected


def _summary_context(round_number: int) -> LoopContext:
    return LoopContext(
        run_id="summary-findings",
        round_number=round_number,
        phase=LoopPhase.REVIEW,
        repository=Repository.PARENT,
        pr_number=482,
        head_sha="b" * 40,
    )


def _summary_round(round_number: int, hold_action: str, **fields: object) -> LoopRoundSummary:
    return LoopRoundSummary.model_validate(
        {
            "round_number": round_number,
            "head_sha": ("a" if round_number == 0 else "b") * 40,
            "hold_action": hold_action,
            "policy_source": SettingProvenance.RUNTIME,
            "max_iterations": 1,
            "max_iterations_source": SettingProvenance.RUNTIME,
            **fields,
        }
    )


def _render_summary(tmp_path: Path, summary: LoopSummary) -> str:
    class Store:
        session_dir = tmp_path
        common_dir = tmp_path

        def ledger_path(self, run_id: str) -> Path:
            return self.session_dir / f"{run_id}.json"

    return cli.format_loop_summary(
        summary,
        store=cast(cli.LoopStore, Store()),
        target=PullRequestTarget(repository=Repository.PARENT, number=482),
    )


def test_loop_summary_reports_final_outstanding_finding_classifications_separately_from_cumulative_totals(
    tmp_path: Path,
) -> None:
    summary = LoopSummary(
        context=_summary_context(1),
        status=LoopStatus.STOPPED,
        rounds_completed=2,
        final_head_sha="b" * 40,
        last_reviewed_head_sha="b" * 40,
        stop_reason="max_iterations",
        rounds=(
            _summary_round(
                0,
                "fix",
                native_fix_ids=("F-applied-native",),
                hold_fix_ids=("F-applied-hold",),
                native_fix_result="applied",
                hold_fix_result="applied",
                spec_path=tmp_path / "round-0-spec.md",
            ),
            _summary_round(
                1,
                "fix",
                classifications=(
                    FindingClassification(
                        finding_id="F-native",
                        original_disposition=Disposition.FIX,
                        original_reason="native reason",
                        final_disposition=Disposition.FIX,
                        decision_reason="still outstanding",
                    ),
                    FindingClassification(
                        finding_id="F-hold",
                        original_disposition=Disposition.HOLD,
                        original_reason="hold reason",
                        final_disposition=Disposition.FIX,
                        decision_reason="hold policy selected fix",
                    ),
                    FindingClassification(
                        finding_id="F-skip",
                        original_disposition=Disposition.SKIP,
                        original_reason="style only\nsecond line",
                        final_disposition=Disposition.SKIP,
                        decision_reason="not\tactionable",
                    ),
                ),
                native_fix_ids=("F-native",),
                hold_fix_ids=("F-hold",),
                spec_path=tmp_path / "round-1-spec.md",
            ),
        ),
        disposition_counts=(
            DispositionCount(disposition=Disposition.FIX, count=4),
            DispositionCount(disposition=Disposition.SKIP, count=1),
        ),
    )

    rendered = _render_summary(tmp_path, summary)

    assert "最終round 1 の指摘分類:" in rendered
    assert "F-native: fix→fix (nativeFix) — native reason / still outstanding" in rendered
    assert "F-hold: hold→fix (HoldFix) — hold reason / hold policy selected fix" in rendered
    assert "F-skip: skip→skip (Skip) — style only second line / not actionable" in rendered
    assert "最終round 1 の未対応Fix IDs: F-native, F-hold" in rendered
    assert "累積分類数" in rendered
    assert "Fix=4" in rendered
    assert "実装対象の累積結果: nativeFix=1, HoldFix=1" in rendered


def test_loop_summary_labels_hold_converted_to_skip_under_skip_policy(tmp_path: Path) -> None:
    summary = LoopSummary(
        context=_summary_context(0),
        status=LoopStatus.COMPLETED,
        rounds_completed=1,
        final_head_sha="a" * 40,
        last_reviewed_head_sha="a" * 40,
        stop_reason="no_actionable_fixes",
        rounds=(
            _summary_round(
                0,
                "skip",
                classifications=(
                    FindingClassification(
                        finding_id="F-hold",
                        original_disposition=Disposition.HOLD,
                        original_reason="needs a product decision",
                        final_disposition=Disposition.SKIP,
                        decision_reason="hold action is skip",
                    ),
                ),
                spec_path=tmp_path / "round-0-spec.md",
            ),
        ),
        disposition_counts=(DispositionCount(disposition=Disposition.SKIP, count=1),),
    )

    rendered = _render_summary(tmp_path, summary)

    assert "F-hold: hold→skip (HoldSkip) — needs a product decision / hold action is skip" in rendered
    assert "最終round 0 の未対応Fix IDs: なし" in rendered


def test_loop_summary_does_not_report_no_residuals_when_the_final_round_was_never_planned(tmp_path: Path) -> None:
    summary = LoopSummary(
        context=_summary_context(1),
        status=LoopStatus.FAILED,
        rounds_completed=1,
        final_head_sha="b" * 40,
        last_reviewed_head_sha="a" * 40,
        stop_reason="operation_failed",
        rounds=(
            _summary_round(
                0,
                "skip",
                native_fix_ids=("F1",),
                native_fix_result="applied",
                push_succeeded=True,
                spec_path=tmp_path / "round-0-spec.md",
            ),
            _summary_round(1, "skip", stop_reason="operation_failed"),
        ),
        disposition_counts=(DispositionCount(disposition=Disposition.FIX, count=1),),
    )

    rendered = _render_summary(tmp_path, summary)

    assert "最終round 1 の指摘分類: 不明（計画未完了）" in rendered
    assert "最終round 1 の未対応Fix IDs: 不明（計画未完了）" in rendered
    assert "未対応Fix IDs: なし" not in rendered


def test_loop_summary_distinguishes_pushed_but_unreviewed_fixes_from_outstanding_ones(tmp_path: Path) -> None:
    summary = LoopSummary(
        context=_summary_context(0),
        status=LoopStatus.FAILED,
        rounds_completed=1,
        final_head_sha="b" * 40,
        last_reviewed_head_sha="a" * 40,
        stop_reason="operation_failed",
        rounds=(
            _summary_round(
                0,
                "skip",
                classifications=(
                    FindingClassification(
                        finding_id="F1",
                        original_disposition=Disposition.FIX,
                        original_reason="bug",
                        final_disposition=Disposition.FIX,
                        decision_reason="fix it",
                    ),
                ),
                native_fix_ids=("F1",),
                native_fix_result="applied",
                implementation_started=True,
                push_succeeded=True,
                spec_path=tmp_path / "round-0-spec.md",
            ),
        ),
        disposition_counts=(DispositionCount(disposition=Disposition.FIX, count=1),),
    )

    rendered = _render_summary(tmp_path, summary)

    assert "最終round 0 の push 済み・未再レビューの Fix IDs: F1" in rendered
    assert "未対応Fix IDs: F1" not in rendered


@pytest.mark.parametrize(
    ("status_line", "accepted"),
    [
        (" 6d59e0c74efab56d66cf080ec81c7bab8d5b121d public (v0.6.0)", True),
        ("+6d59e0c74efab56d66cf080ec81c7bab8d5b121d public (v0.6.0-7-g6d59e0c)", True),
        ("-6d59e0c74efab56d66cf080ec81c7bab8d5b121d public", False),
        ("U6d59e0c74efab56d66cf080ec81c7bab8d5b121d public", False),
    ],
)
def test_public_target_accepts_a_checked_out_submodule_that_differs_from_the_gitlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status_line: str, accepted: bool
) -> None:
    import subprocess

    main_root = tmp_path / "parent"
    public_root = main_root / "public"
    public_root.mkdir(parents=True)

    def fake_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        outputs: dict[tuple[str, ...], str] = {
            (
                "config",
                "-f",
                ".gitmodules",
                "--get",
                "submodule.public.url",
            ): "https://github.com/usaturn/maatlog.git\n",
            ("submodule", "status", "--", "public"): status_line + "\n",
            ("rev-parse", "--show-toplevel"): f"{cwd}\n",
            ("remote", "get-url", "origin"): "https://github.com/usaturn/maatlog.git\n",
        }
        return subprocess.CompletedProcess(["git", *args], 0, outputs[args], "")

    monkeypatch.setattr(cli, "_git", fake_git)
    target = PullRequestTarget(repository=Repository.PUBLIC, number=160)

    if accepted:
        assert cli._resolve_target_root(target, main_root) == public_root.resolve()  # pyright: ignore[reportPrivateUsage]
    else:
        with pytest.raises(cli.RepoRootError):
            cli._resolve_target_root(target, main_root)  # pyright: ignore[reportPrivateUsage]


def test_unplanned_final_round_also_lists_the_previous_rounds_pushed_but_unreviewed_fixes(tmp_path: Path) -> None:
    summary = LoopSummary(
        context=_summary_context(1),
        status=LoopStatus.FAILED,
        rounds_completed=1,
        final_head_sha="b" * 40,
        last_reviewed_head_sha="a" * 40,
        stop_reason="review_failed",
        rounds=(
            _summary_round(
                0,
                "skip",
                classifications=(
                    FindingClassification(
                        finding_id="F1",
                        original_disposition=Disposition.FIX,
                        original_reason="bug",
                        final_disposition=Disposition.FIX,
                        decision_reason="fix it",
                    ),
                ),
                native_fix_ids=("F1",),
                native_fix_result="applied",
                implementation_started=True,
                push_succeeded=True,
                spec_path=tmp_path / "round-0-spec.md",
            ),
            _summary_round(1, "skip", stop_reason="review_failed"),
        ),
        disposition_counts=(DispositionCount(disposition=Disposition.FIX, count=1),),
    )

    rendered = _render_summary(tmp_path, summary)

    assert "最終round 1 の未対応Fix IDs: 不明（計画未完了）" in rendered
    assert "round 0 の push 済み・未再レビューの Fix IDs: F1" in rendered


def test_resume_finalization_is_rejected_without_loop_before_any_resources(
    runtime: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root, home = runtime

    def forbidden(_workspace: str) -> HerdrClient:
        raise AssertionError("ordinary mode must not create resources")

    code = _run(["482", "--resume-finalization", "saved-run"], root=root, home=home, make_client=forbidden)
    assert code == cli.EXIT_USAGE
    assert "--loop" in capsys.readouterr().err


def test_resume_cli_invokes_only_recovery_not_herdr_or_review_phases(
    runtime: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, home = runtime
    from tools.herdr_pr_review.loop_finalize_models import FinalizationResult, FinalizationStepStatus

    session = root / "session"
    session.mkdir()

    class Store:
        def __init__(self, _root: Path) -> None:
            self.session_dir = session
            self.common_dir = root / ".git"

        def ledger_path(self, run_id: str) -> Path:
            return session / f"{run_id}.json"

    def recovery(**kwargs: object) -> LoopSummary:
        assert kwargs["run_id"] == "saved-run"
        target = cast(PullRequestTarget, kwargs["target"])
        assert target == PullRequestTarget(repository=Repository.PARENT, number=482)
        return LoopSummary(
            context=LoopContext(
                run_id="recovered",
                round_number=0,
                phase=LoopPhase.REVIEW,
                repository=Repository.PARENT,
                pr_number=482,
                head_sha="a" * 40,
            ),
            status=LoopStatus.FAILED,
            rounds_completed=1,
            final_head_sha="a" * 40,
            finalization=FinalizationResult(
                target=target,
                reviewed_head_sha="a" * 40,
                merge_status=FinalizationStepStatus.SUCCEEDED,
                merge_sha="e" * 40,
                final_comment_status=FinalizationStepStatus.UNKNOWN,
            ),
            previous_run_id="saved-run",
        )

    def forbidden(*_args: object, **_kwargs: object):  # noqa: ANN202
        raise AssertionError("finalization-only recovery must not launch Herdr/review phases")

    def resolve(_cwd: Path) -> Path:
        return root

    monkeypatch.setattr(cli, "resolve_repo_root", resolve)
    monkeypatch.setattr(cli, "_resolve_source_root", lambda: root)
    monkeypatch.setattr(cli, "LoopStore", Store)
    monkeypatch.setattr(cli, "HerdrLoopPhases", forbidden)
    monkeypatch.setattr(cli, "resume_finalization", recovery, raising=False)
    code = _run(["482", "--loop", "--resume-finalization", "saved-run"], root=root, home=home, make_client=forbidden)
    assert code == cli.EXIT_LOOP_FAILED
    output = capsys.readouterr().out
    assert "merge=succeeded" in output and "final_comment=unknown" in output
    assert "saved-run" in output
