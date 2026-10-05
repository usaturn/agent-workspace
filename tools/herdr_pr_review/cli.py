"""herdr-pr-review の入口（#451）: PR の指定と環境を確かめ、run_review を実行して結果を表示する。

~/bin/herdr-pr-review（.devcontainer/herdr-pr-review.bash への symlink）から python -m で呼ばれる。
各ペインの cwd は、実行した場所にかかわらず親リポジトリのメインの作業ツリーにそろえる。
pr-review は親の main worktree の reviews/<owner>/<repo>/ に成果物を保存し、完了の検出もそこを見るためである。
終了コードは 0（通常は planning を起動、--loop では対応する Fix が残らず終了）、
1（レビューか planning の失敗。--loop では返さない）、2（入力の誤り）、3（herdr 外）、4（実行の失敗）、
5（--loop で上限後の最終 review/plan に Fix が残った）、6（--loop の失敗）、130（中断）。
表示には起動コマンドと origin の URL を含めない（秘密を含みうるため）。
"""

import argparse
import hashlib
import os
import re
import shlex
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from tools.herdr_pr_review.config import (
    CONFIG_TEMPLATE_PATH,
    ConfigError,
    ConfigNotFoundError,
    load_config,
    load_skill_syntax,
    resolve_config_path,
)
from tools.herdr_pr_review.herdr import (
    AgentExplanation,
    AgentInfo,
    AgentStatus,
    CreatedTab,
    HerdrClient,
    HerdrError,
    HerdrErrorCode,
    PaneInfo,
    SplitDirection,
    TabInfo,
)
from tools.herdr_pr_review.herdr_cli import CliHerdrClient
from tools.herdr_pr_review.instructions import TargetError, parse_target, tab_label
from tools.herdr_pr_review.loop import resume_finalization, run_loop
from tools.herdr_pr_review.loop_git import GitPrAdapter
from tools.herdr_pr_review.loop_github import GitHubFinalizationAdapter
from tools.herdr_pr_review.loop_models import (
    Disposition,
    EffectiveLoopSettings,
    LoopStatus,
    LoopSummary,
    one_line_detail,
    resolve_loop_settings,
)
from tools.herdr_pr_review.loop_phases import HerdrLoopPhases
from tools.herdr_pr_review.loop_store import LoopStore
from tools.herdr_pr_review.models import (
    Clock,
    HerdrPrReviewError,
    PullRequestTarget,
    ReviewConfig,
    RunConflictError,
    RunResult,
    RunStatus,
    SkillSyntax,
    SlotResult,
    SystemClock,
)
from tools.herdr_pr_review.orchestrator import run_review

PROG = "herdr-pr-review"
EXIT_OK = 0
EXIT_RUN_FAILED = 1
EXIT_USAGE = 2
EXIT_OUTSIDE_HERDR = 3
EXIT_FAILED = 4
EXIT_INTERRUPTED = 130
EXIT_LOOP_NO_ACTIONABLE = EXIT_OK
EXIT_LOOP_LIMIT = 5
EXIT_LOOP_FAILED = 6
HERDR_ENV_VAR = "HERDR_ENV"
WORKSPACE_ENV_VAR = "HERDR_WORKSPACE_ID"
README_SECTION = ".devcontainer/README.md の「PR レビューの一括起動（herdr-pr-review）」"
_NOTHING_CREATED = "何も作らずに停止しました"
_SUMMARIES = {
    RunStatus.PLANNING_STARTED: "全レビュアーが完了し、review-fix-planning を起動しました",
    RunStatus.REVIEW_FAILED: "完了しなかったレビュアーがあるため、review-fix-planning を起動していません",
    RunStatus.PLANNING_FAILED: "全レビュアーは完了しましたが、review-fix-planning を起動できませんでした",
}
_MANUAL_PLANNING_GUIDES = {  # planning を自動で起動しなかった状態だけ、手で始める手順を示す
    RunStatus.REVIEW_FAILED: (
        "review-fix-planning は自動では起動していません。"
        f"残りのレビューで planning を始める手順は {README_SECTION} を参照してください"
    ),
    RunStatus.PLANNING_FAILED: f"planning を手で始める手順は {README_SECTION} を参照してください",
}
_PARENT_ORIGIN = re.compile(
    r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)usaturn/maatlog-poc(?:\.git)?/?",
    re.IGNORECASE,
)

