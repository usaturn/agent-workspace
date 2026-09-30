"""herdr-pr-review の入口（#451）: PR の指定と環境を確かめ、run_review を実行して結果を表示する。

~/bin/herdr-pr-review（.devcontainer/herdr-pr-review.bash への symlink）から python -m で呼ばれる。
各ペインの cwd は、実行した場所にかかわらず親リポジトリのメインの作業ツリーにそろえる。
pr-review はペインの toplevel に成果物を保存し、linked worktree には public/ が無いためである。
終了コードは 0（planning を起動）、1（レビューか planning の失敗）、2（入力の誤り）、3（herdr 外）、
4（実行の失敗）、130（中断）。
表示には起動コマンドと origin の URL を含めない（秘密を含みうるため）。
"""

import argparse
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

    def get_agent(self, target: str) -> AgentInfo:
        return self._inner.get_agent(target)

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
    try:
        args = parser.parse_args(list(argv))
    except SystemExit as stop:  # --help は 0、引数の誤りは 2
        return stop.code if isinstance(stop.code, int) else EXIT_USAGE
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
    try:
        herdr = _TrackingClient(make_client(workspace_id))
    except ValueError as error:
        return _error(f"{WORKSPACE_ENV_VAR} の値を使えません: {error}", EXIT_OUTSIDE_HERDR)
    return _review(target, config, syntax, herdr, repo_root=repo_root, clock=clock)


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