MakeClient = Callable[[str], HerdrClient]


class RepoRootError(HerdrPrReviewError):
    """親リポジトリのメインの作業ツリーを決められない。"""


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise RepoRootError(f"git を実行できません: {error.strerror or type(error).__name__}") from error


def resolve_repo_root(cwd: Path) -> Path:
    """親リポジトリのメインの作業ツリー。

    public/ の submodule の中なら superproject から、linked worktree の中ならメインの作業ツリーへ寄せる。
    公開側の linked worktree では submodule の最初の記録が gitdir（.git/modules/public）になるため、
    その checkout（public/）からもう一度たどる。
    """
    root = _main_worktree(cwd)
    checkout = _git(root, "rev-parse", "--show-toplevel")
    if checkout.returncode == 0 and (toplevel := Path(checkout.stdout.rstrip("\n"))) != root:
        root = _main_worktree(toplevel)
    origin = _git(root, "remote", "get-url", "origin")
    if origin.returncode != 0 or not _PARENT_ORIGIN.fullmatch(origin.stdout.strip()):
        # origin の URL は資格情報を含みうるため表示しない
        raise RepoRootError(f"親リポジトリ usaturn/maatlog-poc の checkout の中で実行してください: {root}")
    return root


def _main_worktree(cwd: Path) -> Path:
    """cwd の superproject（無ければ cwd）の作業ツリーの一覧の最初の記録。"""
    superproject = _git(cwd, "rev-parse", "--show-superproject-working-tree")
    if superproject.returncode != 0:
        raise RepoRootError(f"git の作業ツリーの中で実行してください: {cwd}")
    start = Path(superproject.stdout.rstrip("\n")) if superproject.stdout.strip() else cwd
    listing = _git(start, "worktree", "list", "--porcelain", "-z")
    if listing.returncode != 0:
        raise RepoRootError(f"作業ツリーの一覧を取得できません: {start}")
    fields = listing.stdout.split("\0\0", 1)[0].split("\0")  # 最初の記録がメインの作業ツリー
    if not fields[0].startswith("worktree ") or "bare" in fields[1:]:
        raise RepoRootError(f"メインの作業ツリーがありません: {start}")
    return Path(fields[0].removeprefix("worktree "))


def _may_have_created(error: HerdrError | KeyboardInterrupt) -> bool:
    """作成の操作が herdr 側で終わっている可能性がある失敗か。

    timeout、herdr が 0 で終了した後の応答の解釈の失敗、呼び出し中の中断が当たる。
    """
    if isinstance(error, KeyboardInterrupt):
        return True
    return error.code == HerdrErrorCode.TIMEOUT or error.exit_code == 0


class _TrackingClient:
    """HerdrClient を委譲し、作ったタブとペインの数を記録する。

    run_review の HerdrError が作成の前（事前確認）か後（タブ・ペインの作成）かを、表示で区別するためである。
    作成の呼び出しが _may_have_created の失敗で終わったものは、作られたかを確かめられなかったものとして記録する。
    """

    def __init__(self, inner: HerdrClient) -> None:
        self._inner = inner
        self.tab: TabInfo | None = None
        self.panes = 0
        self.unconfirmed_tab: str | None = None
        self.unconfirmed_panes = 0

    def leftovers(self) -> str:
        """作ったものの説明。外部の操作で閉じられることがあるため、残っているとは断定しない。"""
        if self.tab is None:
            if self.unconfirmed_tab is None:
                return _NOTHING_CREATED
            return (
                f"タブ {self.unconfirmed_tab} が作られたかを確かめられませんでした。"
                "herdr のタブを確認し、あれば閉じてください"
            )
        unconfirmed = (
            f"ほかに、作られたかを確かめられなかったペインが {self.unconfirmed_panes} 件あります。"
            if self.unconfirmed_panes
            else ""
        )
        return (
            f"このコマンドが作ったタブ {self.tab.label or '-'}（{self.tab.tab_id}）とペイン {self.panes} 件は"
            f"閉じていません（起動したエージェントも止めていません）。{unconfirmed}確認してから閉じてください"
        )

    def create_tab(self, *, label: str, cwd: Path) -> CreatedTab:
        try:
            created = self._inner.create_tab(label=label, cwd=cwd)
        except (HerdrError, KeyboardInterrupt) as error:
            if _may_have_created(error):
                self.unconfirmed_tab = label
            raise
        self.tab = created.tab
        self.panes += 1
        return created

    def list_tabs(self) -> tuple[TabInfo, ...]:
        return self._inner.list_tabs()

    def list_panes(self) -> tuple[PaneInfo, ...]:
        return self._inner.list_panes()

    def close_pane(self, pane_id: str) -> None:
        self._inner.close_pane(pane_id)

    def close_tab(self, tab_id: str) -> None:
        self._inner.close_tab(tab_id)

    def split_pane(self, pane_id: str, *, direction: SplitDirection, cwd: Path) -> PaneInfo:
        try:
            pane = self._inner.split_pane(pane_id, direction=direction, cwd=cwd)
        except (HerdrError, KeyboardInterrupt) as error:
            if _may_have_created(error):
                self.unconfirmed_panes += 1
            raise
        self.panes += 1
        return pane

    def run_in_pane(self, pane_id: str, command: str) -> None:
        self._inner.run_in_pane(pane_id, command)

    def read_pane(self, pane_id: str, *, lines: int) -> str:
        return self._inner.read_pane(pane_id, lines=lines)

    def list_agents(self) -> tuple[AgentInfo, ...]:
        return self._inner.list_agents()

    def get_agent(self, target: str, *, timeout_s: float | None = None) -> AgentInfo:
        return self._inner.get_agent(target, timeout_s=timeout_s)

    def explain_agent(self, target: str, *, timeout_s: float | None = None) -> AgentExplanation:
        return self._inner.explain_agent(target, timeout_s=timeout_s)

    def wait_agent(self, target: str, *, timeout_ms: int, until: AgentStatus | None = None) -> AgentInfo:
        return self._inner.wait_agent(target, timeout_ms=timeout_ms, until=until)

    def rename_agent(self, target: str, name: str) -> AgentInfo:
        return self._inner.rename_agent(target, name)

    def prompt_agent(self, target: str, text: str, *, timeout_ms: int) -> AgentInfo:
        return self._inner.prompt_agent(target, text, timeout_ms=timeout_ms)

    def notify(self, title: str, *, body: str) -> None:
        self._inner.notify(title, body=body)


def _error(message: str, code: int) -> int:
    print(f"{PROG}: {message}", file=sys.stderr, flush=True)
    return code


def _template_hint(repo_root: Path, config_path: Path) -> str:
    template = repo_root / CONFIG_TEMPLATE_PATH
    command = " ".join(
        [
            "mkdir -p",
            shlex.quote(str(config_path.parent)),
            "&& cp",
            shlex.quote(str(template)),
            shlex.quote(str(config_path)),
        ]
    )
    return f"雛形から作る場合は次を実行してください:\n  {command}"


def _broken_link_hint(config_path: Path) -> str:
    """個人設定の場所が壊れた symlink のときの案内。cp はリンクへ書き込まないため、コピーの手順は示さない。"""
    return (
        f"個人設定の場所は壊れた symlink です（リンク先: {config_path.readlink()}）。"
        "リンク先に個人設定を置くか、リンクを直してください"
    )


def run(
    argv: Sequence[str],
    *,
    env: Mapping[str, str],
    cwd: Path,
    home: Path,
    make_client: MakeClient,
    clock: Clock,
) -> int:
    """CLI の本体。結果を stdout、エラーを stderr に書き、終了コードを返す。"""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="herdr のタブに pr-review のエージェント群を起動し、全員の完了後に review-fix-planning を起動する",
    )
    parser.add_argument("pr", help="PR の指定（番号、#番号、owner/repo#番号、PR の URL）")
    parser.add_argument("--loop", action="store_true", help="レビューから修正・検証・PR 反映までを反復する")
    parser.add_argument("--max-iterations", type=_positive_integer, help="実装開始回数の上限（--loop が必要）")
    parser.add_argument("--hold-action", choices=("skip", "fix"), help="Hold 指摘の扱い（--loop が必要）")
    parser.add_argument(
        "--resume-finalization",
        metavar="RUN_ID",
        help="保存済み run のマージ・Issue 更新だけを復旧する（--loop が必要）",
    )
    try:
        args = parser.parse_args(list(argv))
    except SystemExit as stop:  # --help は 0、引数の誤りは 2
        return stop.code if isinstance(stop.code, int) else EXIT_USAGE
    if not args.loop and (args.max_iterations is not None or args.hold_action is not None):
        return _error("--max-iterations と --hold-action は --loop と一緒に指定してください", EXIT_USAGE)
    if args.resume_finalization is not None:
        if not args.loop:
            return _error("--resume-finalization は --loop と一緒に指定してください", EXIT_USAGE)
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", args.resume_finalization) is None:
            return _error("RUN_ID が不正です", EXIT_USAGE)
        if args.max_iterations is not None or args.hold_action is not None:
            return _error(
                "復旧では保存済み設定を使います。--max-iterations / --hold-action は指定できません", EXIT_USAGE
            )
    try:
        target = parse_target(args.pr)
    except TargetError as error:
        return _error(str(error), EXIT_USAGE)
    if env.get(HERDR_ENV_VAR) != "1":
        message = f"herdr のペインの中で実行してください（{HERDR_ENV_VAR}=1 ではありません）。{_NOTHING_CREATED}"
        return _error(message, EXIT_OUTSIDE_HERDR)
    workspace_id = env.get(WORKSPACE_ENV_VAR, "")
    if not workspace_id.strip():
        message = f"{WORKSPACE_ENV_VAR} が設定されていません。herdr のペインの中で実行してください"
        return _error(message, EXIT_OUTSIDE_HERDR)
    try:
        repo_root = resolve_repo_root(cwd)
    except RepoRootError as error:
        return _error(str(error), EXIT_USAGE)
    config_path = cwd / resolve_config_path(env, home=home)  # 相対パスは cwd 基準、絶対パスはそのまま
    try:
        config = load_config(config_path)
    except ConfigNotFoundError as error:
        hint = _broken_link_hint(config_path) if config_path.is_symlink() else _template_hint(repo_root, config_path)
        return _error(f"{error}\n{hint}", EXIT_USAGE)
    except ConfigError as error:  # 連鎖した ValidationError は起動コマンドを含むため、str だけを示す
        return _error(str(error), EXIT_USAGE)
    try:
        syntax = load_skill_syntax()
    except ConfigError as error:
        return _error(str(error), EXIT_FAILED)
    loop_setup: tuple[EffectiveLoopSettings, Path, Path] | None = None
    if args.loop:
        try:
            settings = resolve_loop_settings(
                config.loop,
                max_iterations=args.max_iterations,
                hold_action=args.hold_action,
            )
            source_root = _resolve_source_root()
            target_root = _resolve_target_root(target, repo_root)
            loop_setup = (settings, source_root, target_root)
        except (RepoRootError, ValueError) as error:
            return _error(str(error), EXIT_USAGE)
    if loop_setup is not None and args.resume_finalization is not None:
        settings, source_root, target_root = loop_setup
        return _run_loop(
            target,
            config,
            syntax,
            None,
            settings=settings,
            source_root=source_root,
            main_root=repo_root,
            target_root=target_root,
            clock=clock,
            resume_run_id=args.resume_finalization,
        )
    try:
        herdr = _TrackingClient(make_client(workspace_id))
    except ValueError as error:
        return _error(f"{WORKSPACE_ENV_VAR} の値を使えません: {error}", EXIT_OUTSIDE_HERDR)
    if loop_setup is not None:
        settings, source_root, target_root = loop_setup
        return _run_loop(
            target,
            config,
            syntax,
            herdr,
            settings=settings,
            source_root=source_root,
            main_root=repo_root,
            target_root=target_root,
            clock=clock,
        )
    return _review(target, config, syntax, herdr, repo_root=repo_root, clock=clock)


def _positive_integer(value: str) -> int:
    if re.fullmatch(r"[0-9]+", value) is None or int(value) < 1:
        raise argparse.ArgumentTypeError("正の整数を指定してください")
    return int(value)


def _resolve_source_root() -> Path:
    """Bind private worker helper code to this trusted source checkout, not the agent launch cwd."""
    root = Path(__file__).resolve().parents[2]
    actual = _git(root, "rev-parse", "--show-toplevel")
    origin = _git(root, "remote", "get-url", "origin")
    if actual.returncode or Path(actual.stdout.rstrip("\n")).resolve() != root:
        raise RepoRootError("herdr-pr-review の実行元 checkout を検証できません")
    if origin.returncode or _PARENT_ORIGIN.fullmatch(origin.stdout.strip()) is None:
        raise RepoRootError("herdr-pr-review の実行元が親リポジトリではありません")
    return root


def _resolve_target_root(target: PullRequestTarget, main_root: Path) -> Path:
    """Resolve the PR repository to the parent checkout or its registered public submodule."""
    if target.repository.value == "usaturn/maatlog-poc":
        return main_root
    expected_url = "https://github.com/usaturn/maatlog.git"
    gitmodules = _git(main_root, "config", "-f", ".gitmodules", "--get", "submodule.public.url")
    status = _git(main_root, "submodule", "status", "--", "public")
    public_root = main_root / "public"
    if (
        gitmodules.returncode
        or gitmodules.stdout.strip() != expected_url
        or status.returncode
        # " " and "+" are both initialized checkouts; "+" only means HEAD differs from the parent's gitlink,
        # which is the normal state here because the gitlink moves only at checkpoints.
        or status.stdout[:1] not in {" ", "+"}
        or public_root.is_symlink()
        or not public_root.is_dir()
    ):
        raise RepoRootError("公開リポジトリ usaturn/maatlog の登録済み public checkout を検証できません")
    actual = _git(public_root, "rev-parse", "--show-toplevel")
    origin = _git(public_root, "remote", "get-url", "origin")
    if (
        actual.returncode
        or Path(actual.stdout.rstrip("\n")).resolve() != public_root.resolve()
        or origin.returncode
        or _PUBLIC_ORIGIN.fullmatch(origin.stdout.strip()) is None
    ):
        raise RepoRootError("公開リポジトリ public checkout の root または origin が一致しません")
    return public_root.resolve(strict=True)


_PUBLIC_ORIGIN = re.compile(
    r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)usaturn/maatlog(?:\.git)?/?",
    re.IGNORECASE,
)


def _run_loop(
    target: PullRequestTarget,
    config: ReviewConfig,
    syntax: SkillSyntax,
    herdr: _TrackingClient | None,
    *,
    settings: EffectiveLoopSettings,
    source_root: Path,
    main_root: Path,
    target_root: Path,
    clock: Clock,
    resume_run_id: str | None = None,
) -> int:
    """Run the opt-in state machine; its Git adapter owns all PR publication."""
    print(
        f"{target.repository.value}#{target.number} の PR 修正ループを開始します。"
        f"max_iterations={settings.max_iterations} ({settings.max_iterations_provenance.value}), "
        f"hold_action={settings.hold_action} ({settings.hold_action_provenance.value})。",
        flush=True,
    )
    store: LoopStore | None = None
    try:
        store = LoopStore(main_root)
        # LoopStore.finish() discovers run logs only under logs/, including verification logs left by a failure.
        log_directory = store.session_dir / "logs"
        log_directory.mkdir(exist_ok=True)
        git = GitPrAdapter(
            target_root,
            verification_timeout_seconds=config.review_timeout_seconds,
            log_directory=log_directory,
        )
        github = GitHubFinalizationAdapter(target_root)
        if resume_run_id is not None:
            summary = resume_finalization(run_id=resume_run_id, target=target, git=git, github=github, store=store)
        else:
            assert herdr is not None
            phases = HerdrLoopPhases(
                herdr=herdr,
                clock=clock,
                config=config,
                syntax=syntax,
                code_root=source_root,
                main_root=main_root,
                store=store,
            )
            summary = run_loop(
                target=target, settings=settings, phases=phases, git=git, store=store, github=github, clock=clock
            )

    except KeyboardInterrupt:
        session = "" if store is None else f" セッション: {store.session_dir}"
        return _error(f"PR 修正ループを中断しました。記録と所有資源を確認してください。{session}", EXIT_INTERRUPTED)
    except (HerdrError, HerdrPrReviewError, OSError, ValueError) as error:
        detail = str(error) or type(error).__name__
        suffix = "" if store is None else f"\nセッション: {store.session_dir}"
        return _error(f"PR 修正ループを開始・完了できませんでした: {detail}{suffix}", EXIT_LOOP_FAILED)
    print(format_loop_summary(summary, store=store, target=target), flush=True)
    return _loop_exit_code(summary)


def _loop_exit_code(summary: LoopSummary) -> int:
    if summary.status is LoopStatus.FAILED:
        return EXIT_LOOP_FAILED
    if summary.status is LoopStatus.STOPPED:
        return EXIT_LOOP_LIMIT if summary.stop_reason == "max_iterations" else EXIT_LOOP_FAILED
    return EXIT_LOOP_NO_ACTIONABLE


def format_loop_summary(summary: LoopSummary, *, store: LoopStore, target: PullRequestTarget) -> str:
    """Render effective policy, actual/reviewed HEADs, remaining findings, and durable resources."""
    reasons = {
        "no_actionable_fixes": "対応する Fix が残っていません（Skip / Resolved の判断は分類数を参照）",
        "max_iterations": "実装開始回数の上限に達しました。上限到達後のレビューも完了しています",
    }
    settings = summary.settings
    max_iterations = (
        "不明" if settings is None else f"{settings.max_iterations} ({settings.max_iterations_provenance.value})"
    )
    hold_action = "不明" if settings is None else f"{settings.hold_action} ({settings.hold_action_provenance.value})"
    status_text = summary.stop_reason or summary.status.value
    lines = [
        f"結果: {summary.status.value} / 終了理由: {status_text} — "
        f"{reasons.get(status_text, summary.detail or status_text)}",
        f"実装開始: {summary.implementation_starts}/{max_iterations.split(' ', 1)[0]}、"
        f"完了 round: {summary.rounds_completed}",
        f"設定: max_iterations={max_iterations}、hold_action={hold_action}",
        f"レビュー済み HEAD: {summary.last_reviewed_head_sha or '未確認'} / "
        f"実際の最終 HEAD: {summary.final_head_sha or '未確認'}",
        f"最終レビュー完了: {'yes' if summary.final_review_completed else 'no'}",
    ]
    if summary.previous_run_id is not None:
        lines.append(f"最終処理だけの復旧: prior run={summary.previous_run_id}; new run={summary.context.run_id}")
    finalization = summary.finalization
    if finalization is not None:
        lines.append(
            f"最終処理: comment={finalization.comment_status.value}"
            f"; verification={finalization.verification_status.value}"
            f"; merge={finalization.merge_status.value}"
            f"; linked-Issues={finalization.links_status.value}"
            f"; final_comment={finalization.final_comment_status.value}"
        )
        lines.append(f"マージ commit: {finalization.merge_sha or '未確認'}")
        if finalization.links_status.value == "succeeded" and not finalization.issues:
            lines.append("明示的に関連付けられた Issue: なし")
        for issue in finalization.issues:
            lines.append(
                f"- Issue {issue.reference.url}: state={issue.previous_state or 'unknown'}→{issue.state or 'unknown'}"
                f"; comment={issue.comment_status.value}"
                f"; close={issue.close_status.value}; {one_line_detail(issue.detail)}"
            )
        lines.append(
            f"復旧コマンド: herdr-pr-review {target.repository.value}#{target.number}"
            f" --loop --resume-finalization {summary.context.run_id}"
        )
        for result in finalization.verification_results:
            lines.append(
                f"最終検証: {result.argv!r} -> returncode={result.returncode}"
                f"; stdout_log={result.stdout_log}"
                f"; stderr_log={result.stderr_log}"
            )
    totals = {item.disposition: item.count for item in summary.disposition_counts}
    cumulative_counts = (
        ", ".join(
            f"{disposition.value.capitalize()}={totals.get(disposition, 0)}"
            for disposition in Disposition
            if totals.get(disposition, 0)
        )
        or "なし"
    )
    native_applied = sum(len(item.native_fix_ids) for item in summary.rounds if item.native_fix_result == "applied")
    hold_applied = sum(len(item.hold_fix_ids) for item in summary.rounds if item.hold_fix_result == "applied")
    lines.append(
        f"累積分類数（各 round の延べ数。最終残件とは別）: {cumulative_counts}; "
        f"実装対象の累積結果: nativeFix={native_applied}, HoldFix={hold_applied}"
    )
    final_round = summary.rounds[-1] if summary.rounds else None
    if final_round is not None and final_round.spec_path is None:
        lines.append(f"最終round {final_round.round_number} の指摘分類: 不明（計画未完了）")
        lines.append(f"最終round {final_round.round_number} の未対応Fix IDs: 不明（計画未完了）")
        previous = summary.rounds[-2] if len(summary.rounds) >= 2 else None
        if previous is not None and previous.push_succeeded:
            pushed_ids = ", ".join((*previous.native_fix_ids, *previous.hold_fix_ids)) or "なし"
            lines.append(f"round {previous.round_number} の push 済み・未再レビューの Fix IDs: {pushed_ids}")
    elif final_round is not None:
        outstanding = tuple(
            finding for finding in final_round.classifications if finding.final_disposition is Disposition.FIX
        )
        lines.append(f"最終round {final_round.round_number} の指摘分類:")
        for finding in final_round.classifications:
            if finding.final_disposition is Disposition.FIX:
                finding_kind = "nativeFix" if finding.original_disposition is Disposition.FIX else "HoldFix"
            elif finding.original_disposition is Disposition.HOLD and finding.final_disposition is Disposition.SKIP:
                finding_kind = "HoldSkip"
            else:
                finding_kind = finding.final_disposition.value.capitalize()
            lines.append(
                f"- {finding.finding_id}: {finding.original_disposition.value}→{finding.final_disposition.value} "
                f"({finding_kind}) — {one_line_detail(finding.original_reason)} / "
                f"{one_line_detail(finding.decision_reason)}"
            )
        remaining_ids = ", ".join(finding.finding_id for finding in outstanding) or "なし"
        if final_round.push_succeeded:
            lines.append(f"最終round {final_round.round_number} の push 済み・未再レビューの Fix IDs: {remaining_ids}")
        else:
            lines.append(f"最終round {final_round.round_number} の未対応Fix IDs: {remaining_ids}")
    for record in summary.rounds:
        lines.append(
            f"- round {record.round_number}: HEAD={record.head_sha}; "
            f"nativeFix={len(record.native_fix_ids)} ({record.native_fix_result}), "
            f"holdFix={len(record.hold_fix_ids)} ({record.hold_fix_result}), "
            f"Skip={sum(item.final_disposition is Disposition.SKIP for item in record.classifications)}, "
            f"Resolved={sum(item.final_disposition is Disposition.RESOLVED for item in record.classifications)}, "
            f"commit={'yes' if record.commit_sha else 'no'}, push={'yes' if record.push_succeeded else 'no'}"
        )
        for result in record.verification_results:
            stdout_log = "inline output" if result.stdout_log is None else str(result.stdout_log)
            stderr_log = "inline output" if result.stderr_log is None else str(result.stderr_log)
            returncode = "unknown" if result.returncode is None else str(result.returncode)
            lines.append(
                f"  verification: {result.argv!r} -> returncode={returncode}; "
                f"stdout_log={stdout_log}; stderr_log={stderr_log}"
            )
    lines.extend((f"Spec: {_path_list(summary.spec_paths)}", f"ログ: {_path_list(summary.log_paths)}"))
    lines.append(f"セッション: {store.session_dir}")
    lines.append(f"台帳: {store.ledger_path(summary.context.run_id)}")
    key = hashlib.sha256(f"{target.repository.value}#{target.number}".encode()).hexdigest()
    lock_root = store.common_dir / "herdr-pr-review" / "locks"
    lines.append(f"排他ロック: {lock_root / f'{key}.lock'}")
    owner_path = lock_root / f"{key}.owner.json"
    if owner_path.exists():
        lines.append(f"保持中の所有者記録: {owner_path}")
    if summary.retained_worktrees:
        lines.append("保持した worktree: " + ", ".join(map(str, summary.retained_worktrees)))
    resources = store.session_dir / "resources" / summary.context.run_id
    if resources.exists():
        lines.append(f"Herdr 所有資源記録: {resources}")
    if summary.detail:
        lines.append(f"詳細: {summary.detail}")
    return "\n".join(lines)


def _path_list(paths: tuple[Path, ...]) -> str:
    return ", ".join(map(str, paths)) if paths else "なし"


def _review(
    target: PullRequestTarget,
    config: ReviewConfig,
    syntax: SkillSyntax,
    herdr: _TrackingClient,
    *,
    repo_root: Path,
    clock: Clock,
) -> int:
    print(
        f"{target.repository.value}#{target.number} のレビューを始めます"
        f"（タブ {tab_label(target)}、レビュアー {len(config.reviewers)} 件、作業ツリー {repo_root}）。"
        f"レビュー待ちの上限は {config.review_timeout_seconds} 秒です。"
        "進行は herdr の通知で知らせます（Ctrl-C で中断）",
        flush=True,
    )
    try:
        result = run_review(target, config, syntax, herdr, repo_root=repo_root, clock=clock)
        print(format_result(result, repo_root=repo_root), flush=True)  # 表示中の中断も、作ったものを示す
    except KeyboardInterrupt:
        return _error(f"中断しました。{herdr.leftovers()}", EXIT_INTERRUPTED)
    except RunConflictError as error:
        return _error(f"{error}。前回のタブとエージェントを閉じてから再実行してください", EXIT_FAILED)
    except HerdrError as error:
        message = f"herdr の操作{_operation(error)}に失敗したため停止しました: {error}\n{herdr.leftovers()}"
        return _error(message, EXIT_FAILED)
    except HerdrPrReviewError as error:  # ArtifactError（成果物の場所を読めない）など
        return _error(f"{error}\n{herdr.leftovers()}", EXIT_FAILED)
    return EXIT_OK if result.status is RunStatus.PLANNING_STARTED else EXIT_RUN_FAILED


def _operation(error: HerdrError) -> str:
    """失敗した herdr のサブコマンド（例 pane split）。argv が無ければ空。ID や値は含めない。"""
    words = error.argv[1:3]
    return f"（{' '.join(words)}）" if len(words) == 2 else ""


def format_result(result: RunResult, *, repo_root: Path) -> str:
    """run_review の結果の表示。起動コマンドは含めず、位置（r1 など）で個人設定と対応させる。"""
    lines = [
        f"結果: {result.status.value}（{_SUMMARIES[result.status]}）",
        f"タブ: {tab_label(result.target)}（{result.tab_id}）",
    ]
    slots = [*result.reviewers, *([] if result.planner is None else [result.planner])]
    lines.extend(_format_slot(slot, repo_root) for slot in slots)
    if (guide := _MANUAL_PLANNING_GUIDES.get(result.status)) is not None:
        lines.append(guide)
    return "\n".join(lines)


def _format_slot(slot: SlotResult, repo_root: Path) -> str:
    label = "planner" if slot.position is None else f"r{slot.position}"
    line = (
        f"- {label}: {slot.status.value}"
        f"（種別 {slot.kind or '-'}、エージェント {slot.agent_name or '-'}、ペイン {slot.pane_id or '-'}）"
    )
    if slot.artifact is not None:
        line += f" 成果物 {_relative(slot.artifact, repo_root)}"
    if slot.detail:
        detail = _printable(_hide_command(slot.detail, slot.command, label))
        line += "".join(f"\n    {part}" for part in detail.split("\n"))
    return line


def _hide_command(text: str, command: str, label: str) -> str:
    """起動コマンドを位置の表記にする。InstructionError の文言（repr）と、空白で区切られた形に限る。

    後者はペインの出力の末尾にあるプロンプトの行を想定する。部分文字列では置き換えない。
    短いコマンドが、それを含む別の語やパス（エラーの文言など）を壊すためである。
    """
    placeholder = f"<{label} の起動コマンド>"
    text = text.replace(repr(command), placeholder)
    return re.sub(rf"(?<!\S){re.escape(command)}(?!\S)", lambda _match: placeholder, text)


def _relative(path: Path, root: Path) -> str:
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def _printable(text: str) -> str:
    """改行以外の制御文字を \\x1b の形にする。ペインの出力の末尾を端末へそのまま書かないため。"""
    return "".join(
        char if char == "\n" or unicodedata.category(char) != "Cc" else f"\\x{ord(char):02x}" for char in text
    )


def main(argv: Sequence[str] | None = None) -> int:
    """実際の環境（os.environ・cwd・HOME・herdr・実時間）で run を実行する。"""
    try:
        return run(
            sys.argv[1:] if argv is None else argv,
            env=os.environ,
            cwd=Path.cwd(),
            home=Path.home(),
            make_client=_cli_client,
            clock=SystemClock(),
        )
    except KeyboardInterrupt:  # run_review の前の中断。run_review の中の中断は run が扱う
        return _error(f"中断しました。{_NOTHING_CREATED}", EXIT_INTERRUPTED)


def _cli_client(workspace_id: str) -> HerdrClient:
    return CliHerdrClient(workspace_id=workspace_id)
