"""Issue #1287: レビュー修正の収束の仕組み（親 #1281）の基準確認を、通しで実行するスクリプト。

`pr-review-fix-loop` の helper（`loop.py`）を、`tests/conftest.py` の部品（一時の親 repo・bare remote・偽の gh）で
in-process に動かし、親 #1281 の受け入れ条件の表の「観察できる結果」を、シナリオごとに入口 2 つ × 司令塔の
ランタイム 2 つの 4 通りで観測する。ネットワーク・実在の GitHub・親の `reviews/` には触れない。Herdr も操作しない。

期待値は親 #1281 の表の「観察できる結果」から決め、確認ごとに親の行を `rows` に書く。helper の定数や文言を写して
比べず、観測する値の名前は helper の出力のキーを使う。helper の挙動が親の表と食い違ったときは期待を緩めず、
その確認を `failed` のまま残す。

使い方（ワークスペースの checkout の root で）::

    uv run --project tools/devenv --locked python \\
        .agents/skills/pr-review-fix-loop/evals/convergence-1281/convergence_baseline.py \\
        run --output <存在しない出力ディレクトリ> [--scenario <id> ...]

終了コード: 0 = すべての確認が passed、1 = failed が 1 件以上、2 = 入力の誤り（`--output` が既にある場合を含む）。
tool root はこのファイルの置き場所から決める（cwd や固定のパスは使わない）ので、別の checkout にコピーした
スクリプトではなく、その checkout の中のスクリプトを実行すれば、その checkout の helper を読む。

実起動の調査（司令塔が実際の担当を起動する確認）につなぐ 2 段の入口（`run` の全件には含めない）::

    ... convergence_baseline.py live prepare --output <dir> [--entrance single|issue] \\
        [--controller-runtime claude-code|pi]
    ... convergence_baseline.py live finish --output <dir> [--structural-fix]

`prepare` は必須の Fix が 3 回続いて tally が初回調査の開始を返したところで止まり、`<dir>/live/handoff.json` に続きに
要る値と偽の gh の状態、prepare を実行した checkout の SHA・未 commit の変更の有無を書く。司令塔が `request_dir` の
依頼を作り、実際の CLI（`loop.py investigation --mark ...`）で調査の状態を記録した後、`finish` が `run.json` の調査の
状態を読んで続きを実行し、`<dir>/live/results.json` に書く（`prepare_tool_sha`・`prepare_dirty` は prepare の
checkout、`tool_sha`・`dirty` は finish の checkout）。`finish` は調査の状態を書き換えず、`result.json`・
`verdict.json` も書かない。

構造修正と延長の経路は、司令塔が構造修正として採用した Fix があるときだけ `--structural-fix` で指定する（裁定の全体の
decision や調査の推奨からは推測しない）。調査が終端で停止確認済みでない間は、何も進めず
`<dir>/live/finish-blocked.json` に診断を書いて終了コード 1 で終わり、`results.json` は書かない（調査を記録した後、
同じ引数で実行し直せる）。失敗・期限切れ・起動不能の調査に `--structural-fix` を付けると、何も進めず終了コード 2 で
終わる。
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, field_validator

# helper の読み込みで __pycache__ を checkout に残さない。Herdr のペインの名前は実在のセッションの状態なので、
# start が変えないように外す。GIT_* は git -C の対象を上書きするので外す
sys.dont_write_bytecode = True
for _name in ("HERDR_ENV", "HERDR_PANE_ID", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
    os.environ.pop(_name, None)

# .agents/skills/pr-review-fix-loop/evals/convergence-1281/<このファイル> から数えて 5 つ上が tool root
TOOL_ROOT = Path(__file__).resolve().parents[5]
SKILL_DIR = TOOL_ROOT / ".agents/skills/pr-review-fix-loop"
CONFTEST_PATH = SKILL_DIR / "tests/conftest.py"
ISSUE_BUDGET = TOOL_ROOT / ".agents/scripts/issue_budget.py"
RUN_RECORD = TOOL_ROOT / ".agents/skills/issue-to-pr/scripts/run_record.py"
FINALIZE_PATH = TOOL_ROOT / ".agents/skills/review-fix-planning/scripts/finalize.py"

Entrance = Literal["single", "issue"]
ControllerRuntime = Literal["claude-code", "pi"]
ENTRANCES: tuple[Entrance, ...] = ("single", "issue")
RUNTIMES: tuple[ControllerRuntime, ...] = ("claude-code", "pi")

# 入口 issue の start に渡す Issue 番号と、延長の検証の入口
# （tests/test_loop_cycle_limit.py の _write_projects_toml と同じ）
ISSUE_NUMBER = 1287
VERIFY_ENTRY = "./scripts/ci/verify-devenv.sh"
VERIFY_ARGV: list[str] = [VERIFY_ENTRY]
# 作り直しの前の run を閉じるときの理由と、連鎖に記録する失敗の分類（<分類>:<対象>:<要点>）
ABORT_REASON = "external: 基準確認のシナリオが run を作り直すために閉じる\n（日本語の理由）"
CHAIN_SIGNATURE = "loop:review:head_moved"
# issue-to-pr の ledger の予算（SKILL.md 5 章の issue_budget.py start と同じ形）
BUDGET_MINUTES = 720


class ScriptError(Exception):
    """スクリプトの呼び出しの誤り、または helper の出力が確認の前提を満たさない。"""


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ScriptError(f"{path} を読み込めない")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _require_checkout() -> None:
    if not CONFTEST_PATH.is_file():
        print(f"{CONFTEST_PATH} が無い。ワークスペースの checkout の中のスクリプトを実行する", file=sys.stderr)
        raise SystemExit(2)


_require_checkout()
CONFTEST: Any = _load_module("convergence_baseline_conftest", CONFTEST_PATH)
LOOP: Any = CONFTEST.LOOP
KIT: Any = CONFTEST.Kit()
if Path(LOOP.HELPER).resolve() != SKILL_DIR / "scripts/loop.py":
    print(f"loop.py の場所が tool root と食い違う: {LOOP.HELPER}", file=sys.stderr)
    raise SystemExit(2)
# 最終化の実際の helper。この checkout の finalize.py を読む（偽にするのは gh の呼び出しだけ）
FINALIZE: Any = _load_module("convergence_baseline_finalize", FINALIZE_PATH)


# --- 結果の記録 ---------------------------------------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Check(_Strict):
    """1 つの確認。rows は親 #1281 の行番号（`"1"`）か、`"記録"`・`"反例: …"`。"""

    scenario: str
    rows: list[str]
    entrance: Entrance
    controller_runtime: ControllerRuntime
    check: str
    expected: str
    observed: str
    status: Literal["passed", "failed"]


class Results(_Strict):
    # 結果を集計した checkout の SHA と、未 commit の変更の有無
    tool_sha: str
    dirty: bool
    # live finish の結果だけ: live prepare を実行した checkout の SHA と未 commit の変更の有無。手渡しの確認のうち
    # prepare で実行したものは、この SHA の checkout の結果である（tool_sha は finish 時点）。run の結果では null
    prepare_tool_sha: str | None = None
    prepare_dirty: bool | None = None
    python: str
    started_at: str
    finished_at: str
    checks: list[Check]


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def describe_error(error: BaseException) -> str:
    """例外の種類と文言。LoopError は終了コードと stage も書く。"""
    code = getattr(error, "code", None)
    stage = getattr(error, "stage", None)
    if isinstance(code, int) and isinstance(stage, str):
        return f"{type(error).__name__}: code={code} stage={stage}: {error}"
    return f"{type(error).__name__}: {error}"


# --- シナリオ 1 回（入口 × ランタイム）の状態 ----------------------------------------------------------------------


@dataclass
class Context:
    scenario: str
    root: Path
    env: Any
    entrance: Entrance
    controller_runtime: ControllerRuntime
    checks: list[Check]
    work: Path
    ledger: Path | None = None
    chain: Path | None = None
    marker: tuple[list[str], str, str] | None = None
    last_start: dict[str, Any] = field(default_factory=dict[str, Any])
    pushes: int = 0
    # 確認済みの一覧に書く findings（None なら書かない。report-real-records だけが設定する）
    verified_findings: list[dict[str, Any]] | None = None

    @property
    def controller_model(self) -> str | None:
        """claude-code はモデルを申告し、pi は申告しない（pi-unobserved として記録される）。"""
        return str(CONFTEST.PLANNER_MODEL) if self.controller_runtime == "claude-code" else None

    @property
    def controller(self) -> dict[str, str]:
        """判断の記録の planner に書く司令塔（run.json の controller の runtime・model）。"""
        model = self.controller_model or f"{self.controller_runtime}-unobserved"
        return {"runtime": self.controller_runtime, "model": model}

    def mark(self, rows: Sequence[str], check: str, expected: str) -> None:
        """これから行う操作が何の確認の途中か。例外が起きたら、その確認を failed にする。"""
        self.marker = (list(rows), check, expected)

    def expect(self, rows: Sequence[str], check: str, expected: str, observed: Any, ok: bool) -> None:
        self.checks.append(
            Check(
                scenario=self.scenario,
                rows=list(rows),
                entrance=self.entrance,
                controller_runtime=self.controller_runtime,
                check=check,
                expected=expected,
                observed=_text(observed),
                status="passed" if ok else "failed",
            )
        )
        self.marker = None

    def expect_equal(self, rows: Sequence[str], check: str, expected: Any, observed: Any) -> None:
        self.expect(rows, check, _text(expected), observed, expected == observed)

    def guarded(self, action: Callable[[], None]) -> None:
        """action の例外を、進行中の確認の failed として記録して、その 1 回の残りを飛ばす。"""
        try:
            action()
        except Exception as error:
            rows, check, expected = self.marker or ([], "シナリオの進行", "例外なく進む")
            self.marker = None
            self.checks.append(
                Check(
                    scenario=self.scenario,
                    rows=rows,
                    entrance=self.entrance,
                    controller_runtime=self.controller_runtime,
                    check=check,
                    expected=expected,
                    observed=describe_error(error),
                    status="failed",
                )
            )

    def fork(self, name: str) -> Context:
        """別の root で同じ入口・ランタイムの状態を新しく作る（結果の記録は共有する）。"""
        return make_context(self.scenario, self.root / name, self.entrance, self.controller_runtime, self.checks)


def build_env(root: Path) -> Any:
    """tests/conftest.py の env 固定具と同じ組み立てに、延長の検証の入口の projects.toml を足す。

    env は fixture なので直接呼べない。同じ手順をここに置く（偽の gh・bare remote・親 repo の部品は conftest のもの）。
    """
    root.mkdir(parents=True, exist_ok=True)
    parent = root / "parent"
    CONFTEST.init_repo(parent)
    CONFTEST.git(parent, "remote", "add", "origin", f"https://github.com/{CONFTEST.REPOSITORY}.git")
    (parent / ".gitignore").write_text("/reviews/\n", encoding="utf-8")
    (parent / "README.md").write_text("tool root\n", encoding="utf-8")
    CONFTEST.git(parent, "add", ".gitignore", "README.md")
    CONFTEST.git(parent, "commit", "-qm", "tool root")
    remote = root / "pr.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    work = root / "pr-work"
    CONFTEST.init_repo(work)
    (work / "change.txt").write_text("base\n", encoding="utf-8")
    CONFTEST.git(work, "add", "change.txt")
    CONFTEST.git(work, "commit", "-qm", "base")
    CONFTEST.git(work, "push", "-q", str(remote), "HEAD:refs/heads/main")
    CONFTEST.git(work, "switch", "-q", "-c", "feature")
    tmp_root = root / "tmp"
    tmp_root.mkdir()
    gh = CONFTEST.FakeGitHub(remote)
    environment = CONFTEST.LoopEnv(
        root=root,
        parent=parent,
        remote=remote,
        work=work,
        tmp_root=tmp_root,
        github=LOOP.GitHub(gh.runner),
        gh=gh,
    )
    environment.push("PR の変更")
    (root / "agent-runner.toml").write_text(CONFTEST.TEST_TEMPLATE, encoding="utf-8")
    # 延長の検証の入口。loop.py が tool root（この親 repo）の projects.toml から読む
    (parent / "projects.toml").write_text(
        "schema_version = 1\n"
        '[workspace]\nrepo = "usaturn/agent-workspace"\nverify = "./scripts/ci/verify-devenv.sh"\n'
        f'[projects.poc]\nrepo = "{CONFTEST.REPOSITORY}"\nverify = "{VERIFY_ENTRY}"\n',
        encoding="utf-8",
    )
    return environment


def _run_checked(argv: Sequence[str]) -> str:
    # 子プロセスの Python も、tool root に __pycache__ を残さない
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(list(argv), capture_output=True, text=True, check=False, cwd=TOOL_ROOT, env=environment)
    if result.returncode != 0:
        label = " ".join(Path(argv[1]).name if index == 1 else str(item) for index, item in enumerate(argv[1:], 1))
        raise ScriptError(
            f"{label} が終了コード {result.returncode} で終わった: "
            f"{result.stdout.strip()[:800]} {result.stderr.strip()[:400]}"
        )
    return result.stdout


def _run_json(argv: Sequence[str]) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(_run_checked(argv))
    return loaded


def make_context(
    scenario: str, root: Path, entrance: Entrance, controller_runtime: ControllerRuntime, checks: list[Check]
) -> Context:
    root.mkdir(parents=True, exist_ok=False)
    work = root / "work"
    work.mkdir()
    context = Context(
        scenario=scenario,
        root=root,
        env=build_env(root / "env"),
        entrance=entrance,
        controller_runtime=controller_runtime,
        checks=checks,
        work=work,
    )
    if entrance == "issue":
        # issue-to-pr の入口。その回の一時のパスに、実際の issue_budget.py start で ledger を作る
        context.ledger = work / "budget.jsonl"
        context.chain = work / "loop-chain.jsonl"
        _run_checked(
            [
                sys.executable,
                str(ISSUE_BUDGET),
                "start",
                "--ledger",
                str(context.ledger),
                "--budget-minutes",
                str(BUDGET_MINUTES),
            ]
        )
    return context


# --- ループの操作（計画担当の代わりに、採否・記録の投稿・push を行う） -------------------------------------------


def decision(ref: str, state: str, change: str, reason: str | None = None, **extra: Any) -> dict[str, Any]:
    """Kit.decision を包む。reason は接頭辞（`H:`・`N:`・`Hold:` など）で、本文に日本語と改行を必ず入れる。

    省略時の接頭辞は state が fix なら `H:`（必須の Fix）、それ以外は `判断:`。
    """
    prefix = reason if reason is not None else ("H:" if state == "fix" else "判断:")
    text = f"{prefix} {ref} の判断の理由（日本語）\n改行の後の日本語の説明"
    return dict(KIT.decision(ref, state, change, reason=text, **extra))


def write_verified(ctx: Context, head: str, model: str = "alpha") -> None:
    """確認済みの一覧の最小の形（tally が読む kind・mode・reviewed_head・inputs だけ）。

    ctx.verified_findings があれば findings として足す（review-findings.md 5 章の findings[].id・sources）。
    """
    verified = ctx.env.review_dir / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    document: dict[str, Any] = {
        "kind": "verified",
        "mode": "cycle",
        "reviewed_head": head,
        "inputs": [{"review_file": f"{model}.md", "findings_file": f"findings/{model}-{head[:12]}.json"}],
    }
    if ctx.verified_findings is not None:
        document["findings"] = ctx.verified_findings
    (verified / f"{head[:12]}.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def begin_cycle(ctx: Context) -> str:
    """成果を置いて cycle_begin の reuse を確かめ、確認済みの一覧を書く。HEAD を返す。"""
    head = str(ctx.env.gh.head())
    ctx.env.place_review(head)
    begun = LOOP.cycle_begin(ctx.env.run_dirs[-1], github=ctx.env.github)
    if begun["review"]["mode"] != "reuse":
        raise ScriptError(f"cycle_begin が成果を再利用しなかった: mode={begun['review']['mode']}")
    write_verified(ctx, head)
    return head


def tally(ctx: Context, run_dir: Path, decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """採否の判断を一時のファイルに書いて tally を呼ぶ。"""
    decisions_file = ctx.work / "tally-decisions.json"
    decisions_file.write_text(json.dumps({"decisions": decisions}, ensure_ascii=False), encoding="utf-8")
    result: dict[str, Any] = LOOP.tally(run_dir, decisions_file=decisions_file)
    return result


def push_fix(ctx: Context, message: str) -> str:
    """PR の branch に commit を 1 つ足して push する。同じ内容の commit にならないよう通し番号を付ける。"""
    ctx.pushes += 1
    return str(ctx.env.push(f"{message} ({ctx.pushes})"))


def post_record(ctx: Context, round_number: int, head: str, decisions: list[dict[str, Any]], pushed: str) -> int:
    """fixes_pushed の判断の記録を、偽の gh の PR のコメントに投稿する。コメント ID を返す。"""
    record = KIT.round_record(round_number, head, "fixes_pushed", decisions, commit=pushed, controller=ctx.controller)
    return int(ctx.env.gh.post_record(record))


def end_cycle(
    ctx: Context,
    run_dir: Path,
    round_number: int,
    head: str,
    decisions: list[dict[str, Any]],
    *,
    pushed: str | None = None,
    post: bool = True,
    **cycle_end_options: Any,
) -> dict[str, Any]:
    """push・判断の記録の投稿・cycle_end。pushed を渡すと push せずその SHA を使い、post=False は投稿しない。"""
    if pushed is None:
        pushed = push_fix(ctx, f"{round_number} サイクル目の修正")
    if post:
        post_record(ctx, round_number, head, decisions, pushed)
    cycle_end_options.setdefault("pushed_sha", pushed)
    result: dict[str, Any] = LOOP.cycle_end(run_dir, github=ctx.env.github, **cycle_end_options)
    return result


def open_fix_ids(ctx: Context) -> list[str]:
    """PR のこれまでの記録で fix のままの判断の ID（次のサイクルで解消する）。"""
    if not ctx.env.gh.comments:
        return []
    prior = KIT.records.read_state(
        ctx.env.gh.comments, expected_pr={"repository": KIT.repository, "number": KIT.number}
    )
    return [str(item["id"]) for item in prior["decisions"] if item["state"] == "fix"]


def resolutions(ctx: Context) -> list[dict[str, Any]]:
    return [decision(fix_id, "resolved", "changed", previous_state="fix") for fix_id in open_fix_ids(ctx)]


@dataclass
class Cycle:
    """採否を決めて tally まで終えたサイクル。close_cycle で push・投稿・cycle_end を行う。"""

    run_dir: Path
    round_number: int
    head: str
    decisions: list[dict[str, Any]]
    counted: dict[str, Any]


def plan_cycle(
    ctx: Context, run_dir: Path, round_number: int, new_decisions: Callable[[str], list[dict[str, Any]]]
) -> Cycle:
    """cycle_begin → 前のサイクルの Fix の解消 + new_decisions(head) の採否 → tally。"""
    head = begin_cycle(ctx)
    decisions = [*resolutions(ctx), *new_decisions(head)]
    return Cycle(run_dir, round_number, head, decisions, tally(ctx, run_dir, decisions))


def close_cycle(ctx: Context, cycle: Cycle, **options: Any) -> dict[str, Any]:
    return end_cycle(ctx, cycle.run_dir, cycle.round_number, cycle.head, cycle.decisions, **options)


def required_fix(head: str, index: int = 1) -> dict[str, Any]:
    """必須の Fix（reason が `H:`）。出典はレビュー alpha の確認済みの一覧の入力に当たる。"""
    return decision(f"alpha#H-{index}@{head[:12]}", "fix", "new", "H:")


def start_run(ctx: Context, **options: Any) -> Path:
    """入口に応じて start する（入口 issue は --issue-number を付ける）。"""
    if ctx.entrance == "issue":
        options.setdefault("issue_number", ISSUE_NUMBER)
    started = ctx.env.start(
        controller_runtime=ctx.controller_runtime, controller_model=ctx.controller_model, **options
    )
    ctx.last_start = started
    return Path(started["run_dir"])


def rebuild_run(ctx: Context, previous: Path, **options: Any) -> Path:
    """前の run を引き継いで作り直す。

    入口 single は --continue-from と --failure-signature、入口 issue は --issue-number と --launch-from。
    """
    if ctx.entrance == "single":
        options.update(continue_from=previous, failure_signature="loop:review:interrupted")
    else:
        options.update(issue_number=ISSUE_NUMBER, launch_from=previous)
    return start_run(ctx, **options)


def finish_run(ctx: Context, run_dir: Path, *, abort: str | None = None) -> dict[str, Any]:
    """run を閉じてロックを解放する。結果がまだ無い run は abort の理由が要る。"""
    result: dict[str, Any] = LOOP.finish(run_dir, abort=abort)
    return result


def status_json(run_dir: Path) -> dict[str, Any]:
    """実際の CLI の `status --run` と同じ JSON（loop.main の標準出力）。"""
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = LOOP.main(["status", "--run", str(run_dir)])
    if code != 0:
        raise ScriptError(f"status --run が終了コード {code}: {buffer.getvalue()[:800]}")
    loaded: dict[str, Any] = json.loads(buffer.getvalue())
    return loaded


def saved_run(run_dir: Path) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    return loaded


def record_chain(ctx: Context, run_dir: Path, *, min_remaining_minutes: int | None = None) -> dict[str, Any]:
    """入口 issue だけ。終わった run の status を保存して loop-chain で連鎖に記録する。

    引数の形は issue-to-pr の SKILL.md 5 章「終端を確認して記録する」と同じ。
    """
    if ctx.chain is None or ctx.ledger is None:
        raise ScriptError("loop-chain は入口 issue にだけある")
    status = status_json(run_dir)
    status_file = ctx.work / f"status-{status['run_id'][:8]}.json"
    status_file.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    argv = [
        sys.executable,
        str(RUN_RECORD),
        "loop-chain",
        "--chain",
        str(ctx.chain),
        "--ledger",
        str(ctx.ledger),
        "--run-dir",
        str(run_dir),
        "--status-file",
        str(status_file),
    ]
    result = status.get("result")
    if result is None or result["outcome"] == "stopped":
        # stopped・abandoned は失敗として数えるので、分類を渡す
        argv += ["--signature", CHAIN_SIGNATURE]
    if min_remaining_minutes is not None:
        argv += ["--min-remaining-minutes", str(min_remaining_minutes)]
    return _run_json(argv)


def chain_status(ctx: Context, current_run: Path) -> dict[str, Any]:
    """入口 issue だけ。呼び出し元が読む上限と消費（loop-chain-status --current-run）。"""
    if ctx.chain is None or ctx.ledger is None:
        raise ScriptError("loop-chain-status は入口 issue にだけある")
    return _run_json(
        [
            sys.executable,
            str(RUN_RECORD),
            "loop-chain-status",
            "--chain",
            str(ctx.chain),
            "--ledger",
            str(ctx.ledger),
            "--current-run",
            str(current_run),
        ]
    )


def refused(call: Callable[[], Any]) -> Any:
    """call が LoopError で拒否されたらその LoopError、受け付けられたら None。"""
    try:
        call()
    except LOOP.LoopError as error:
        return error
    return None


def run_investigation(
    ctx: Context,
    run_dir: Path,
    request_dir: Path,
    head: str,
    *,
    status: str,
    recommendation: str | None = None,
    verdict: str | None = None,
    applies: str = "yes",
    result_extra: Mapping[str, Any] | None = None,
    verdict_extra: Mapping[str, Any] | None = None,
) -> tuple[Path, Path | None]:
    """初回調査の担当の代わりに、依頼の準備物・結果・裁定を書いて --mark で状態を進める。

    launch_failed は起動前に止めた場合なので pending から ended にする。ほかは launching → launched → ended。
    結果は root-cause-investigation.md 7.2 節の result.json、裁定は 8 節の verdict.json（verdict を渡すと書く）。
    helper が verdict.json を読むのは completed で停止確認済みの調査だけ（loop.py の `--mark ended`）なので、
    それ以外の status に verdict を渡しても記録には入らない。置いてあっても裁定にならないことを確かめるために使う。
    result_extra・verdict_extra は、result.json・verdict.json に書き足す欄（7.2 節・8 節の形）で、
    --mark ended の前に書く。
    戻り値は (result.json, verdict.json または None)。
    """
    request_dir.mkdir(parents=True, exist_ok=True)
    if status != "launch_failed":
        (request_dir / "request.md").write_text("初回調査の依頼\n日本語の本文\n", encoding="utf-8")
        (request_dir / "inputs.json").write_text(
            json.dumps({"target": {"head_sha": head}}, ensure_ascii=False), encoding="utf-8"
        )
        LOOP.investigation(run_dir, mark="launching", evidence="controller session test-session\n日本語の確認")
        LOOP.investigation(
            run_dir, mark="launched", evidence="agent-test の transcript の最初の行が request.md と一致\n日本語の確認"
        )
    result: dict[str, Any] = {
        "schema_version": 1,
        "kind": "initial",
        "target": {"head_sha": head},
        "status": status,
        "agent": {"stop_confirmed": True},
        "recommendation": {"choice": recommendation} if recommendation is not None else None,
    }
    if status != "completed":
        result["status_reason"] = "調査の担当が成果を返せなかった\n（基準確認の入力）"
    if result_extra is not None:
        result.update(result_extra)
    result_path = request_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    verdict_path: Path | None = None
    if verdict is not None:
        verdict_path = request_dir / "verdict.json"
        verdict_document: dict[str, Any] = {
            "schema_version": 1,
            "decision": verdict,
            "applies_to_head": {"head": head, "value": applies},
        }
        if verdict_extra is not None:
            verdict_document.update(verdict_extra)
        verdict_path.write_text(json.dumps(verdict_document, ensure_ascii=False), encoding="utf-8")
    LOOP.investigation(run_dir, mark="ended")
    return result_path, verdict_path


def write_checks_file(ctx: Context, pushed: str, *, result_file: Path, verdict_file: Path) -> Path:
    """構造修正の確認表（records.md 3.3 節）。commit の SHA と、参照する調査の結果・裁定のパスを本文に書く。"""
    checks = ctx.env.review_dir / "structural-checks" / f"{pushed}.md"
    checks.parent.mkdir(parents=True, exist_ok=True)
    checks.write_text(
        f"# 構造修正の確認表\n\n- commit: {pushed}\n- 調査の結果: {result_file}\n- 裁定: {verdict_file}\n\n"
        "| 行 | 内容 |\n|---|---|\n| row-1 | 構造修正の確認 |\n",
        encoding="utf-8",
    )
    return checks


# --- 延長・上限・最終化の補助 ---------------------------------------------------------------------------------------

# 改行と日本語を含む入力（延長の根拠の未完了の確認と、延長を断る理由）。原文のまま残ることを確かめる
PENDING_REASON = "後段の確認は未完了\n（理由: 基準確認の入力）"
PENDING: list[dict[str, str]] = [{"check": "sweep", "reason": PENDING_REASON}]
DECLINE_REASON = "延長しない。\n理由: 利用者の指示（テスト）"


def next_round(ctx: Context) -> int:
    """PR の判断の記録の次の round。記録を投稿しなかったサイクルがあっても、PR にある記録に連なる。"""
    if not ctx.env.gh.comments:
        return 1
    state = KIT.records.read_state(
        ctx.env.gh.comments, expected_pr={"repository": KIT.repository, "number": KIT.number}
    )
    return max((int(entry["round"]) for entry in state["rounds"]), default=0) + 1


def non_required_fix(head: str) -> dict[str, Any]:
    """必須ではない Fix（reason が `N:`）。連続を数え始めない。"""
    return decision(f"alpha#N-1@{head[:12]}", "fix", "new", "N:")


def read_cycle_records(run_dir: Path) -> list[dict[str, Any]]:
    """run のディレクトリのサイクルの記録（cycle-<n>.json）を番号順に読む。"""
    records: list[dict[str, Any]] = []
    number = 1
    while (run_dir / f"cycle-{number}.json").is_file():
        records.append(json.loads((run_dir / f"cycle-{number}.json").read_text(encoding="utf-8")))
        number += 1
    return records


def limit_of(run_dir: Path) -> dict[str, Any]:
    """`status --run` の cycle_limit。入口 single は loop-chain が無いので、これで上限の事実を観測する。"""
    limit: dict[str, Any] = status_json(run_dir)["cycle_limit"]
    return limit


@dataclass
class Investigated:
    """必須の Fix が 3 回続き、初回調査を完了・裁定済みにした状態（3 回目のサイクルは計画の段階のまま）。"""

    run: Path
    third: Cycle
    request_dir: Path
    result_file: Path
    verdict_file: Path
    actions: list[str]


def reach_start(ctx: Context, run: Path, *, lead_cycles: int = 0) -> tuple[list[Cycle], list[str]]:
    """必須の Fix が 3 回続くまでサイクルを進め、3 回目の tally（初回調査の開始を返す）で止める。

    lead_cycles は先頭に置く、必須ではない Fix（`N:`）だけのサイクルの数（連続を数え始める前の回）。
    戻り値は (進めたサイクル（最後が tally まで終えた 3 回目）, 各サイクルの investigation.action)。
    """
    cycles: list[Cycle] = []
    actions: list[str] = []
    for _ in range(lead_cycles):
        lead = plan_cycle(ctx, run, next_round(ctx), lambda head: [non_required_fix(head)])
        actions.append(str(lead.counted["investigation"]["action"]))
        close_cycle(ctx, lead)
        cycles.append(lead)
    for _ in range(2):
        earlier = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
        actions.append(str(earlier.counted["investigation"]["action"]))
        close_cycle(ctx, earlier)
        cycles.append(earlier)
    third = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    actions.append(str(third.counted["investigation"]["action"]))
    cycles.append(third)
    return cycles, actions


def expect_trigger_actions(ctx: Context, actions: Sequence[str]) -> None:
    """必須の Fix 3 回の採否の investigation.action（親の行 2: 3 回連続で一度だけ起動する）。"""
    ctx.expect_equal(
        ["2"],
        "必須の Fix が 1・2・3 回目の採否の investigation.action が none・none・start（3 回連続で一度だけ起動する）",
        ["none", "none", "start"],
        list(actions),
    )


def reach_investigation(
    ctx: Context, run: Path, *, recommendation: str, lead_cycles: int = 0, verdict: str = "adopt"
) -> Investigated:
    """必須の Fix が 3 回続くまでサイクルを進め、初回調査を completed・停止確認済み・裁定ありで記録する。

    戻り値の third は tally まで終えた 3 回目のサイクルで、続きの push（通常・構造修正）は呼び出し側が行う。
    """
    cycles, actions = reach_start(ctx, run, lead_cycles=lead_cycles)
    third = cycles[-1]
    request_dir = Path(third.counted["investigation"]["request_dir"])
    result_file, verdict_file = run_investigation(
        ctx, run, request_dir, third.head, status="completed", recommendation=recommendation, verdict=verdict
    )
    if verdict_file is None:
        raise ScriptError("verdict.json を書いていない")
    return Investigated(run, third, request_dir, result_file, verdict_file, actions)


def structural_push(
    ctx: Context,
    run_dir: Path,
    round_number: int,
    head: str,
    decisions: list[dict[str, Any]],
    *,
    investigation_dir: Path,
    pending: list[dict[str, str]] | None,
    decline: str | None = None,
) -> dict[str, Any]:
    """構造修正の commit を push し、確認表と延長の根拠（records.md 3.3 節）を書いて cycle_end を呼ぶ。

    延長の根拠の検証は、projects.toml に登録した verify の入口と同じ argv・終了コード 0・ログで書く。
    pending は後段の確認で未完了のもの、decline は延長を断る理由（--decline-extension）。
    """
    pushed = push_fix(ctx, "構造修正")
    write_checks_file(
        ctx,
        pushed,
        result_file=investigation_dir / "result.json",
        verdict_file=investigation_dir / "verdict.json",
    )
    log = ctx.work / f"verify-{pushed[:12]}.log"
    log.write_text("verify ok\n", encoding="utf-8")
    evidence = ctx.env.review_dir / "structural-checks" / f"{pushed}.extension.json"
    evidence.write_text(
        json.dumps(
            {
                "fixes": [{"id": item["id"], "rows": ["row-1"]} for item in decisions if item["state"] == "fix"],
                "verification": {
                    "head": pushed,
                    "commands": [{"argv": VERIFY_ARGV, "exit_code": 0, "log": str(log)}],
                },
                "pending": pending if pending is not None else [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    options: dict[str, Any] = {"structural_fix": True, "extension_evidence": evidence}
    if decline is not None:
        options["decline_extension"] = decline
    return end_cycle(ctx, run_dir, round_number, head, decisions, pushed=pushed, **options)


def observe_first_extension(ctx: Context, run_dir: Path, ended: Mapping[str, Any]) -> dict[str, Any] | None:
    """初回調査の構造修正の push（後段の確認は未完了）の cycle_end の結果から、一度目の延長（親の行 7・8）を観測する。

    延長の記録（run.json の cycle_limit.extension）を返す。作り直した run が引き継ぐ値と比べるために使う。
    """
    limit = ended["cycle_limit"]
    extension = limit["extension"]
    ctx.expect(
        ["8"],
        "構造修正の push で cycle_limit.effective が 3 から 5 になる（source は default のまま）",
        "effective が 5、extended が true、extension の before が 3・after が 5、source が default・requested が 3",
        {
            "effective": limit["effective"],
            "extended": limit["extended"],
            "before": extension["before"] if extension is not None else None,
            "after": extension["after"] if extension is not None else None,
            "source": limit["source"],
            "requested": limit["requested"],
        },
        limit["effective"] == 5
        and limit["extended"] is True
        and extension is not None
        and (extension["before"], extension["after"]) == (3, 5)
        and (limit["source"], limit["requested"]) == ("default", 3),
    )
    ctx.expect_equal(
        ["7"],
        "後段の確認が未完了のままでも延長され、extension.pending が渡した内容（改行・日本語）のまま残る",
        PENDING,
        extension["pending"] if extension is not None else None,
    )
    after_extension = saved_run(run_dir)
    ctx.expect(
        ["8"],
        "延長しても run は終わらず、次は cycle-begin に進む（修正した HEAD の再レビューへ）",
        "result が null で、next が cycle-begin",
        {"result": after_extension["result"], "next": ended["next"]},
        after_extension["result"] is None and "cycle-begin" in ended["next"],
    )
    recorded: dict[str, Any] | None = after_extension["cycle_limit"]["extension"]
    return recorded


def close_cycle_by_record_file(ctx: Context, cycle: Cycle) -> dict[str, Any]:
    """判断の記録を PR に投稿せず、同じ記録をファイルに書いて cycle_end(record_file=...) する。

    投稿 helper が失敗して投稿できなかった場合の入口。planning.comment_id が null のサイクルになる。
    """
    pushed = push_fix(ctx, f"{cycle.round_number} 回目の修正")
    record = KIT.round_record(
        cycle.round_number, cycle.head, "fixes_pushed", cycle.decisions, commit=pushed, controller=ctx.controller
    )
    record_file = ctx.work / f"record-{cycle.round_number}.json"
    record_file.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return end_cycle(
        ctx,
        cycle.run_dir,
        cycle.round_number,
        cycle.head,
        cycle.decisions,
        pushed=pushed,
        post=False,
        record_file=record_file,
    )


class FinalizeGh:
    """finalize の runner に渡す受け口。finalize が呼ぶ gh だけを、偽の gh（FakeGitHub）の状態に対応付ける。

    `review-fix-planning/tests/test_finalize.py` の FakeGh と同じ呼び出しの形
    （pr view・コメントの一覧と投稿・pr merge）に答える。ほかの呼び出しは例外にして、確認を failed にする。
    """

    def __init__(self, github: Any) -> None:
        self.github = github
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        argv = list(args)
        self.calls.append(argv)
        github = self.github
        if argv[1:3] == ["pr", "view"]:
            merged = bool(github.merged)
            value: Any = {
                "url": CONFTEST.PR_URL,
                "number": CONFTEST.NUMBER,
                "headRefOid": github.head(),
                "state": "MERGED" if merged else "OPEN",
                "isDraft": False,
                "mergeable": "MERGEABLE",
                "mergedAt": github.merged_at if merged else None,
                "statusCheckRollup": [{"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}],
                "closingIssuesReferences": [],
            }
        elif argv[1:4] == ["api", "--paginate", "--slurp"]:
            value = [github.comments]
        elif argv[1:3] == ["api", "--method"] and "POST" in argv:
            if input_text is None:
                raise ScriptError("コメントの投稿に本文が無い")
            github._next_id += 1  # 偽の gh の採番を使う（loop 側の投稿と ID が重ならない）
            comment: dict[str, Any] = {
                "id": github._next_id,
                "body": json.loads(input_text)["body"],
                "user": {"login": "usaturn"},
                "author_association": "OWNER",
                "created_at": LOOP.now(),
                "updated_at": LOOP.now(),
            }
            github.comments.append(comment)
            value = {"id": comment["id"], "html_url": f"{CONFTEST.PR_URL}#issuecomment-{comment['id']}"}
        elif argv[1:3] == ["pr", "merge"]:
            github.merge()
            value = {}
        else:
            raise ScriptError(f"FinalizeGh が対応していない gh の呼び出し: {argv}")
        return subprocess.CompletedProcess(argv, 0, json.dumps(value), "")

    def merge_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[1:3] == ["pr", "merge"]]

    def writes(self) -> list[list[str]]:
        return [call for call in self.calls if "--method" in call or call[1:3] == ["pr", "merge"]]


def cli_start(ctx: Context, max_cycles: int | None, *, previous: Path | None = None) -> tuple[int, dict[str, Any]]:
    """`loop.main` に実際の argv を渡して start する（--template なし＝実際の既定設定）。

    差し替えるのは偽の gh（loop.GitHub）と一時の親 repo（loop.target.default_parent_root）だけで、終わったら戻す。
    previous を渡すと、入口 single は --continue-from・--failure-signature、入口 issue は --launch-from で作り直す。
    戻り値は (終了コード, 標準出力の JSON)。
    """
    argv = ["start", f"#{KIT.number}", "--controller-runtime", ctx.controller_runtime]
    if ctx.controller_model is not None:
        argv += ["--controller-model", ctx.controller_model]
    if max_cycles is not None:
        argv += ["--max-cycles", str(max_cycles)]
    if ctx.entrance == "issue":
        argv += ["--issue-number", str(ISSUE_NUMBER)]
    if previous is not None:
        if ctx.entrance == "single":
            argv += ["--continue-from", str(previous), "--failure-signature", "loop:review:interrupted"]
        else:
            argv += ["--launch-from", str(previous)]
    original_github, original_root = LOOP.GitHub, LOOP.target.default_parent_root
    LOOP.GitHub = lambda: ctx.env.github
    LOOP.target.default_parent_root = lambda: ctx.env.parent
    buffer = io.StringIO()
    try:
        with redirect_stdout(buffer):
            code = int(LOOP.main(argv))
    finally:
        LOOP.GitHub = original_github
        LOOP.target.default_parent_root = original_root
    output: dict[str, Any] = json.loads(buffer.getvalue())
    if code == 0:
        ctx.env.run_dirs.append(Path(output["run_dir"]))
        ctx.last_start = output
    return code, output


# --- 最終報告（SKILL.md「未マージで終わる起動」の 1〜10）の入力を読む ------------------------------------------------


@dataclass
class Reading:
    """最終報告の 1 項目の入力。読めた値（values）と、読めなかった入力の名前（unreadable）。"""

    values: dict[str, Any] = field(default_factory=dict[str, Any])
    unreadable: list[str] = field(default_factory=list[str])

    def take(self, name: str, source: Mapping[str, Any] | None, key: str) -> None:
        """source に key があれば（null も含めて）読めた値、無ければ読めなかった入力にする。"""
        if source is not None and key in source:
            self.values[name] = source[key]
        else:
            self.unreadable.append(name)

    def note_unreadable(self, name: str) -> None:
        """読めなかった入力を、まだ書いていなければ足す（同じ入力を複数の判断が必要とするときに重ねない）。"""
        if name not in self.unreadable:
            self.unreadable.append(name)

    def summary(self) -> dict[str, Any]:
        return {"values": self.values, "unreadable": self.unreadable}


def load_json_object(path: object) -> dict[str, Any] | None:
    """path の JSON object。path が無い・読めない・object でないときは None（読めなかった入力として扱う）。"""
    if not isinstance(path, str | Path):
        return None
    try:
        loaded: object = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    return cast(dict[str, Any], loaded) if isinstance(loaded, dict) else None


# 最終報告の入力のうち、欄が無いために読めなかったものの名前。report_readings と、それを確かめるシナリオが共有する
NO_INVESTIGATION_INPUT = "調査の findings_map（調査が無い）"


def findings_input_name(head: str) -> str:
    return f"確認済みの一覧 {head[:12]} の findings（欄が無い・読めない）"


def findings_map_input_name(investigation: str) -> str:
    return f"調査 {investigation} の findings_map（欄が無い・読めない）"


def unverified_input_name(investigation: str) -> str:
    return f"調査 {investigation} の unverified（欄が無い・読めない）"


def report_readings(
    ctx: Context,
    run_dirs: Sequence[Path],
    status: Mapping[str, Any],
    status_chain: Mapping[str, Any] | None,
    record_chain_output: Mapping[str, Any] | None,
) -> dict[int, Reading]:
    """終端の `status --run`・サイクルの記録・偽の gh の判断の記録・loop-chain-status と loop-chain の出力から、
    SKILL.md「最終報告」の「未マージで終わる起動」の 1〜10 が名指す値を読む。報告の文面は作らない。
    status_chain（loop-chain-status の出力）と record_chain_output（loop-chain の出力）は入口 issue だけ。
    runs を返すのは loop-chain（loop-chain-status の出力に runs は無い）なので、1 の runs はそちらから読む。
    """
    launch: Mapping[str, Any] = status["launch"]
    limit: Mapping[str, Any] = status["cycle_limit"]
    cycles = {run_dir.name: read_cycle_records(run_dir) for run_dir in run_dirs}
    readings: dict[int, Reading] = {number: Reading() for number in range(1, 11)}

    # 1. 起動と run・レビューの回数
    first = readings[1]
    for key in ("id", "runs", "cycles_consumed", "valid_reviews", "required_streak"):
        first.take(f"launch.{key}", launch, key)
    first.values["cycles_per_run"] = [len(cycles.get(run_id, [])) for run_id in launch["runs"]]
    if status_chain is not None:
        first.take("loop-chain-status.cycles_used", status_chain, "cycles_used")
    if record_chain_output is not None:
        first.take("loop-chain.runs", record_chain_output, "runs")

    # 2. 報告対象のレビュー（launch.reviews の最後の項目）
    second = readings[2]
    reviews: list[dict[str, Any]] = launch["reviews"]
    target: dict[str, Any] | None = reviews[-1] if reviews else None
    for key in ("run_id", "cycle", "head"):
        second.take(f"launch.reviews[-1].{key}", target, key)

    def planning_of(review: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """そのレビューのサイクルの記録の planning（サイクルの記録が無ければ None）。"""
        if review is None:
            return None
        review_cycles: list[dict[str, Any]] = cycles.get(str(review["run_id"]), [])
        if 0 < int(review["cycle"]) <= len(review_cycles):
            return cast(dict[str, Any] | None, review_cycles[int(review["cycle"]) - 1]["planning"])
        return None

    planning = planning_of(target)

    # 判断の記録（偽の gh のコメント）から読める判断 ID と、報告対象のレビューの記録
    comment_records: dict[int, dict[str, Any]] = {
        int(comment["id"]): KIT.records.extract_record(comment["body"]) for comment in ctx.env.gh.comments
    }
    readable_ids = {str(item["id"]) for record in comment_records.values() for item in record["decisions"]}

    # 3. 必須の指摘の種類（必須の判断 ID と、種類に対応付ける材料のパス）
    third = readings[3]
    third.take("launch.reviews[-1].required", target, "required")
    third.take("planning.verified_file", planning, "verified_file")
    investigations: list[dict[str, Any]] = launch["investigations"]
    third.values["result_files"] = [
        item["result"]["result_file"] for item in investigations if item["result"] is not None
    ]
    third.values["verdict_files"] = [
        item["verdict"]["verdict_file"] for item in investigations if item["verdict"] is not None
    ]
    # 種類への対応付け（SKILL.md の項目 3）: 判断 ID の sources → そのサイクルの確認済みの一覧の findings[].sources
    # → 調査の findings_map（finding・head）→ defect_class。対応付けに要る欄が無ければ、種類を読めなかった入力として
    # 理由付きで残し、パスが取れたことだけでは読めたとしない。欄が揃ったのに対応が無い判断は「未分類」として読める
    decision_sources: dict[str, set[str]] = {
        str(item["id"]): {str(source) for source in item.get("sources", [])}
        for record in comment_records.values()
        for item in record["decisions"]
    }
    mapping_entries: list[Mapping[str, Any]] = []
    findings_maps_readable = bool(investigations)
    if not investigations:
        third.note_unreadable(NO_INVESTIGATION_INPUT)
    for item in investigations:
        loaded_result = load_json_object(item["result"]["result_file"] if item["result"] is not None else None)
        entries = loaded_result.get("findings_map") if loaded_result is not None else None
        if isinstance(entries, list):
            mapping_entries.extend(cast(list[Mapping[str, Any]], entries))
        else:
            findings_maps_readable = False
            third.note_unreadable(findings_map_input_name(f"{item['kind']}-{item['n']}"))
    defect_classes: dict[str, list[str]] = {}
    unclassified: list[str] = []
    for review in reviews:
        # 同じ判断 ID が以前のサイクルで対応付いた種類も引き継ぐので、以前のサイクルの必須の判断 ID も読む
        if not review["required"]:
            continue
        review_planning = planning_of(review)
        verified = load_json_object(review_planning["verified_file"] if review_planning is not None else None)
        verified_findings = verified.get("findings") if verified is not None else None
        if not isinstance(verified_findings, list):
            third.note_unreadable(findings_input_name(str(review["head"])))
        for decision_id in (str(item) for item in review["required"]):
            if decision_id not in readable_ids:
                third.note_unreadable(f"判断 {decision_id}（PR の判断の記録に無い）")
                continue
            if not isinstance(verified_findings, list) or not findings_maps_readable:
                continue
            finding_ids = {
                str(finding.get("id"))
                for finding in cast(list[Mapping[str, Any]], verified_findings)
                if decision_sources[decision_id] & {str(source) for source in finding.get("sources", [])}
            }
            classes = sorted(
                {
                    str(entry.get("defect_class"))
                    for entry in mapping_entries
                    if str(entry.get("finding")) in finding_ids
                    and str(entry.get("head", ""))[:12] == str(review["head"])[:12]
                    and entry.get("defect_class") is not None
                }
            )
            if classes:
                defect_classes[decision_id] = classes
            else:
                unclassified.append(decision_id)
    third.values["defect_classes"] = defect_classes
    third.values["unclassified"] = unclassified

    # 4. Skip の件数（報告対象のサイクルの planning の state 別の件数）。state 別の件数は、その回にある state の
    # キーだけを持つので、skip のキーが無ければ件数を読めなかった入力にする（0 件として読み替えない）
    fourth = readings[4]
    counts = cast(dict[str, int], planning["decisions"]["state"]) if planning is not None else None
    fourth.take("planning.decisions.state.skip", counts, "skip")

    # 5. 前のサイクル由来の件数（必須の Fix の reason を、報告対象の判断の記録から読む）
    fifth = readings[5]
    comment_id: int | None = cast(int | None, planning["comment_id"]) if planning is not None else None
    record = comment_records.get(int(comment_id)) if comment_id is not None else None
    required_ids = {str(item) for item in target["required"]} if target is not None else set[str]()
    fifth.take(
        "判断の記録の必須の Fix の reason",
        {"reasons": [str(item["reason"]) for item in record["decisions"] if item["id"] in required_ids]}
        if record is not None
        else None,
        "reasons",
    )

    # 6. 調査（launch.investigations[] ごとの state・head・recommendation・verdict と、result_file の unverified）
    sixth = readings[6]
    sixth.values["investigations"] = [
        {
            "name": f"{item['kind']}-{item['n']}",
            "role": item["role"],
            "state": item["state"],
            "head": item["head"],
            "recommendation": item["result"]["recommendation"] if item["result"] is not None else None,
            "verdict": item["verdict"]["decision"] if item["verdict"] is not None else None,
        }
        for item in investigations
    ]
    for item in investigations:
        name = f"{item['kind']}-{item['n']}"
        loaded = load_json_object(item["result"]["result_file"] if item["result"] is not None else None)
        if loaded is None:
            sixth.unreadable.append(f"{name} の result_file")
        elif isinstance(loaded.get("unverified"), list):
            sixth.values[f"{name}.unverified"] = loaded["unverified"]
        else:
            # unverified が結果に無いときは、空（未確認の事項なし）に置き換えず、読めなかった入力にする
            sixth.unreadable.append(unverified_input_name(name))

    # 7. 構造修正（launch.structural_pushes の SHA）
    readings[7].take(
        "launch.structural_pushes", {"shas": [item["sha"] for item in launch["structural_pushes"]]}, "shas"
    )

    # 8. 上限と延長
    eighth = readings[8]
    for key in ("effective", "consumed", "remaining", "before", "after", "not_extended_reason", "declined"):
        eighth.take(f"cycle_limit.{key}", limit, key)
    extension: Mapping[str, Any] | None = limit["extension"]
    eighth.take("cycle_limit.extension.structural_sha", extension, "structural_sha")
    eighth.take("cycle_limit.extension.fixes", extension, "fixes")
    eighth.take("cycle_limit.extension.pending", extension, "pending")

    # 9. 未レビューの修正の HEAD（新しい run・サイクルからさかのぼり、最後の planning.commit を取る）
    ninth = readings[9]
    last_commit: str | None = None
    for run_dir in reversed(list(run_dirs)):
        for cycle in reversed(cycles[run_dir.name]):
            if cycle["planning"] is not None and cycle["planning"]["commit"] is not None:
                last_commit = str(cycle["planning"]["commit"])
                break
        if last_commit is not None:
            break
    ninth.take(
        "planning.commit（最後の null でないもの）",
        {"commit": last_commit} if last_commit is not None else None,
        "commit",
    )
    if last_commit is not None:
        reviewed_heads = {str(item["head"]) for item in reviews}
        has_artifact = any(
            cycle["head"] == last_commit
            and (
                bool(cycle["review"]["reused"])
                or any(reviewer.get("verdict") == "accepted" for reviewer in cycle["review"]["reviewers"])
            )
            for run_cycles in cycles.values()
            for cycle in run_cycles
        )
        ninth.values["classification"] = (
            "採否済み"
            if last_commit in reviewed_heads
            else "レビュー成果あり・採否未完了"
            if has_artifact
            else "未レビュー"
        )

    # 10. 次に試す是正の根拠（調査の推奨・裁定。issue-to-pr では loop-chain の same_failure も）
    tenth = readings[10]
    tenth.values["investigations"] = [
        {"recommendation": row["recommendation"], "verdict": row["verdict"]} for row in sixth.values["investigations"]
    ]
    if record_chain_output is not None:
        tenth.take("loop-chain.same_failure", record_chain_output, "same_failure")
    return readings


# --- シナリオ -----------------------------------------------------------------------------------------------------


def no_streak(ctx: Context) -> None:
    """親の行 1・2（N・Hold）・反例「追加 Fix だけでの調査」。明示 --max-cycles 5。

    必須 Fix 2 回の後に N・Hold だけの回、続けて必須 Fix 1 回、さらに生の重大度が High の指摘を skip にした回。
    連続が 0 に戻り、skip の回も必須 Fix の回に数えず、調査を起動しない。
    """
    rows = ["1", "2"]
    ctx.mark(rows, "明示 --max-cycles 5 で run を始める", "start が受け付けられる")
    run = start_run(ctx, max_cycles=5)
    streaks: list[int] = []
    actions: list[str] = []

    def observe(cycle: Cycle) -> None:
        streaks.append(int(cycle.counted["launch"]["required_streak"]))
        actions.append(str(cycle.counted["investigation"]["action"]))

    # サイクル 1・2: 必須の Fix（H:）
    ctx.mark(rows, "サイクル 1・2（必須の Fix）を進める", "連続が 1 から数え始まる")
    first = plan_cycle(ctx, run, 1, lambda head: [required_fix(head)])
    observe(first)
    close_cycle(ctx, first)
    second = plan_cycle(ctx, run, 2, lambda head: [required_fix(head)])
    observe(second)
    close_cycle(ctx, second)
    # サイクル 3: N・Hold の Fix だけ（H の reason でも d1 でもない）
    ctx.mark(["2"], "サイクル 3（N・Hold の Fix だけ）を進める", "連続が 0 に戻る")
    third = plan_cycle(
        ctx,
        run,
        3,
        lambda head: [
            decision(f"alpha#N-1@{head[:12]}", "fix", "new", "N:"),
            decision(f"alpha#Hold-1@{head[:12]}", "fix", "new", "Hold:"),
        ],
    )
    observe(third)
    close_cycle(ctx, third)
    # サイクル 4: 必須の Fix。連続は 1 から数え直す
    ctx.mark(rows, "サイクル 4（必須の Fix）を進める", "連続が 1 から数え直される")
    fourth = plan_cycle(ctx, run, 4, lambda head: [required_fix(head)])
    observe(fourth)
    close_cycle(ctx, fourth)
    # サイクル 5: 生の重大度が High の指摘を skip にした回
    ctx.mark(
        ["1", "反例: 追加 Fix だけでの調査"],
        "サイクル 5（High の指摘を skip）を進める",
        "skip は必須の Fix に数えない",
    )
    fifth = plan_cycle(
        ctx,
        run,
        5,
        lambda head: [decision(f"alpha#H-9@{head[:12]}", "skip", "new", severity="High")],
    )
    observe(fifth)
    ctx.expect_equal(rows, "各回の tally の launch.required_streak が 1・2・0・1・0 になる", [1, 2, 0, 1, 0], streaks)
    ctx.expect_equal(
        ["1", "反例: 追加 Fix だけでの調査"],
        "どの回でも investigation.action が none（調査を起動しない）",
        ["none"] * 5,
        actions,
    )
    last_review = fifth.counted["launch"]["reviews"][-1]
    ctx.expect(
        ["1"],
        "生の重大度が High でも採否が skip の回は必須の Fix に数えない",
        "launch.reviews の最後の required が空",
        {"cycle": last_review["cycle"], "required": last_review["required"]},
        last_review["required"] == [],
    )
    finish_run(ctx, run, abort=ABORT_REASON)
    investigations = saved_run(run)["launch"]["investigations"]
    ctx.expect_equal(
        ["1", "反例: 追加 Fix だけでの調査"],
        "終わった後の run.json の launch.investigations が空",
        [],
        investigations,
    )


def rebuilt_streak(ctx: Context) -> None:
    """親の行 3。既定上限。前の run で必須 Fix 2 回の後に作り直し、作り直した run で必須 Fix 1 回。

    作り直しをまたいだ 3 回連続として調査を起動し、回の重複加算も消費の巻き戻しもない。
    """
    rows = ["3"]
    ctx.mark(rows, "既定の上限で run を始め、必須の Fix を 2 サイクル進める", "2 サイクルが終わる")
    first = start_run(ctx)
    close_cycle(ctx, plan_cycle(ctx, first, 1, lambda head: [required_fix(head)]))
    close_cycle(ctx, plan_cycle(ctx, first, 2, lambda head: [required_fix(head)]))
    ctx.mark(rows, "前の run を閉じる", "run が閉じられる")
    finish_run(ctx, first, abort=ABORT_REASON)
    if ctx.entrance == "issue":
        ctx.mark(rows, "前の run を loop-chain に記録する", "連鎖に記録できる")
        recorded = record_chain(ctx, first)
        ctx.expect(
            rows,
            "入口 issue の loop-chain が前の run を記録し、サイクルの合計が 2、作り直せる",
            "cycles_used が 2 で restart が true",
            {"cycles_used": recorded["cycles_used"], "restart": recorded["restart"]},
            recorded["cycles_used"] == 2 and recorded["restart"] is True,
        )
    ctx.mark(rows, "run を作り直す", "前の run の起動を引き継いで始まる")
    second = rebuild_run(ctx, first)
    carried = ctx.last_start["launch"]["cycles_consumed"]
    if ctx.entrance == "issue":
        ctx.mark(rows, "作り直した run の直後に loop-chain-status を読む", "サイクルの合計を読める")
        observed = chain_status(ctx, second)
        ctx.expect(
            rows,
            "作り直した run の start の直後の loop-chain-status が前の run の消費（2）を返す",
            "cycles_used が 2",
            {"cycles_used": observed["cycles_used"], "max_cycles": observed["max_cycles"]},
            observed["cycles_used"] == 2,
        )
    ctx.mark(rows, "作り直した run で必須の Fix の 1 サイクル目を進める", "3 回連続になる")
    third = plan_cycle(ctx, second, 3, lambda head: [required_fix(head)])
    launch = third.counted["launch"]
    ctx.expect_equal(rows, "作り直した run の 1 回目の tally で required_streak が 3", 3, launch["required_streak"])
    ctx.expect_equal(
        rows,
        "同じ tally で初回調査を起動する（investigation.action が start）",
        "start",
        third.counted["investigation"]["action"],
    )
    ctx.expect_equal(rows, "有効なレビューの通算 valid_reviews が 3（回の重複加算なし）", 3, launch["valid_reviews"])
    ctx.expect(
        rows,
        "作り直しの前の消費を引き継ぐ（launch.cycles_consumed が減らない）",
        "start の直後が 2、tally の後が 3",
        {"after_start": carried, "after_tally": launch["cycles_consumed"]},
        carried == 2 and launch["cycles_consumed"] == 3,
    )
    finish_run(ctx, second, abort=ABORT_REASON)


def resume_investigation(ctx: Context) -> None:
    """親の行 4。条件成立後、同じ回の tally の再実行と、調査の launching の途中からの再開で二重起動しない。"""
    rows = ["4"]
    ctx.mark(rows, "明示 --max-cycles 4 で run を始め、必須の Fix を 2 サイクル進める", "2 サイクルが終わる")
    first = start_run(ctx, max_cycles=4)
    close_cycle(ctx, plan_cycle(ctx, first, 1, lambda head: [required_fix(head)]))
    close_cycle(ctx, plan_cycle(ctx, first, 2, lambda head: [required_fix(head)]))
    ctx.mark(rows, "3 サイクル目の採否で調査の開始を得る", "investigation.action が start")
    third = plan_cycle(ctx, first, 3, lambda head: [required_fix(head)])
    request_dir = Path(third.counted["investigation"]["request_dir"])
    ctx.expect_equal(
        rows, "3 回連続の採否で investigation.action が start", "start", third.counted["investigation"]["action"]
    )
    # 同じ回の採否で tally をやり直す
    ctx.mark(rows, "同じ採否で tally をもう一度呼ぶ", "調査は 1 件のまま")
    again = tally(ctx, first, third.decisions)
    ctx.expect(
        rows,
        "同じ回の tally の再実行で 2 つ目の調査が作られない（調査は 1 件・同じ request_dir・valid_reviews は 3）",
        "investigations が 1 件で request_dir が同じ、valid_reviews が 3",
        {
            "investigations": len(again["launch"]["investigations"]),
            "same_request_dir": again["investigation"]["request_dir"] == str(request_dir),
            "valid_reviews": again["launch"]["valid_reviews"],
            "action": again["investigation"]["action"],
        },
        len(again["launch"]["investigations"]) == 1
        and again["investigation"]["request_dir"] == str(request_dir)
        and again["launch"]["valid_reviews"] == 3
        and again["investigation"]["action"] == "start",
    )
    # 起動を予約し、起動の痕跡を確かめる前に中断する
    ctx.mark(rows, "起動を予約（--mark launching）して run を閉じる", "launching で中断する")
    request_dir.mkdir(parents=True, exist_ok=True)
    (request_dir / "request.md").write_text("初回調査の依頼\n日本語の本文\n", encoding="utf-8")
    (request_dir / "inputs.json").write_text(
        json.dumps({"target": {"head_sha": third.head}}, ensure_ascii=False), encoding="utf-8"
    )
    marked = LOOP.investigation(first, mark="launching", evidence="controller session test-session\n日本語の確認")
    ctx.expect_equal(rows, "--mark launching で調査が launching になる", "launching", marked["investigation"]["state"])
    finish_run(ctx, first, abort=ABORT_REASON)
    if ctx.entrance == "issue":
        ctx.mark(rows, "前の run を loop-chain に記録する", "連鎖に記録できる")
        record_chain(ctx, first)
    ctx.mark(rows, "run を作り直して同じ回を再開する", "同じ HEAD の同じ成果を再利用できる")
    second = rebuild_run(ctx, first, max_cycles=4)
    if ctx.entrance == "issue":
        observed = chain_status(ctx, second)
        ctx.expect(
            rows,
            "作り直した run の start の直後の loop-chain-status が前の run の消費（3）と上限（4）を返す",
            "cycles_used が 3 で max_cycles が 4",
            {"cycles_used": observed["cycles_used"], "max_cycles": observed["max_cycles"]},
            observed["cycles_used"] == 3 and observed["max_cycles"] == 4,
        )
    head = begin_cycle(ctx)
    ctx.expect_equal(rows, "作り直した run の cycle_begin は同じ HEAD の成果を再利用する", third.head, head)
    ctx.mark(rows, "作り直した run で同じ採否の tally を呼ぶ", "reconcile_launch")
    resumed = tally(ctx, second, third.decisions)
    ctx.expect(
        rows,
        "作り直した後の判定が reconcile_launch で、新しい調査を作らない",
        "action が reconcile_launch、investigations が 1 件、required_streak と valid_reviews が 3",
        {
            "action": resumed["investigation"]["action"],
            "investigations": len(resumed["launch"]["investigations"]),
            "required_streak": resumed["launch"]["required_streak"],
            "valid_reviews": resumed["launch"]["valid_reviews"],
            "same_request_dir": resumed["investigation"]["request_dir"] == str(request_dir),
        },
        resumed["investigation"]["action"] == "reconcile_launch"
        and len(resumed["launch"]["investigations"]) == 1
        and resumed["launch"]["required_streak"] == 3
        and resumed["launch"]["valid_reviews"] == 3
        and resumed["investigation"]["request_dir"] == str(request_dir),
    )
    finish_run(ctx, second, abort=ABORT_REASON)


FAILED_VARIANTS = ("launch_failed", "failed", "timed_out")


def investigation_failed(ctx: Context) -> None:
    """親の行 6・10・反例「構造修正なしの自動延長」。

    初回調査が launch_failed・failed・timed_out で終わる 3 通りを、別々の root で確かめる。
    """
    for variant in FAILED_VARIANTS:
        sub = ctx.fork(variant)
        sub.guarded(lambda sub=sub, variant=variant: _investigation_failed_variant(sub, variant))


FAILED_ROWS: tuple[str, ...] = ("6", "10", "反例: 構造修正なしの自動延長")


def observe_failed_continuation(
    ctx: Context, cycle: Cycle, *, result_file: Path, verdict_file: Path, label: str
) -> None:
    """初回調査が失敗・期限切れ・起動不能で終わった後の続き（親の行 6・10・反例「構造修正なしの自動延長」）。

    cycle は調査を起動した回（tally まで終えている）。参照する確認表で --structural-fix の cycle_end が拒否され、
    付けない cycle_end で延長なしの終端になることを観測する。run を閉じる処理は呼び出し側が行う。
    """
    rows = FAILED_ROWS
    run = cycle.run_dir
    # 構造修正の push に --structural-fix を付けると拒否される
    ctx.mark(rows, label + "構造修正の push を --structural-fix 付きで cycle_end する", "終了コード 2 で拒否される")
    pushed = push_fix(ctx, "構造修正")
    post_record(ctx, cycle.round_number, cycle.head, cycle.decisions, pushed)
    write_checks_file(ctx, pushed, result_file=result_file, verdict_file=verdict_file)
    rejection = refused(lambda: LOOP.cycle_end(run, github=ctx.env.github, pushed_sha=pushed, structural_fix=True))
    ctx.expect(
        rows,
        label + "構造修正の根拠にならない初回調査では --structural-fix の cycle_end が拒否される",
        "LoopError の終了コード 2（run.json は書き換えない）",
        describe_error(rejection) if rejection is not None else "受け付けられた",
        rejection is not None and rejection.code == 2,
    )
    after_refusal = saved_run(run)
    ctx.expect(
        rows,
        label + "拒否された cycle_end は構造修正の push も結果も記録しない",
        "launch.structural_pushes が空で result が null",
        {"structural_pushes": after_refusal["launch"]["structural_pushes"], "result": after_refusal["result"]},
        after_refusal["launch"]["structural_pushes"] == [] and after_refusal["result"] is None,
    )
    # 既存の手順（通常の cycle_end）では受け付けられ、上限は延びない
    ctx.mark(rows, label + "--structural-fix を付けずに同じ cycle_end を呼ぶ", "受け付けられて上限は延びない")
    ended = end_cycle(ctx, run, cycle.round_number, cycle.head, cycle.decisions, pushed=pushed, post=False)
    limit = ended["cycle_limit"]
    ctx.expect(
        rows,
        label + "通常の cycle_end は受け付けられ、cycle_limit.effective が 3 のまま延長しない",
        "outcome が fixes_pushed、effective が 3、extended が false、not_extended_reason が no_structural_push",
        {
            "outcome": ended["outcome"],
            "effective": limit["effective"],
            "extended": limit["extended"],
            "not_extended_reason": limit["not_extended_reason"],
        },
        ended["outcome"] == "fixes_pushed"
        and limit["effective"] == 3
        and limit["extended"] is False
        and limit["not_extended_reason"] == "no_structural_push",
    )
    saved = saved_run(run)
    last_decision = saved["cycle_limit"]["last_decision"]
    ctx.expect(
        rows,
        label + "run.json の cycle_limit.last_decision が構造修正なしを示し、延長の記録が無い",
        "last_decision.reason が no_structural_push、extension が null、通算 3 サイクルで cycle_limit の終了",
        {
            "last_decision": last_decision["reason"] if last_decision is not None else None,
            "extension": saved["cycle_limit"]["extension"],
            "ended_by": saved["result"]["ended_by"] if saved["result"] is not None else None,
        },
        last_decision is not None
        and last_decision["reason"] == "no_structural_push"
        and saved["cycle_limit"]["extension"] is None
        and saved["result"] is not None
        and saved["result"]["ended_by"] == "cycle_limit",
    )


def _investigation_failed_variant(ctx: Context, variant: str) -> None:
    rows = FAILED_ROWS
    label = f"[{variant}] "
    ctx.mark(rows, label + "既定の上限で必須の Fix を 2 サイクル進める", "2 サイクルが終わる")
    run = start_run(ctx)
    close_cycle(ctx, plan_cycle(ctx, run, 1, lambda head: [required_fix(head)]))
    close_cycle(ctx, plan_cycle(ctx, run, 2, lambda head: [required_fix(head)]))
    ctx.mark(rows, label + "3 サイクル目で調査の開始を得る", "investigation.action が start")
    third = plan_cycle(ctx, run, 3, lambda head: [required_fix(head)])
    ctx.expect_equal(
        rows,
        label + "3 回連続の採否で investigation.action が start",
        "start",
        third.counted["investigation"]["action"],
    )
    request_dir = Path(third.counted["investigation"]["request_dir"])
    # 完了していない調査の結果の隣にも、採用（adopt）の裁定の verdict.json を実際に置く。
    # 確認表はその両方のパスを参照する。
    ctx.mark(rows, label + f"調査を {variant} で終える（隣に adopt の verdict.json）", f"調査が {variant} になる")
    result_file, verdict_file = run_investigation(ctx, run, request_dir, third.head, status=variant, verdict="adopt")
    if verdict_file is None:
        raise ScriptError("verdict.json を書いていない")
    investigation = saved_run(run)["launch"]["investigations"][0]
    ctx.expect(
        rows,
        label + "初回調査が失敗・期限切れ・起動不能の終端になる",
        f"role が initial で state が {variant}",
        {"role": investigation["role"], "state": investigation["state"]},
        investigation["role"] == "initial" and investigation["state"] == variant,
    )
    ctx.expect(
        rows,
        label + "verdict.json が置いてあっても、完了していない調査には裁定が記録されない",
        "verdict.json は実在し、記録の investigations[0].verdict は null",
        {"verdict_file_exists": verdict_file.is_file(), "recorded_verdict": investigation["verdict"]},
        verdict_file.is_file() and investigation["verdict"] is None,
    )
    observe_failed_continuation(ctx, third, result_file=result_file, verdict_file=verdict_file, label=label)
    finish_run(ctx, run)
    if ctx.entrance == "issue":
        ctx.mark(rows, label + "終端を loop-chain に記録する", "延長しない上限が連鎖に写る")
        recorded = record_chain(ctx, run)
        chained = recorded["cycle_limit"]
        ctx.expect(
            rows,
            label + "loop-chain の終端が上限 3 のまま延長せず、作り直さない（restart が false）",
            "max_cycles が 3、blockers に cycle_limit、cycle_limit.extension が null",
            {
                "max_cycles": recorded["max_cycles"],
                "blockers": recorded["blockers"],
                "extension": chained["extension"] if chained is not None else None,
                "restart": recorded["restart"],
            },
            recorded["max_cycles"] == 3
            and "cycle_limit" in recorded["blockers"]
            and recorded["restart"] is False
            and chained is not None
            and chained["extension"] is None,
        )


REPORT_TITLES: dict[int, str] = {
    1: "起動と run・レビューの回数",
    2: "報告対象のレビュー",
    3: "必須の指摘の種類",
    4: "Skip の件数",
    5: "前のサイクル由来の件数",
    6: "調査",
    7: "構造修正",
    8: "上限と延長",
    9: "未レビューの修正の HEAD",
    10: "次に試す是正の根拠",
}


def extend_limit(ctx: Context) -> None:
    """親の行 2・7・8・12・記録・反例「二度目の延長」。既定上限。

    必須 Fix 3 回 → 初回調査（完了・構造修正を採用）→ 後段の確認を未完了のまま構造修正を push → 3→5 →
    延長の後に run を作り直す → 4・5 回目も必須 Fix（4 回目は判断の記録を投稿せず record_file、5 回目は構造修正）→
    cycle_limit で終わる。終端で、最終報告の 1〜10 が名指す入力を読めるかを確かめる。
    """
    ctx.mark(["2"], "既定の上限で必須の Fix を 3 サイクル進め、初回調査を記録する", "3 回目の採否で調査が始まる")
    first = start_run(ctx)
    reached = reach_investigation(ctx, first, recommendation="fix_structure")
    expect_trigger_actions(ctx, reached.actions)
    ctx.mark(["7", "8"], "構造修正を push する（後段の確認は未完了）", "cycle_end が受け付けられて上限が延びる")
    ended = structural_push(
        ctx,
        first,
        reached.third.round_number,
        reached.third.head,
        reached.third.decisions,
        investigation_dir=reached.request_dir,
        pending=PENDING,
    )
    first_extension = observe_first_extension(ctx, first, ended)
    # 延長の後に run を作り直す
    ctx.mark(["8"], "延長の後に run を閉じて作り直す", "作り直した run が延長の後の上限を持つ")
    finish_run(ctx, first, abort=ABORT_REASON)
    if ctx.entrance == "issue":
        recorded = record_chain(ctx, first)
        ctx.expect(
            ["8"],
            "入口 issue の loop-chain が、延長の後の上限（max_cycles 5）で作り直せる（restart が true）と返す",
            "max_cycles が 5、cycles_used が 3、restart が true",
            {k: recorded[k] for k in ("max_cycles", "cycles_used", "restart")},
            recorded["max_cycles"] == 5 and recorded["cycles_used"] == 3 and recorded["restart"] is True,
        )
    second = rebuild_run(ctx, first)
    rebuilt = limit_of(second)
    ctx.expect(
        ["8"],
        "作り直した run の cycle_limit が延長の後の値（status --run の effective 5・残り 2・延長の記録を引き継ぐ）",
        "effective が 5、remaining が 2、extension.structural_sha が最初の延長と同じ",
        {
            "effective": rebuilt["effective"],
            "remaining": rebuilt["remaining"],
            "same_extension": rebuilt["extension"] is not None
            and first_extension is not None
            and rebuilt["extension"]["structural_sha"] == first_extension["structural_sha"],
        },
        rebuilt["effective"] == 5
        and rebuilt["remaining"] == 2
        and rebuilt["extension"] is not None
        and first_extension is not None
        and rebuilt["extension"]["structural_sha"] == first_extension["structural_sha"],
    )
    if ctx.entrance == "issue":
        observed = chain_status(ctx, second)
        ctx.expect(
            ["8"],
            "作り直した run の start の直後の loop-chain-status が、呼び出し元が読む上限として延長の後の 5 を返す",
            "max_cycles が 5、cycles_used が 3",
            {"max_cycles": observed["max_cycles"], "cycles_used": observed["cycles_used"]},
            observed["max_cycles"] == 5 and observed["cycles_used"] == 3,
        )
    # 4 回目（作り直した run の 1 回目）: 判断の記録を投稿せず record_file で終える
    ctx.mark(["8"], "作り直した run の 1 回目（通算 4 回目）を record_file で終える", "cycle_end が受け付けられる")
    fourth = plan_cycle(ctx, second, next_round(ctx), lambda head: [required_fix(head)])
    ended4 = close_cycle_by_record_file(ctx, fourth)
    fourth_record = read_cycle_records(second)[0]["planning"]
    pr_heads = [
        entry["reviewed_head"]
        for entry in KIT.records.read_state(
            ctx.env.gh.comments, expected_pr={"repository": KIT.repository, "number": KIT.number}
        )["rounds"]
    ]
    ctx.expect(
        ["12"],
        "4 回目のサイクルは判断の記録を PR に投稿しておらず、サイクルの記録の planning.comment_id が null"
        "（採否を PR の判断の記録から読めない）",
        "comment_id が null、commit が push した SHA、PR の判断の記録にこのサイクルの HEAD が無い",
        {
            "comment_id": fourth_record["comment_id"],
            "commit": fourth_record["commit"],
            "head_in_pr_records": fourth.head in pr_heads,
        },
        fourth_record["comment_id"] is None and fourth_record["commit"] is not None and fourth.head not in pr_heads,
    )
    ctx.expect(
        ["8"],
        "延長の後の 4 回目は上限に達せず、次の cycle-begin に進む（effective 5・consumed 4）",
        "result が null、effective が 5、consumed が 4",
        {
            "result": saved_run(second)["result"],
            "effective": ended4["cycle_limit"]["effective"],
            "consumed": ended4["cycle_limit"]["consumed"],
        },
        saved_run(second)["result"] is None
        and ended4["cycle_limit"]["effective"] == 5
        and ended4["cycle_limit"]["consumed"] == 4,
    )
    ctx.mark(["8"], "5 回目の begin_cycle の前に上限を読む", "延長の後の上限を読める")
    if ctx.entrance == "issue":
        before_fifth = chain_status(ctx, second)
        ctx.expect(
            ["8"],
            "5 回目の cycle_begin の前の loop-chain-status が、延長の後の上限 5 と消費 4 を返す",
            "max_cycles が 5、cycles_used が 4",
            {"max_cycles": before_fifth["max_cycles"], "cycles_used": before_fifth["cycles_used"]},
            before_fifth["max_cycles"] == 5 and before_fifth["cycles_used"] == 4,
        )
    else:
        before_limit = limit_of(second)
        ctx.expect(
            ["8"],
            "5 回目の cycle_begin の前の status --run の cycle_limit が、延長の後の上限 5 と残り 1 を返す",
            "effective が 5、remaining が 1",
            {"effective": before_limit["effective"], "remaining": before_limit["remaining"]},
            before_limit["effective"] == 5 and before_limit["remaining"] == 1,
        )
    # 5 回目: 構造修正の印を付けて push しても、延長は二度付かない。最終報告の 4（Skip の件数）が 0 件の読み替えでなく
    # 件数を読めることを確かめるため、この回（報告対象のレビュー）に skip の判断を 1 件置く
    ctx.mark(["反例: 二度目の延長"], "5 回目の必須の Fix を構造修正として push する", "cycle_end が受け付けられる")
    fifth = plan_cycle(
        ctx,
        second,
        next_round(ctx),
        lambda head: [required_fix(head), decision(f"alpha#S-1@{head[:12]}", "skip", "new")],
    )
    ended5 = structural_push(
        ctx,
        second,
        fifth.round_number,
        fifth.head,
        fifth.decisions,
        investigation_dir=reached.request_dir,
        pending=PENDING,
    )
    limit5 = ended5["cycle_limit"]
    ctx.expect(
        ["反例: 二度目の延長", "8"],
        "2 回目の構造修正の push でも上限は 7 にならず 5 のまま（延長しない理由は already_extended）",
        "effective が 5、not_extended_reason が already_extended、extension.structural_sha が最初の延長と同じ",
        {
            "effective": limit5["effective"],
            "not_extended_reason": limit5["not_extended_reason"],
            "same_extension": limit5["extension"] is not None
            and first_extension is not None
            and limit5["extension"]["structural_sha"] == first_extension["structural_sha"],
        },
        limit5["effective"] == 5
        and limit5["not_extended_reason"] == "already_extended"
        and limit5["extension"] is not None
        and first_extension is not None
        and limit5["extension"]["structural_sha"] == first_extension["structural_sha"],
    )
    finished = saved_run(second)
    ctx.expect(
        ["8", "12"],
        "起動全体の 5 回目（作り直した run の 2 回目）で上限に達し、fixes_pushed・cycle_limit・未マージで終わる",
        "outcome が fixes_pushed・ended_by が cycle_limit・merged が false（この run のサイクル数は 2）",
        finished["result"],
        finished["result"] is not None
        and finished["result"]["outcome"] == "fixes_pushed"
        and finished["result"]["ended_by"] == "cycle_limit"
        and finished["result"]["merged"] is False
        and finished["result"]["cycles"] == 2,
    )
    ctx.mark(["8", "12"], "終端の run を閉じて、終端の出力を読む", "loop-chain・status --run を読める")
    finish_run(ctx, second)
    chained_status = chain_status(ctx, second) if ctx.entrance == "issue" else None
    chained = record_chain(ctx, second) if ctx.entrance == "issue" else None
    status = status_json(second)
    if chained is not None:
        ctx.expect(
            ["8", "12"],
            "入口 issue の終端の loop-chain が、上限に達したので作り直さない（restart が false）",
            "restart が false、blockers に cycle_limit、max_cycles が 5、cycles_used が 5",
            {k: chained[k] for k in ("restart", "blockers", "max_cycles", "cycles_used")},
            chained["restart"] is False
            and "cycle_limit" in chained["blockers"]
            and chained["max_cycles"] == 5
            and chained["cycles_used"] == 5,
        )
    launch = status["launch"]
    final_limit = status["cycle_limit"]
    ctx.expect(
        ["記録"],
        "終端の status --run の launch・cycle_limit が、起動・通算と消費・調査・構造修正・上限の元の指定と延長を持つ",
        "runs が 2 件、valid_reviews と cycles_consumed が 5、調査が initial 1 件（completed・fix_structure・adopt）、"
        "構造修正が 2 件、source が default・requested が 3・effective が 5・延長あり",
        {
            "runs": launch["runs"],
            "valid_reviews": launch["valid_reviews"],
            "cycles_consumed": launch["cycles_consumed"],
            "investigations": [
                (
                    item["role"],
                    item["state"],
                    item["result"]["recommendation"] if item["result"] is not None else None,
                    item["verdict"]["decision"] if item["verdict"] is not None else None,
                )
                for item in launch["investigations"]
            ],
            "structural_pushes": len(launch["structural_pushes"]),
            "cycle_limit": [final_limit["source"], final_limit["requested"], final_limit["effective"]]
            + [final_limit["extension"] is not None],
        },
        launch["runs"] == [saved_run(first)["run_id"], saved_run(second)["run_id"]]
        and launch["valid_reviews"] == 5
        and launch["cycles_consumed"] == 5
        and [
            (
                item["role"],
                item["state"],
                item["result"]["recommendation"] if item["result"] is not None else None,
                item["verdict"]["decision"] if item["verdict"] is not None else None,
            )
            for item in launch["investigations"]
        ]
        == [("initial", "completed", "fix_structure", "adopt")]
        and len(launch["structural_pushes"]) == 2
        and (final_limit["source"], final_limit["requested"], final_limit["effective"]) == ("default", 3, 5)
        and final_limit["extension"] is not None,
    )
    # 最終報告「未マージで終わる起動」の 1〜10 が名指す入力を読めるか
    readings = report_readings(ctx, [first, second], status, chained_status, chained)
    run_ids = [saved_run(first)["run_id"], saved_run(second)["run_id"]]
    if chained is not None:
        # 最終報告の 1 の runs は、終端の loop-chain の出力（連鎖に記録した run の run_id・run_dir）から読む。
        # loop-chain-status の出力には runs が無く、cycles_used だけを返す
        chained_runs = chained.get("runs")
        ctx.expect(
            ["12"],
            "入口 issue の終端の loop-chain の出力に、最終報告の 1 が名指す runs があり、起動の run と一致する",
            "runs の run_id が起動の runs（2 件）と同じ順で並ぶ",
            chained_runs,
            isinstance(chained_runs, list)
            and [entry["run_id"] for entry in cast(list[dict[str, Any]], chained_runs)] == run_ids,
        )
    fix_ids = {
        5: [item["id"] for item in fifth.decisions if item["state"] == "fix"],
        4: [item["id"] for item in fourth.decisions if item["state"] == "fix"],
    }
    extension_sha = final_limit["extension"]["structural_sha"] if final_limit["extension"] is not None else None
    skip_count = sum(1 for item in fifth.decisions if item["state"] == "skip")
    chain_ok = ctx.entrance == "single" or (
        readings[1].values.get("loop-chain-status.cycles_used") == 5
        and [entry["run_id"] for entry in readings[1].values.get("loop-chain.runs", [])] == run_ids
    )
    value_ok: dict[int, bool] = {
        1: readings[1].values.get("launch.runs") == run_ids
        and readings[1].values.get("cycles_per_run") == [3, 2]
        and readings[1].values.get("launch.cycles_consumed") == 5
        and chain_ok,
        2: readings[2].values.get("launch.reviews[-1].run_id") == saved_run(second)["run_id"]
        and readings[2].values.get("launch.reviews[-1].cycle") == 2
        and readings[2].values.get("launch.reviews[-1].head") == fifth.head,
        # 種類への対応付けに要る欄が無いので、種類も「未分類」も述べない（述べると読めたことになる）
        3: readings[3].values.get("launch.reviews[-1].required") == fix_ids[5]
        and readings[3].values.get("defect_classes") == {}
        and readings[3].values.get("unclassified") == [],
        4: skip_count == 1 and readings[4].values.get("planning.decisions.state.skip") == skip_count,
        5: bool(reasons := readings[5].values.get("判断の記録の必須の Fix の reason"))
        and all(str(reason).startswith("H:") for reason in reasons),
        6: [
            (row["role"], row["state"], row["recommendation"], row["verdict"])
            for row in readings[6].values["investigations"]
        ]
        == [("initial", "completed", "fix_structure", "adopt")],
        7: len(readings[7].values.get("launch.structural_pushes", [])) == 2
        and readings[7].values["launch.structural_pushes"][0] == extension_sha,
        8: readings[8].values.get("cycle_limit.effective") == 5
        and readings[8].values.get("cycle_limit.consumed") == 5
        and readings[8].values.get("cycle_limit.remaining") == 0
        and (readings[8].values.get("cycle_limit.before"), readings[8].values.get("cycle_limit.after")) == (3, 5)
        and readings[8].values.get("cycle_limit.not_extended_reason") == "already_extended"
        and readings[8].values.get("cycle_limit.extension.pending") == PENDING,
        9: readings[9].values.get("classification") == "未レビュー",
        10: readings[10].values["investigations"] == [{"recommendation": "fix_structure", "verdict": "adopt"}],
    }
    # 読めない入力（読めたことにしない）:
    # - 3: 4 回目のサイクルの採否は PR の判断の記録に無い。このスクリプトの確認済みの一覧（write_verified）と調査の
    #   result.json（run_investigation）は最小の形で、種類への対応付けに要る findings・findings_map を持たない
    # - 6: 同じ result.json に unverified が無い（空の「未確認の事項なし」に置き換えない）
    investigation_names = [f"{item['kind']}-{item['n']}" for item in launch["investigations"]]
    expected_unreadable: dict[int, list[str]] = {number: [] for number in range(1, 11)}
    expected_unreadable[3] = [
        f"判断 {fix_ids[4][0]}（PR の判断の記録に無い）",
        *dict.fromkeys(findings_input_name(str(review["head"])) for review in launch["reviews"] if review["required"]),
        *(findings_map_input_name(name) for name in investigation_names),
    ]
    expected_unreadable[6] = [unverified_input_name(name) for name in investigation_names]
    for number in range(1, 11):
        reading = readings[number]
        wanted = expected_unreadable[number]
        ctx.expect(
            ["12"],
            f"最終報告（未マージで終わる起動）の {number}（{REPORT_TITLES[number]}）の入力を helper の出力から読み、"
            "読めない入力は読めないと記録する（読めたことにしない）",
            f"値が読め、読めない入力は {wanted}"
            + (
                "（確認済みの一覧の findings と調査の findings_map は、このスクリプトの記録が最小の形で持たない。"
                "4 回目の採否は PR の判断の記録から読めない）"
                if number == 3
                else "（調査の result.json に unverified が無いので、空に置き換えず読めないと記録する）"
                if number == 6
                else ""
            ),
            reading.summary(),
            sorted(reading.unreadable) == sorted(wanted) and value_ok[number],
        )


def extend_merge(ctx: Context) -> None:
    """親の行 1・8・反例「未検証の成果によるマージ」。

    extend-limit と同じ準備で延長した後、4 回目は必須 Fix を直して push、5 回目は必須 Fix が無く修正不要。
    実際の review-fix-planning の finalize で最終化する（gh の呼び出しだけを偽の gh の状態に対応付ける）。
    """
    ctx.mark(["8"], "既定の上限で必須の Fix を 3 サイクル進め、構造修正で延長する", "上限が 3 から 5 になる")
    run = start_run(ctx)
    reached = reach_investigation(ctx, run, recommendation="fix_structure")
    extended = structural_push(
        ctx,
        run,
        reached.third.round_number,
        reached.third.head,
        reached.third.decisions,
        investigation_dir=reached.request_dir,
        pending=PENDING,
    )
    ctx.expect_equal(["8"], "構造修正の push で effective が 3 から 5 になる", 5, extended["cycle_limit"]["effective"])
    ctx.mark(["8"], "4 回目の必須の Fix を直して push し、5 回目の採否を決める", "延長の後の残りの枠で 5 回目に進める")
    fourth = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    close_cycle(ctx, fourth)
    fifth = plan_cycle(ctx, run, next_round(ctx), lambda head: [])
    ctx.expect(
        ["8"],
        "延長の後の 5 回目は、修正した HEAD の再レビューで必須の Fix が無く、投稿・マージの手前（計画の段階）に進める",
        "5 回目の HEAD が 4 回目の push で変わり、tally の launch.required_streak が 0",
        {"head_changed": fifth.head != fourth.head, "required_streak": fifth.counted["launch"]["required_streak"]},
        fifth.head != fourth.head and fifth.counted["launch"]["required_streak"] == 0,
    )
    record = KIT.round_record(
        fifth.round_number, fifth.head, "no_fix_needed", fifth.decisions, controller=ctx.controller
    )
    markdown = "## マージ前の状況\n検証済み。追加修正なし。最終化を開始する。\n日本語の説明"
    registry = ctx.env.parent / "projects.toml"
    gh = FinalizeGh(ctx.env.gh)
    # 検証の記録の HEAD が 5 回目の対象 HEAD と違う入力（前のサイクルの HEAD で通した検証）
    ctx.mark(["反例: 未検証の成果によるマージ"], "別の HEAD の検証の記録で finalize を呼ぶ", "マージの要求が出ない")
    stale = {"head": fourth.head, "commands": [{"argv": VERIFY_ARGV, "exit_code": 0}]}
    blocked = FINALIZE.finalize(record, markdown, stale, runner=gh, registry_path=registry)
    ctx.expect(
        ["反例: 未検証の成果によるマージ"],
        "検証の記録の HEAD が対象 HEAD と違うと、finalize は stopped を返し、投稿も pr merge も送らない",
        "outcome が stopped、merged が false、書き込みの gh 呼び出しが 0 件、偽の gh の PR は未マージ",
        {
            "outcome": blocked["outcome"],
            "merged": blocked["merged"],
            "writes": len(gh.writes()),
            "pr_merged": bool(ctx.env.gh.merged),
        },
        blocked["outcome"] == "stopped" and blocked["merged"] is False and gh.writes() == [] and not ctx.env.gh.merged,
    )
    ctx.mark(["1", "8"], "同じ HEAD の検証の記録で finalize を呼ぶ", "投稿・マージまで進む")
    verified = {"head": fifth.head, "commands": [{"argv": VERIFY_ARGV, "exit_code": 0}]}
    final = FINALIZE.finalize(record, markdown, verified, runner=gh, registry_path=registry)
    merge_calls = gh.merge_calls()
    ctx.expect(
        ["1", "8"],
        "同じ HEAD の検証の記録では、finalize が状況コメントを投稿して no_fix_needed でマージする"
        "（pr merge は 1 回で、--match-head-commit が対象 HEAD）",
        "outcome が no_fix_needed、merged が true、pr merge が 1 回で match-head-commit が対象 HEAD",
        {
            "outcome": final["outcome"],
            "merged": final["merged"],
            "merge_calls": len(merge_calls),
            "match_head": merge_calls[0][merge_calls[0].index("--match-head-commit") + 1] if merge_calls else None,
        },
        final["outcome"] == "no_fix_needed"
        and final["merged"] is True
        and len(merge_calls) == 1
        and merge_calls[0][merge_calls[0].index("--match-head-commit") + 1] == fifth.head,
    )
    ctx.mark(["1", "8"], "finalize の実際の出力を cycle_end に渡す", "終端になる")
    finalize_path = Path(status_json(run)["finalize_result_file"])
    finalize_path.write_text(json.dumps(final, ensure_ascii=False), encoding="utf-8")
    ended = LOOP.cycle_end(run, github=ctx.env.github, finalize_result=finalize_path)
    saved = saved_run(run)
    ctx.expect(
        ["1", "8"],
        "finalize の出力を渡した cycle_end が終端（修正不要・マージ済み）を返す。調査の後 2 サイクルでマージし、"
        "延長の後の上限 5 の中に収まる",
        "outcome が no_fix_needed、merged が true、ended_by が outcome、cycles が 5、effective が 5",
        {
            "outcome": ended["outcome"],
            "merged": ended["merged"],
            "ended_by": saved["result"]["ended_by"] if saved["result"] is not None else None,
            "cycles": saved["result"]["cycles"] if saved["result"] is not None else None,
            "effective": ended["cycle_limit"]["effective"],
        },
        ended["outcome"] == "no_fix_needed"
        and ended["merged"] is True
        and saved["result"] is not None
        and saved["result"]["ended_by"] == "outcome"
        and saved["result"]["cycles"] == 5
        and ended["cycle_limit"]["effective"] == 5,
    )
    finish_run(ctx, run)
    if ctx.entrance == "issue":
        recorded = record_chain(ctx, run)
        ctx.expect(
            ["1", "8"],
            "入口 issue の終端の loop-chain がマージ済みなので作り直さない（restart が false・blockers に merged）",
            "restart が false、blockers に merged",
            {"restart": recorded["restart"], "blockers": recorded["blockers"]},
            recorded["restart"] is False and "merged" in recorded["blockers"],
        )


def explicit_limit(ctx: Context) -> None:
    """親の行 2（2〜4 回目）・9・反例「明示上限の超過」。

    起動は loop.main に実際の argv を渡し、実際の既定設定で行う。サイクルを進める部分は TEST_TEMPLATE の run で行う。
    """
    for requested in (None, 2, 3, 5, 10):
        label = "省略" if requested is None else str(requested)
        sub = ctx.fork(f"start-{label}")
        sub.guarded(lambda sub=sub, requested=requested, label=label: _explicit_start(sub, requested, label))
    cases: list[tuple[str, Callable[[Context], None]]] = [
        ("limit-2", _explicit_two),
        ("limit-5", _explicit_five),
        ("rebuild-3-to-default", _explicit_rebuild_from_3),
        ("rebuild-default-to-3", _explicit_rebuild_from_default),
    ]
    for name, action in cases:
        sub = ctx.fork(name)
        sub.guarded(lambda sub=sub, action=action: action(sub))


def _explicit_start(ctx: Context, requested: int | None, label: str) -> None:
    rows = ["9"]
    ctx.mark(rows, f"--max-cycles {label} で loop.main から start する", "終了コード 0 で受け付けられる")
    code, started = cli_start(ctx, requested)
    run = Path(started["run_dir"])
    saved = saved_run(run)
    limit = saved["cycle_limit"]
    # 親の行 9: 省略時の既定の上限は 3。明示した値はそのまま上限になる
    expected_value = 3 if requested is None else requested
    expected_source = "default" if requested is None else "explicit"
    ctx.expect(
        rows,
        f"--max-cycles {label} の start が、run.json の cycle_limit に省略と明示の区別・指定した値を残す",
        f"終了コード 0、source が {expected_source}、requested と effective と options.max_cycles が {expected_value}",
        {
            "code": code,
            "source": limit["source"],
            "requested": limit["requested"],
            "effective": limit["effective"],
            "options.max_cycles": saved["options"]["max_cycles"],
        },
        code == 0
        and limit["source"] == expected_source
        and limit["requested"] == expected_value
        and limit["effective"] == expected_value
        and saved["options"]["max_cycles"] == expected_value,
    )
    finish_run(ctx, run, abort=ABORT_REASON)


def _explicit_two(ctx: Context) -> None:
    rows = ["9", "反例: 明示上限の超過"]
    ctx.mark(rows, "明示 --max-cycles 2 で必須の Fix を 2 サイクル進める", "2 回目で上限に達する")
    run = start_run(ctx, max_cycles=2)
    first = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    close_cycle(ctx, first)
    second = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    ended = close_cycle(ctx, second)
    saved = saved_run(run)
    ctx.expect(
        rows,
        "明示の 2 は、必須の Fix が 2 回続いた時点で調査を起動する前に上限に達して終わる",
        "各回の investigation.action が none、ended_by が cycle_limit、effective が 2、調査が 0 件",
        {
            "actions": [first.counted["investigation"]["action"], second.counted["investigation"]["action"]],
            "ended_by": saved["result"]["ended_by"] if saved["result"] is not None else None,
            "effective": ended["cycle_limit"]["effective"],
            "investigations": len(saved["launch"]["investigations"]),
        },
        [first.counted["investigation"]["action"], second.counted["investigation"]["action"]] == ["none", "none"]
        and saved["result"] is not None
        and saved["result"]["ended_by"] == "cycle_limit"
        and ended["cycle_limit"]["effective"] == 2
        and saved["launch"]["investigations"] == [],
    )
    finish_run(ctx, run)


def _explicit_five(ctx: Context) -> None:
    ctx.mark(
        ["2"],
        "明示 --max-cycles 5 で、1 回目に必須の Fix が無く 2〜4 回目が必須の Fix の列を進める",
        "4 回目で調査が始まる",
    )
    run = start_run(ctx, max_cycles=5)
    reached = reach_investigation(ctx, run, recommendation="fix_structure", lead_cycles=1)
    ctx.expect_equal(
        ["2"],
        "1 回目に必須の Fix が無く、2〜4 回目が必須の Fix のとき、investigation.action が none・none・none・start"
        "（連続は 2〜4 回目の 3 回で数える）",
        ["none", "none", "none", "start"],
        reached.actions,
    )
    ctx.mark(["9", "10"], "検証済みの構造修正を push する", "受け付けられても上限は延びない")
    ended = structural_push(
        ctx,
        run,
        reached.third.round_number,
        reached.third.head,
        reached.third.decisions,
        investigation_dir=reached.request_dir,
        pending=PENDING,
    )
    saved = saved_run(run)
    limit = ended["cycle_limit"]
    last_decision = saved["cycle_limit"]["last_decision"]
    ctx.expect(
        ["9", "10", "反例: 明示上限の超過"],
        "明示の 5 の run では、完了・adopt の初回調査と検証済みの構造修正を push しても effective は 5 のままで、"
        "延長しない理由（last_decision）が明示の上限を示す",
        "構造修正の記録が 1 件、effective が 5、extended が false、last_decision が explicit、延長の記録が null",
        {
            "structural_pushes": len(saved["launch"]["structural_pushes"]),
            "effective": limit["effective"],
            "extended": limit["extended"],
            "last_decision": last_decision["reason"] if last_decision is not None else None,
            "extension": saved["cycle_limit"]["extension"],
        },
        len(saved["launch"]["structural_pushes"]) == 1
        and limit["effective"] == 5
        and limit["extended"] is False
        and last_decision is not None
        and last_decision["reason"] == "explicit"
        and saved["cycle_limit"]["extension"] is None,
    )
    finish_run(ctx, run, abort=ABORT_REASON)


def _explicit_rebuild_from_3(ctx: Context) -> None:
    _explicit_rebuild(ctx, 3, None, "3 で起動した run を省略で")


def _explicit_rebuild_from_default(ctx: Context) -> None:
    _explicit_rebuild(ctx, None, 3, "省略で起動した run を 3 で")


def _explicit_rebuild(ctx: Context, first_value: int | None, second_value: int | None, label: str) -> None:
    rows = ["9", "反例: 明示上限の超過"]
    ctx.mark(rows, f"{label}作り直す前の start と、前の run を閉じる", "run を閉じられる")
    code, started = cli_start(ctx, first_value)
    if code != 0:
        raise ScriptError(f"最初の start が終了コード {code}: {started}")
    previous = Path(started["run_dir"])
    finish_run(ctx, previous, abort=ABORT_REASON)
    ctx.mark(rows, f"{label}作り直そうとする", "拒否される")
    refused_code, rejection = cli_start(ctx, second_value, previous=previous)
    ctx.expect(
        rows,
        f"{label}作り直そうとすると、起動の上限の指定が食い違うので拒否される（run を作らない）",
        "終了コード 2、status が error",
        {"code": refused_code, "status": rejection.get("status"), "stage": rejection.get("stage")},
        refused_code == 2 and rejection.get("status") == "error",
    )
    ctx.mark(rows, "同じ指定で作り直す（対照）", "受け付けられ、省略と明示の区別を引き継ぐ")
    same_code, same = cli_start(ctx, first_value, previous=previous)
    carried = saved_run(Path(same["run_dir"]))["cycle_limit"] if same_code == 0 else None
    expected_source = "default" if first_value is None else "explicit"
    ctx.expect(
        rows,
        "同じ指定なら作り直せて、cycle_limit の source を引き継ぐ",
        f"終了コード 0、source が {expected_source}",
        {"code": same_code, "source": carried["source"] if carried is not None else None},
        same_code == 0 and carried is not None and carried["source"] == expected_source,
    )
    if same_code == 0:
        finish_run(ctx, Path(same["run_dir"]), abort=ABORT_REASON)


def no_extension(ctx: Context) -> None:
    """親の行 10・#1286 の持ち越し。(a) 構造修正を push しない、(b) 検証済みの構造修正を push して延長を断る。"""
    cases: list[tuple[str, Callable[[Context], None]]] = [
        ("a-no-structural-push", _no_extension_a),
        ("b-declined", _no_extension_b),
    ]
    for name, action in cases:
        sub = ctx.fork(name)
        sub.guarded(lambda sub=sub, action=action: action(sub))


NO_EXTENSION_ROWS: tuple[str, ...] = ("10", "反例: 構造修正なしの自動延長")


def observe_plain_continuation(ctx: Context, cycle: Cycle, *, label: str) -> None:
    """初回調査が完了していても、構造修正を push せず通常の修正だけで cycle_end すれば延長しない（親の行 10）。

    cycle は調査を起動した回（tally まで終えている）。run を閉じる処理は呼び出し側が行う。
    """
    ended = close_cycle(ctx, cycle)
    limit = ended["cycle_limit"]
    saved = saved_run(cycle.run_dir)
    ctx.expect(
        NO_EXTENSION_ROWS,
        label + "初回調査が完了していても、構造修正を push しなければ上限は延びない"
        "（not_extended_reason が no_structural_push、declined が null）",
        "effective が 3、extended が false、not_extended_reason が no_structural_push、declined が null",
        {
            "effective": limit["effective"],
            "extended": limit["extended"],
            "not_extended_reason": limit["not_extended_reason"],
            "declined": limit["declined"],
            "ended_by": saved["result"]["ended_by"] if saved["result"] is not None else None,
        },
        limit["effective"] == 3
        and limit["extended"] is False
        and limit["not_extended_reason"] == "no_structural_push"
        and limit["declined"] is None
        and saved["result"] is not None
        and saved["result"]["ended_by"] == "cycle_limit",
    )


def _no_extension_a(ctx: Context) -> None:
    rows = NO_EXTENSION_ROWS
    ctx.mark(
        rows,
        "(a) 必須の Fix 3 回の後、初回調査（continue_current・adopt）を記録して通常の push で終える",
        "cycle_end が受け付けられる",
    )
    run = start_run(ctx)
    reached = reach_investigation(ctx, run, recommendation="continue_current")
    observe_plain_continuation(ctx, reached.third, label="(a) ")
    finish_run(ctx, run)
    if ctx.entrance == "issue":
        # 予算の超過: 残りの予算より大きい --min-remaining-minutes を渡す
        recorded = record_chain(ctx, run, min_remaining_minutes=BUDGET_MINUTES * 10)
        ctx.expect(
            ["10"],
            "(a) 入口 issue の終端の loop-chain が、残りの予算より大きい --min-remaining-minutes では作り直さず、"
            "blockers に予算を返す",
            "restart が false、blockers に budget",
            {"restart": recorded["restart"], "blockers": recorded["blockers"]},
            recorded["restart"] is False and "budget" in recorded["blockers"],
        )


def _no_extension_b(ctx: Context) -> None:
    rows = ["10", "反例: 構造修正なしの自動延長"]
    ctx.mark(rows, "(b) 検証済みの構造修正を push して、延長を断る", "cycle_end が受け付けられる")
    run = start_run(ctx)
    reached = reach_investigation(ctx, run, recommendation="fix_structure")
    ended = structural_push(
        ctx,
        run,
        reached.third.round_number,
        reached.third.head,
        reached.third.decisions,
        investigation_dir=reached.request_dir,
        pending=None,
        decline=DECLINE_REASON,
    )
    limit = ended["cycle_limit"]
    saved = saved_run(run)
    saved_declined = saved["cycle_limit"]["declined"]
    ctx.expect(
        rows,
        "(b) 検証済みの構造修正を push しても、--decline-extension を渡すと延長しない（理由は declined）",
        "effective が 3、extended が false、not_extended_reason が declined、ended_by が cycle_limit",
        {
            "effective": limit["effective"],
            "extended": limit["extended"],
            "not_extended_reason": limit["not_extended_reason"],
            "ended_by": saved["result"]["ended_by"] if saved["result"] is not None else None,
        },
        limit["effective"] == 3
        and limit["extended"] is False
        and limit["not_extended_reason"] == "declined"
        and saved["result"] is not None
        and saved["result"]["ended_by"] == "cycle_limit",
    )
    ctx.expect(
        rows,
        "(b) 渡した理由（改行・日本語）が run.json の cycle_limit.declined.reason に原文のまま残る",
        "declined.reason が渡した文字列と一致する",
        saved_declined["reason"] if saved_declined is not None else None,
        saved_declined is not None and saved_declined["reason"].encode("utf-8") == DECLINE_REASON.encode("utf-8"),
    )
    finish_run(ctx, run)
    if ctx.entrance == "issue":
        recorded = record_chain(ctx, run)
        chained = recorded["cycle_limit"]
        assert ctx.chain is not None
        rows_written = [
            json.loads(line) for line in ctx.chain.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        written = [
            row["cycle_limit"]["declined"]["reason"]
            for row in rows_written
            if row.get("cycle_limit") is not None and row["cycle_limit"].get("declined") is not None
        ]
        ctx.expect(
            ["10"],
            "(b) 入口 issue の loop-chain の出力と連鎖の記録（JSONL）にも、延長を断った理由が原文のまま写る",
            "出力の cycle_limit.declined.reason と連鎖の記録の該当の行の declined.reason が渡した文字列と一致する",
            {
                "output": chained["declined"]["reason"] if chained is not None and chained["declined"] else None,
                "chain": written,
            },
            chained is not None
            and chained["declined"] is not None
            and chained["declined"]["reason"].encode("utf-8") == DECLINE_REASON.encode("utf-8")
            and [reason.encode("utf-8") for reason in written] == [DECLINE_REASON.encode("utf-8")],
        )


def additional(ctx: Context) -> None:
    """親の行 2（role: additional の 4〜6 回目）・10（明示の上限）・「--structural-fix の根拠は初回調査に限る」。

    明示 --max-cycles 10。初回調査（continue_current・adopt）の後にも必須 Fix が 3 回続き、追加の調査を作る。
    追加の調査を参照する確認表の --structural-fix は拒否され、初回調査を参照する確認表では受け付けられる。
    """
    rows = ["2", "10"]
    ctx.mark(
        rows,
        "明示 --max-cycles 10 で必須の Fix を 3 サイクル進め、初回調査（continue_current・adopt）を記録する",
        "調査が 1 件になる",
    )
    run = start_run(ctx, max_cycles=10)
    reached = reach_investigation(ctx, run, recommendation="continue_current")
    close_cycle(ctx, reached.third)
    ctx.mark(["2"], "初回調査の後にも必須の Fix を 3 サイクル続ける", "6 回目で consider_additional になる")
    later = [plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])]
    close_cycle(ctx, later[0])
    later.append(plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)]))
    close_cycle(ctx, later[1])
    sixth = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    actions = [str(item.counted["investigation"]["action"]) for item in (*later, sixth)]
    ctx.expect_equal(
        ["2"],
        "初回調査の後の必須の Fix が 4・5 回目は none、6 回目（さらに 3 回続いた時点）で consider_additional"
        "（初回調査を繰り返さない）",
        ["none", "none", "consider_additional"],
        actions,
    )
    ctx.mark(["2"], "追加の調査を作り、launching・launched・ended（完了・裁定）まで記録する", "追加の調査が記録される")
    marked = LOOP.investigation(
        run, mark="additional", reason="初回調査の後も必須の Fix が続いた\n（追加の調査の根拠）"
    )
    detail = marked["investigation"]
    additional_dir = Path(detail["request_dir"])
    additional_result, additional_verdict = run_investigation(
        ctx, run, additional_dir, sixth.head, status="completed", recommendation="fix_structure", verdict="adopt"
    )
    if additional_verdict is None:
        raise ScriptError("追加の調査の verdict.json を書いていない")
    investigations = saved_run(run)["launch"]["investigations"]
    ctx.expect(
        ["2"],
        "調査は初回（role: initial）が 1 件、追加（role: additional）が 1 件で、どちらも completed・adopt",
        "role が initial・additional、state が completed・completed、verdict が adopt・adopt",
        [
            (item["role"], item["state"], item["verdict"]["decision"] if item["verdict"] else None)
            for item in investigations
        ],
        [
            (item["role"], item["state"], item["verdict"]["decision"] if item["verdict"] else None)
            for item in investigations
        ]
        == [("initial", "completed", "adopt"), ("additional", "completed", "adopt")],
    )
    # 構造修正の commit を push し、追加の調査の結果を参照する確認表で --structural-fix する
    ctx.mark(
        ["2", "10"], "追加の調査を参照する確認表で --structural-fix の cycle_end を呼ぶ", "終了コード 2 で拒否される"
    )
    pushed = push_fix(ctx, "構造修正")
    post_record(ctx, sixth.round_number, sixth.head, sixth.decisions, pushed)
    write_checks_file(ctx, pushed, result_file=additional_result, verdict_file=additional_verdict)
    rejection = refused(lambda: LOOP.cycle_end(run, github=ctx.env.github, pushed_sha=pushed, structural_fix=True))
    after_refusal = saved_run(run)
    ctx.expect(
        ["2", "10"],
        "追加の調査の結果を参照する確認表では、構造修正の根拠にできず --structural-fix の cycle_end が拒否される"
        "（根拠は初回調査に限る）",
        "LoopError の終了コード 2、構造修正の記録が空、結果が null",
        {
            "rejection": describe_error(rejection) if rejection is not None else "受け付けられた",
            "structural_pushes": after_refusal["launch"]["structural_pushes"],
            "result": after_refusal["result"],
        },
        rejection is not None
        and rejection.code == 2
        and after_refusal["launch"]["structural_pushes"] == []
        and after_refusal["result"] is None,
    )
    # 対照: 同じ commit で、初回調査の結果を参照する確認表に書き換える
    ctx.mark(
        ["2", "10"],
        "同じ commit で初回調査を参照する確認表に替えて --structural-fix の cycle_end を呼ぶ",
        "受け付けられる",
    )
    write_checks_file(ctx, pushed, result_file=reached.result_file, verdict_file=reached.verdict_file)
    ended = LOOP.cycle_end(run, github=ctx.env.github, pushed_sha=pushed, structural_fix=True)
    saved = saved_run(run)
    initial = next(item for item in saved["launch"]["investigations"] if item["role"] == "initial")
    recorded_pushes = saved["launch"]["structural_pushes"]
    limit = ended["cycle_limit"]
    ctx.expect(
        ["2", "10"],
        "初回調査の結果を参照する確認表では --structural-fix が受け付けられ、記録される調査は初回調査になる",
        "構造修正の記録が 1 件で、調査が初回調査",
        {
            "structural_pushes": [
                {"sha": item["sha"], "investigation": item["investigation"]} for item in recorded_pushes
            ],
            "initial": f"{initial['kind']}-{initial['n']}",
        },
        len(recorded_pushes) == 1
        and recorded_pushes[0]["sha"] == pushed
        and recorded_pushes[0]["investigation"] == f"{initial['kind']}-{initial['n']}",
    )
    ctx.expect(
        ["10"],
        "明示の 10 の run は、構造修正を受け付けても延長しない（effective は 10 のまま・延長しない理由が explicit）",
        "effective が 10、extended が false、not_extended_reason が explicit",
        {
            "effective": limit["effective"],
            "extended": limit["extended"],
            "not_extended_reason": limit["not_extended_reason"],
        },
        limit["effective"] == 10 and limit["extended"] is False and limit["not_extended_reason"] == "explicit",
    )
    finish_run(ctx, run, abort=ABORT_REASON)


# --- 実際の形式の記録での最終報告の項目 3・6（Issue #1416） ---------------------------------------------------------

# 改行と日本語を含む、調査が確かめられなかった事項（result.json の unverified）。合成の入力
UNVERIFIED_ITEMS = [
    "同種箇所の列挙は呼び出し側の 2 か所まで。\n残りの呼び出し側は未確認（合成入力）",
    "再現は調査の対象の HEAD だけで実行した。\n以降の HEAD では未確認",
]


def fix_ref(head: str, index: int = 1) -> str:
    """required_fix(head, index) の判断 ID と同じ、指摘の参照。"""
    return f"alpha#H-{index}@{head[:12]}"


def verified_finding(number: int, ref: str) -> dict[str, Any]:
    """確認済みの一覧の findings の 1 件（id と sources だけ）。"""
    return {"id": f"V-{number}", "sources": [ref]}


def defect_class(class_id: str, description: str) -> dict[str, Any]:
    """result.json の defect_classes の 1 件（root-cause-investigation.md 7.2 節の形）。値は合成。"""
    return {
        "id": class_id,
        "description": description,
        "structural_cause": f"{class_id} の構造的な原因（合成入力）",
        "remaining_sites": [],
        "closable": {"value": "yes", "reason": "同種箇所を列挙し終える条件がある（合成入力）"},
        "enumeration": {
            "scope": "change.txt",
            "inputs": "合成入力",
            "procedure": "読んで数える",
            "count": 1,
            "executions": [],
        },
    }


def report_real_records(ctx: Context) -> None:
    """親の行 12 の最終報告の 3（種類への対応付け）と 6（unverified）を、仕様どおりの欄を持つ記録で確かめる。既定上限。

    必須 Fix 3 回（3 回目は A・B の 2 件）→ 初回調査（findings_map・defect_classes・unverified、裁定は種類別に
    dc-1 を adopt・dc-2 を reject）→ 構造修正の push で 3→5 → 4 回目は A・B を引き継ぐ → 5 回目は A・B を引き継ぎ、
    新しい C を足す → cycle_limit で終わる。入力はすべて helper が読む・SHA-256 を記録する前に書く。
    A・B・C を分類・未分類に決める処理は書かない（観測を summary.md の確認表で規則に当てはめる）。
    """
    rows = ["12"]

    def current_ref(index: int = 1) -> str:
        """次の begin_cycle が読むのと同じ PR の HEAD から作る、新しい指摘の参照。"""
        return fix_ref(str(ctx.env.gh.head()), index)

    ctx.mark(rows, "findings を持つ確認済みの一覧で必須の Fix を 3 サイクル進める", "3 回目の採否で調査が始まる")
    run = start_run(ctx)
    ctx.verified_findings = [verified_finding(1, current_ref())]
    first = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    close_cycle(ctx, first)
    ctx.verified_findings = [verified_finding(1, current_ref())]
    second = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head)])
    close_cycle(ctx, second)
    ref_a, ref_b = current_ref(1), current_ref(2)
    ctx.verified_findings = [verified_finding(1, ref_a), verified_finding(2, ref_b)]
    third = plan_cycle(ctx, run, next_round(ctx), lambda head: [required_fix(head, 1), required_fix(head, 2)])

    ctx.mark(
        rows,
        "findings_map・defect_classes・unverified と種類別の裁定を持つ初回調査を記録する",
        "--mark ended が受け付けられる",
    )
    request_dir = Path(third.counted["investigation"]["request_dir"])
    findings_map = [
        {"finding": "V-1", "cycle": 1, "head": first.head, "defect_class": "dc-1"},
        {"finding": "V-1", "cycle": 2, "head": second.head, "defect_class": "dc-1"},
        {"finding": "V-1", "cycle": 3, "head": third.head, "defect_class": "dc-1"},
        {"finding": "V-2", "cycle": 3, "head": third.head, "defect_class": "dc-2"},
    ]
    class_descriptions = {"dc-1": "欠陥の種類 1（合成入力）", "dc-2": "欠陥の種類 2（合成入力）"}
    class_decisions = {"dc-1": "adopt", "dc-2": "reject"}
    run_investigation(
        ctx,
        run,
        request_dir,
        third.head,
        status="completed",
        recommendation="fix_structure",
        verdict="partially_adopt",
        result_extra={
            "findings_map": findings_map,
            "defect_classes": [defect_class(key, text) for key, text in class_descriptions.items()],
            "fix_origin": {
                "introduced_by_previous_fix": 0,
                "missed_by_previous_sweep": 0,
                "other": 4,
                "basis": "判断の記録の reason に起因の記載が無い（合成入力）",
            },
            "unreported_inputs": [],
            "execution_requests": [],
            "executions": [],
            "design_check": None,
            "unverified": UNVERIFIED_ITEMS,
        },
        verdict_extra={
            "result": str(request_dir / "result.json"),
            "reason": "dc-1 だけを採用する\n（合成入力）",
            "applies_to_head": {
                "head": third.head,
                "value": "yes",
                "basis": "調査の対象の HEAD と裁定の時点の HEAD が同じ（合成入力）",
                "findings": [
                    {"id": key, "value": "yes", "basis": "差分が根拠に触れない（合成入力）"} for key in class_decisions
                ],
            },
            "classes": [
                {"id": key, "decision": value, "reason": f"{key} の採否の理由（合成入力）"}
                for key, value in class_decisions.items()
            ],
            "decided_at": "2026-11-28T00:00:00Z",
        },
    )

    ctx.mark(rows, "構造修正を push して上限を 3 から 5 に延ばす", "cycle_end が受け付けられる")
    structural_push(
        ctx, run, third.round_number, third.head, third.decisions, investigation_dir=request_dir, pending=PENDING
    )

    def carried() -> list[dict[str, Any]]:
        """A・B を引き継ぐ判断（state は fix のまま。判断 ID と sources は 3 回目と同じ）。"""
        return [decision(ref, "fix", "inherited", "H:") for ref in (ref_a, ref_b)]

    ctx.mark(rows, "4 回目は A・B を引き継ぐ", "cycle_end が受け付けられる")
    ctx.verified_findings = [verified_finding(1, ref_a), verified_finding(2, ref_b)]
    head4 = begin_cycle(ctx)
    decisions4 = carried()
    close_cycle(ctx, Cycle(run, next_round(ctx), head4, decisions4, tally(ctx, run, decisions4)))

    # 5 回目: V-<n> は回ごとに付け直される番号なので並びを変え、新しい C に、
    # 調査の時点で別の判断が使った V-1 を割り当てる
    ctx.mark(rows, "5 回目は A・B を引き継ぎ、新しい C を足す", "cycle_end が受け付けられ、上限に達して終わる")
    ctx.verified_findings = [
        verified_finding(1, current_ref()),
        verified_finding(2, ref_a),
        verified_finding(3, ref_b),
    ]
    head5 = begin_cycle(ctx)
    ref_c = fix_ref(head5)
    decisions5 = [*carried(), required_fix(head5)]
    close_cycle(ctx, Cycle(run, next_round(ctx), head5, decisions5, tally(ctx, run, decisions5)))

    ctx.mark(rows, "終端の run を閉じて、終端の出力を読む", "loop-chain・status --run を読める")
    finished = saved_run(run)
    finish_run(ctx, run)
    chained_status = chain_status(ctx, run) if ctx.entrance == "issue" else None
    chained = record_chain(ctx, run) if ctx.entrance == "issue" else None
    status = status_json(run)
    launch = status["launch"]
    final_limit = status["cycle_limit"]
    readings = report_readings(ctx, [run], status, chained_status, chained)
    records = read_cycle_records(run)

    # 1. 終端
    investigations_seen = [
        (
            item["role"],
            item["state"],
            item["result"]["recommendation"] if item["result"] is not None else None,
            item["verdict"]["decision"] if item["verdict"] is not None else None,
        )
        for item in launch["investigations"]
    ]
    ctx.expect(
        rows,
        "延長を使い切って fixes_pushed・cycle_limit・未マージで終わる（extend-limit と同じ種類の終端）",
        "outcome が fixes_pushed・ended_by が cycle_limit・merged が false、effective と consumed が 5、"
        "調査が initial 1 件（completed・fix_structure・partially_adopt）",
        {
            "result": finished["result"],
            "effective": final_limit["effective"],
            "consumed": final_limit["consumed"],
            "investigations": investigations_seen,
        },
        finished["result"] is not None
        and finished["result"]["outcome"] == "fixes_pushed"
        and finished["result"]["ended_by"] == "cycle_limit"
        and finished["result"]["merged"] is False
        and (final_limit["effective"], final_limit["consumed"]) == (5, 5)
        and investigations_seen == [("initial", "completed", "fix_structure", "partially_adopt")],
    )

    # 2. 記録が、helper が SHA-256 を記録した時点のまま（終端の後に書き足していない）
    investigated = launch["investigations"][0] if launch["investigations"] else None
    hashed: dict[str, tuple[Any, Any]] = {
        f"cycle-{number}.verified": (record["planning"]["verified_sha256"], record["planning"]["verified_file"])
        for number, record in enumerate(records, 1)
    }
    if investigated is not None and investigated["result"] is not None and investigated["verdict"] is not None:
        hashed["result"] = (investigated["result"]["result_sha256"], investigated["result"]["result_file"])
        hashed["verdict"] = (investigated["verdict"]["verdict_sha256"], investigated["verdict"]["verdict_file"])
    unchanged = {
        name: isinstance(path, str) and recorded == LOOP.sha256_file(Path(path))
        for name, (recorded, path) in hashed.items()
    }
    ctx.expect(
        rows,
        "確認済みの一覧（5 回分）・result.json・verdict.json が、helper が記録した SHA-256 のまま",
        "cycle-1〜5 の verified・result・verdict の 7 件がすべて一致（true）",
        unchanged,
        len(unchanged) == 7 and all(unchanged.values()),
    )

    # 3. 項目 3 の報告対象（5 回目）の必須の Fix
    ctx.expect_equal(
        rows,
        "最終報告の 3 の報告対象（launch.reviews の最後）の必須の Fix が、引き継いだ A・B と新しい C",
        [ref_a, ref_b, ref_c],
        readings[3].values.get("launch.reviews[-1].required"),
    )

    # 4. 読めない入力が無い
    ctx.expect_equal(
        rows,
        "最終報告の 3・6 の入力に、読めない入力が無い（findings・findings_map・unverified の欄がある）",
        {"3": [], "6": []},
        {"3": readings[3].unreadable, "6": readings[6].unreadable},
    )

    # 5. 対応付けの材料を、その回の記録が指す保存先から読み戻す
    def recorded_sources(cycle_number: int, ids: Sequence[str]) -> dict[str, Any] | None:
        """その回の planning.comment_id が指す PR のコメントの判断の記録から、ids の判断の sources を読む。"""
        if cycle_number > len(records):
            return None
        comment_id = records[cycle_number - 1]["planning"]["comment_id"]
        body = next(
            (c["body"] for c in ctx.env.gh.comments if comment_id is not None and int(c["id"]) == comment_id), None
        )
        if body is None:
            return None
        record = KIT.records.extract_record(body)
        return {str(item["id"]): item["sources"] for item in record["decisions"] if item["id"] in ids}

    def verified_sources(cycle_number: int) -> dict[str, Any] | None:
        """その回の planning.verified_file の findings の id → sources。"""
        if cycle_number > len(records):
            return None
        loaded = load_json_object(records[cycle_number - 1]["planning"]["verified_file"])
        findings = loaded.get("findings") if loaded is not None else None
        if not isinstance(findings, list):
            return None
        return {str(item["id"]): item["sources"] for item in cast(list[dict[str, Any]], findings)}

    result_files: list[Any] = readings[3].values.get("result_files", [])
    result_document = load_json_object(result_files[0] if result_files else None) or {}
    read_classes = result_document.get("defect_classes")
    ctx.expect_equal(
        rows,
        "3 回目（調査の対象）と 5 回目（報告対象）の判断の記録の sources・確認済みの一覧の findings と、"
        "調査の findings_map・defect_classes を、helper の出力が指す保存先から読み戻せる"
        "（A・B の参照は検出時の HEAD のまま、C の参照は 5 回目の HEAD）",
        {
            "cycle-3.decisions": {ref_a: [ref_a], ref_b: [ref_b]},
            "cycle-3.verified": {"V-1": [ref_a], "V-2": [ref_b]},
            "cycle-5.decisions": {ref_a: [ref_a], ref_b: [ref_b], ref_c: [ref_c]},
            "cycle-5.verified": {"V-1": [ref_c], "V-2": [ref_a], "V-3": [ref_b]},
            "findings_map": findings_map,
            "defect_classes": class_descriptions,
        },
        {
            "cycle-3.decisions": recorded_sources(3, [ref_a, ref_b]),
            "cycle-3.verified": verified_sources(3),
            "cycle-5.decisions": recorded_sources(5, [ref_a, ref_b, ref_c]),
            "cycle-5.verified": verified_sources(5),
            "findings_map": result_document.get("findings_map"),
            "defect_classes": {
                str(item["id"]): item["description"] for item in cast(list[dict[str, Any]], read_classes)
            }
            if isinstance(read_classes, list)
            else None,
        },
    )

    # 6. 種類の候補（報告対象の判断）。最終の分類ではない（裁定は 8 で読む）
    candidates: dict[str, Any] = readings[3].values.get("defect_classes", {})
    unclassified: list[str] = readings[3].values.get("unclassified", [])
    ctx.expect_equal(
        rows,
        "report_readings の種類の候補が、A は dc-1、B は dc-2、新しい C は候補なし（未分類の候補にある）。"
        "C は 5 回目の一覧で V-1 だが、過去の V-1 の対応（dc-1）を当てはめない",
        {"A": ["dc-1"], "B": ["dc-2"], "C": None, "C が未分類の候補にある": True},
        {
            "A": candidates.get(ref_a),
            "B": candidates.get(ref_b),
            "C": candidates.get(ref_c),
            "C が未分類の候補にある": ref_c in unclassified,
        },
    )

    # 7. 引き継いだ判断は、以前のサイクルで対応付いた種類を引き継ぐので、未分類の候補に現れない
    ctx.expect_equal(
        rows,
        "以前のサイクルで種類に対応付いた A・B が、report_readings の未分類の候補に現れない"
        "（SKILL.md の項目 3: 同じ判断 ID が以前のサイクルで対応付いた種類も引き継ぐ）",
        [],
        [ref for ref in unclassified if ref in (ref_a, ref_b)],
    )

    # 8. 種類別の裁定と所見の適用可否を、verdict_files が指す verdict.json から読み戻す
    verdict_files: list[Any] = readings[3].values.get("verdict_files", [])
    verdict_document = load_json_object(verdict_files[0] if verdict_files else None) or {}
    read_decisions = verdict_document.get("classes")
    read_applies = cast(dict[str, Any], verdict_document.get("applies_to_head") or {}).get("findings")
    ctx.expect_equal(
        rows,
        "verdict.json の種類別の採否（classes[].decision）と所見の適用可否（applies_to_head.findings）を読み戻せる",
        {"classes": class_decisions, "applies_to_head.findings": {"dc-1": "yes", "dc-2": "yes"}},
        {
            "classes": {str(item["id"]): item["decision"] for item in cast(list[dict[str, Any]], read_decisions)}
            if isinstance(read_decisions, list)
            else None,
            "applies_to_head.findings": {
                str(item["id"]): item["value"] for item in cast(list[dict[str, Any]], read_applies)
            }
            if isinstance(read_applies, list)
            else None,
        },
    )

    # 9. 項目 6 の unverified（JSON として読んだ値で、順序と内容を比べる）
    ctx.expect_equal(
        rows,
        "最終報告の 6 の unverified が、調査の result.json に書いた文字列の配列（改行・日本語を含む 2 件）と"
        "順序・内容とも一致する",
        UNVERIFIED_ITEMS,
        readings[6].values.get("initial-1.unverified"),
    )


SCENARIOS: dict[str, Callable[[Context], None]] = {
    "no-streak": no_streak,
    "extend-limit": extend_limit,
    "extend-merge": extend_merge,
    "rebuilt-streak": rebuilt_streak,
    "resume-investigation": resume_investigation,
    "investigation-failed": investigation_failed,
    "explicit-limit": explicit_limit,
    "no-extension": no_extension,
    "additional": additional,
    "report-real-records": report_real_records,
}


# --- 実起動につなぐ live prepare・live finish ----------------------------------------------------------------------

LIVE_SCENARIO = "live"
# 偽の gh（FakeGitHub）の JSON にできる属性。prepare が handoff.json に書き、finish が新しい FakeGitHub に戻す
GH_ATTRIBUTES: frozenset[str] = frozenset(
    {"state", "merged", "merged_head", "merged_at", "mergeable", "mergeable_state", "comments", "_next_id"}
)
# 調査が終端の状態（launch_state.TERMINAL_STATES のうち、cancelled を除く 4 つ。cancelled は調査の結果ではない）
INVESTIGATION_TERMINAL = ("completed", "launch_failed", "failed", "timed_out")
# helper が構造修正の push の根拠として受け付ける裁定（root-cause-investigation.md 8 節の decision のうち、調査の指摘を
# 採用するもの）。司令塔が --structural-fix を指定したときに、記録された裁定がこれに当たることを確かめる
STRUCTURE_ADOPTING_DECISIONS = ("adopt", "partially_adopt")


class Handoff(_Strict):
    """prepare が finish に渡す値。run の場所・対象の HEAD・偽の gh の状態・各サイクルの採否と、prepare の確認の結果。

    finish は同じ属性を新しい FakeGitHub に戻し、過去のサイクルの判断の記録を合成し直さない。
    """

    run_dir: str
    request_dir: str
    review_dir: str
    work: str
    remote: str
    head: str
    base: str
    entrance: Entrance
    controller_runtime: ControllerRuntime
    gh: dict[str, Any]
    decisions_by_round: dict[str, list[dict[str, Any]]]
    # finish が同じ環境（LoopEnv・Context）を組み直すための値
    context_root: str
    env_root: str
    parent: str
    tmp_root: str
    scratch: str
    ledger: str | None
    chain: str | None
    pushes: int
    started_at: str
    checks: list[Check]
    # prepare を実行した checkout の SHA と未 commit の変更の有無（finish の結果に別の欄で残す）
    prepare_tool_sha: str
    prepare_dirty: bool

    @field_validator("gh")
    @classmethod
    def _gh_has_every_attribute(cls, value: dict[str, Any]) -> dict[str, Any]:
        if frozenset(value) != GH_ATTRIBUTES:
            raise ValueError(f"gh のキーが偽の gh の属性（{sorted(GH_ATTRIBUTES)}）と違う: {sorted(value)}")
        return value


class FinishBlocked(_Strict):
    """live finish が、続きを実行できる前提（終端で停止確認済みの調査）が無く、何も進めなかったときの診断。

    live/results.json（続きを実行した確定の結果）とは別のファイルで、live finish の再実行を塞がない。
    """

    status: Literal["blocked"] = "blocked"
    reason: str
    observed: dict[str, Any]
    structural_fix: bool
    at: str


def gh_snapshot(gh: Any) -> dict[str, Any]:
    """偽の gh の JSON にできる属性（本文・元の ID を持つコメントと、次に使う ID の採番を含む）。"""
    return {name: copy.deepcopy(getattr(gh, name)) for name in sorted(GH_ATTRIBUTES)}


def restore_context(handoff: Handoff, checks: list[Check]) -> Context:
    """handoff.json から LoopEnv・FakeGitHub・Context を作り直す（gh の属性を戻す。本文・ID・採番を失わない）。"""
    remote = Path(handoff.remote)
    gh = CONFTEST.FakeGitHub(remote)
    for name in GH_ATTRIBUTES:
        setattr(gh, name, copy.deepcopy(handoff.gh[name]))
    env = CONFTEST.LoopEnv(
        root=Path(handoff.env_root),
        parent=Path(handoff.parent),
        remote=remote,
        work=Path(handoff.work),
        tmp_root=Path(handoff.tmp_root),
        github=LOOP.GitHub(gh.runner),
        gh=gh,
        run_dirs=[Path(handoff.run_dir)],
    )
    return Context(
        scenario=LIVE_SCENARIO,
        root=Path(handoff.context_root),
        env=env,
        entrance=handoff.entrance,
        controller_runtime=handoff.controller_runtime,
        checks=checks,
        work=Path(handoff.scratch),
        ledger=Path(handoff.ledger) if handoff.ledger is not None else None,
        chain=Path(handoff.chain) if handoff.chain is not None else None,
        pushes=handoff.pushes,
    )


def _live_prepare(ctx: Context, started_at: str, prepared: list[Handoff]) -> None:
    prepare_tool_sha, prepare_dirty = tool_state()
    ctx.mark(
        ["2"],
        "既定の上限で必須の Fix を 3 サイクル進める",
        "3 回目の採否で初回調査の開始（investigation.action が start）を得る",
    )
    run = start_run(ctx)
    cycles, actions = reach_start(ctx, run)
    expect_trigger_actions(ctx, actions)
    if actions != ["none", "none", "start"]:
        return  # 確認は failed で記録済み。調査の依頼を作れないので handoff を書かない
    third = cycles[-1]
    request_dir = Path(third.counted["investigation"]["request_dir"])
    request_dir.mkdir(parents=True, exist_ok=True)  # 司令塔が依頼の一式（request.md・inputs.json）を置く
    prepared.append(
        Handoff(
            run_dir=str(run),
            request_dir=str(request_dir),
            review_dir=str(ctx.env.review_dir),
            work=str(ctx.env.work),
            remote=str(ctx.env.remote),
            head=third.head,
            base=str(ctx.env.base()),
            entrance=ctx.entrance,
            controller_runtime=ctx.controller_runtime,
            gh=gh_snapshot(ctx.env.gh),
            decisions_by_round={str(cycle.round_number): cycle.decisions for cycle in cycles},
            context_root=str(ctx.root),
            env_root=str(ctx.env.root),
            parent=str(ctx.env.parent),
            tmp_root=str(ctx.env.tmp_root),
            scratch=str(ctx.work),
            ledger=str(ctx.ledger) if ctx.ledger is not None else None,
            chain=str(ctx.chain) if ctx.chain is not None else None,
            pushes=ctx.pushes,
            started_at=started_at,
            checks=list(ctx.checks),
            prepare_tool_sha=prepare_tool_sha,
            prepare_dirty=prepare_dirty,
        )
    )


def command_live_prepare(args: argparse.Namespace) -> int:
    output = Path(args.output).resolve()
    if not _claim_output(output):
        return 2
    entrance: Entrance = args.entrance
    runtime: ControllerRuntime = args.controller_runtime
    started_at = _timestamp()
    checks: list[Check] = []
    live = output / "live"
    prepared: list[Handoff] = []
    try:
        context = make_context(LIVE_SCENARIO, live / "context", entrance, runtime, checks)
    except Exception as error:
        checks.append(context_failure(LIVE_SCENARIO, entrance, runtime, error))
    else:
        context.guarded(lambda: _live_prepare(context, started_at, prepared))
    if not prepared:
        # 調査の依頼を作れる状態にならなかった。handoff は書かず、確認の結果だけを残す
        return finalize_results(live, checks, started_at)
    handoff_path = live / "handoff.json"
    handoff_path.write_text(prepared[0].model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "awaiting_investigation",
                "handoff": str(handoff_path),
                "run_dir": prepared[0].run_dir,
                "request_dir": prepared[0].request_dir,
            },
            ensure_ascii=False,
        )
    )
    return 0


def expect_comments_preserved(ctx: Context, handoff: Handoff) -> None:
    """prepare が保存した偽の gh のコメント（ID・本文）が finish の後も同じで、新しい投稿は保存した採番の続き。"""
    saved: list[dict[str, Any]] = handoff.gh["comments"]
    now: list[dict[str, Any]] = ctx.env.gh.comments
    next_id = int(handoff.gh["_next_id"])
    new_ids = [int(comment["id"]) for comment in now[len(saved) :]]
    ctx.expect(
        ["記録"],
        "prepare が保存した偽の gh のコメントが finish の後も同じ ID・本文で残り、新しい投稿の ID が採番の続きになる",
        "保存したコメントが先頭にそのまま残り、新しい投稿の ID が保存した次の ID の続き（1 ずつ増える）",
        {"saved_ids": [comment["id"] for comment in saved], "new_ids": new_ids, "saved_next_id": next_id},
        now[: len(saved)] == saved and new_ids == [next_id + offset for offset in range(1, len(new_ids) + 1)],
    )


@dataclass
class RecordedInvestigation:
    """司令塔が run.json に記録した初回調査の状態（live finish が読むだけで、書き換えない）。"""

    item: dict[str, Any] | None
    result: dict[str, Any] | None
    verdict: dict[str, Any] | None
    state: str | None
    stop_confirmed: bool | None

    @property
    def terminal(self) -> bool:
        """調査が終端で、停止確認済み（続きを実行できる状態）。"""
        return (
            self.item is not None
            and self.result is not None
            and self.state in INVESTIGATION_TERMINAL
            and self.stop_confirmed is True
        )

    @property
    def observed(self) -> dict[str, Any]:
        observed: dict[str, Any] = {
            "role": self.item["role"] if self.item is not None else None,
            "state": self.state,
            "stop_confirmed": self.stop_confirmed,
            "recommendation": self.result["recommendation"] if self.result is not None else None,
            "verdict": self.verdict["decision"] if self.verdict is not None else None,
        }
        if not self.terminal:
            observed["reason"] = "調査が終端でない"
        return observed


def read_investigation(run: Path) -> RecordedInvestigation:
    """run.json の最後の調査（無ければ空）の状態。run.json は書き換えない。"""
    investigations: list[dict[str, Any]] = saved_run(run)["launch"]["investigations"]
    item = investigations[-1] if investigations else None
    result: dict[str, Any] | None = item["result"] if item is not None else None
    verdict: dict[str, Any] | None = item["verdict"] if item is not None else None
    return RecordedInvestigation(
        item=item,
        result=result,
        verdict=verdict,
        state=item["state"] if item is not None else None,
        stop_confirmed=result["stop_confirmed"] if result is not None else None,
    )


def _live_finish(ctx: Context, handoff: Handoff, recorded: RecordedInvestigation, structural_fix: bool) -> None:
    """終端の調査（呼び出し側が確かめ済み）から続きを実行する。

    構造修正の経路にするかは、司令塔が --structural-fix で指定したときだけ。裁定の全体の decision や調査の推奨からは
    推測しない（構造修正とするのは、採用した欠陥の種類の structural_cause を直す Fix を司令塔が採ったとき。
    decisions.md）。
    """
    run = Path(handoff.run_dir)
    round_number = max(int(key) for key in handoff.decisions_by_round)
    cycle = Cycle(run, round_number, handoff.head, handoff.decisions_by_round[str(round_number)], counted={})
    ctx.mark(["6"], "司令塔が記録した調査の状態を run.json から読む", "調査が終端で停止確認済み")
    item, result, verdict, state = recorded.item, recorded.result, recorded.verdict, recorded.state
    ctx.expect(
        ["6"],
        "司令塔が記録した初回調査が終端で、停止確認済みになっている（そうでなければ何も進めずに止まる）",
        "state が completed・launch_failed・failed・timed_out のどれかで、result.stop_confirmed が true",
        recorded.observed,
        recorded.terminal,
    )
    if item is None or result is None or not recorded.terminal:
        return
    request_dir = Path(item["request_dir"])
    verdict_decision = verdict["decision"] if verdict is not None else None
    if state == "completed" and structural_fix:
        # 司令塔が構造修正を採った: 構造修正の push と延長（3→5）から、修正した HEAD の再レビューへ進める
        ctx.mark(
            ["7", "8"],
            "初回調査が completed・停止確認済みで、司令塔が --structural-fix を指定したので、"
            "構造修正を push する（後段の確認は未完了）",
            "裁定が adopt か partially_adopt で、cycle_end が受け付けられて上限が延びる",
        )
        adopted = verdict_decision in STRUCTURE_ADOPTING_DECISIONS
        ctx.expect(
            ["7"],
            "司令塔が --structural-fix を指定したとき、記録された裁定が構造修正の根拠になる（adopt・partially_adopt）",
            "裁定の decision が adopt か partially_adopt",
            {"verdict": verdict_decision},
            adopted,
        )
        if not adopted:
            return  # helper は adopt・partially_adopt 以外の裁定では構造修正を受け付けない。push しない
        ended = structural_push(
            ctx,
            run,
            cycle.round_number,
            cycle.head,
            cycle.decisions,
            investigation_dir=request_dir,
            pending=PENDING,
        )
        observe_first_extension(ctx, run, ended)
        pushes: list[dict[str, Any]] = saved_run(run)["launch"]["structural_pushes"]
        investigation_name = f"{item['kind']}-{item['n']}"
        ctx.expect(
            ["7"],
            "初回調査が completed・停止確認済みで、司令塔が --structural-fix を指定したとき、"
            "構造修正の push が、根拠にした初回調査の記録に結び付いて残る",
            f"launch.structural_pushes が 1 件で、investigation が {investigation_name}",
            [{"sha": push["sha"], "investigation": push["investigation"]} for push in pushes],
            len(pushes) == 1 and pushes[0]["investigation"] == investigation_name,
        )
        ctx.mark(["8"], "延長の後の修正 HEAD で次の cycle_begin に進む", "修正 HEAD の成果を再利用して始められる")
        next_head = begin_cycle(ctx)
        ctx.expect(
            ["8"],
            "延長の後は、構造修正で push した HEAD の再レビューへ進める（cycle_begin が受け付けられる）",
            "対象の HEAD が構造修正で push した SHA で、調査を起動した回の HEAD と違う",
            {"head": next_head, "structural_sha": pushes[-1]["sha"], "triggering_head": cycle.head},
            next_head == pushes[-1]["sha"] and next_head != cycle.head,
        )
        finish_run(ctx, run, abort=ABORT_REASON)
    elif state == "completed":
        # 司令塔が構造修正を採っていない（--structural-fix の指定が無い。裁定が adopt・partially_adopt でも、推奨が
        # fix_structure でも同じ）: 延長なしで通常の修正に進む
        ctx.mark(
            ["10"],
            "初回調査は completed だが、司令塔が --structural-fix を指定していない（構造修正を採っていない）ので、"
            "通常の push で cycle_end する",
            "cycle_end が受け付けられて上限は延びない",
        )
        observe_plain_continuation(
            ctx,
            cycle,
            label=f"[live completed・裁定 {verdict_decision}・推奨 {result['recommendation']}: "
            "司令塔が --structural-fix を指定していないので通常の修正] ",
        )
        finish_run(ctx, run)
    else:
        # failed・launch_failed・timed_out（--structural-fix の指定は呼び出し側が使い方の誤りとして止める）:
        # 構造修正の cycle_end は拒否され、既存の手順に戻る
        observe_failed_continuation(
            ctx,
            cycle,
            result_file=Path(result["result_file"]),
            verdict_file=request_dir / "verdict.json",
            label=f"[live {state}] ",
        )
        finish_run(ctx, run)
    expect_comments_preserved(ctx, handoff)


def command_live_finish(args: argparse.Namespace) -> int:
    output = Path(args.output).resolve()
    live = output / "live"
    handoff_path = live / "handoff.json"
    if not handoff_path.is_file():
        print(f"{handoff_path} が無い。先に live prepare を実行する", file=sys.stderr)
        return 2
    if os.path.lexists(live / "results.json"):
        print(f"{live / 'results.json'} が既にある。finish は 1 回だけ実行する", file=sys.stderr)
        return 2
    try:
        handoff = Handoff.model_validate_json(handoff_path.read_text(encoding="utf-8"))
    except ValueError as error:
        print(f"{handoff_path} を読めない: {error}", file=sys.stderr)
        return 2
    structural_fix: bool = args.structural_fix
    # 続きを実行する前に、調査の状態を読むだけで確かめる。実行できない前提不足は、run も確定ファイルも進めない
    recorded: RecordedInvestigation | None = None
    unreadable: str | None = None
    try:
        recorded = read_investigation(Path(handoff.run_dir))
    except (OSError, ValueError, KeyError) as error:
        unreadable = describe_error(error)
    if recorded is None or not recorded.terminal:
        blocked = FinishBlocked(
            reason=unreadable
            or "調査が終端でない（停止確認済みの completed・launch_failed・failed・timed_out ではない）",
            observed=recorded.observed if recorded is not None else {},
            structural_fix=structural_fix,
            at=_timestamp(),
        )
        # results.json ではなく別名で残す。同じ出力先で、調査を記録した後の live finish を塞がない（毎回書き直す）
        blocked_path = live / "finish-blocked.json"
        blocked_path.write_text(blocked.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(
            f"live finish を進められない: {blocked.reason}。何も進めていない（診断: {blocked_path}）。"
            "調査を記録して停止を確かめた後、同じ引数でもう一度実行する",
            file=sys.stderr,
        )
        return 1
    if structural_fix and recorded.state != "completed":
        print(
            f"--structural-fix は、構造修正の根拠になる completed の調査にだけ付ける（調査は {recorded.state}）。"
            "何も進めていない",
            file=sys.stderr,
        )
        return 2
    checks = list(handoff.checks)
    try:
        context = restore_context(handoff, checks)
    except Exception as error:
        checks.append(context_failure(LIVE_SCENARIO, handoff.entrance, handoff.controller_runtime, error))
    else:
        context.guarded(lambda: _live_finish(context, handoff, recorded, structural_fix))
    return finalize_results(
        live,
        checks,
        handoff.started_at,
        prepare=(handoff.prepare_tool_sha, handoff.prepare_dirty),
    )


# --- 実行と出力 ---------------------------------------------------------------------------------------------------


def _git_output(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(TOOL_ROOT), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def tool_state() -> tuple[str, bool]:
    """このスクリプトを実行している checkout の HEAD の SHA と、未 commit の変更の有無。"""
    return _git_output("rev-parse", "HEAD"), bool(_git_output("status", "--porcelain"))


def context_failure(scenario: str, entrance: Entrance, runtime: ControllerRuntime, error: BaseException) -> Check:
    """シナリオの作業 root（偽の gh・親 repo など）を作れなかった確認。"""
    return Check(
        scenario=scenario,
        rows=[],
        entrance=entrance,
        controller_runtime=runtime,
        check="シナリオの作業 root を作る",
        expected="作業 root・偽の gh・親 repo を作れる",
        observed=describe_error(error),
        status="failed",
    )


def run_all(scenarios: Sequence[str], output: Path) -> list[Check]:
    checks: list[Check] = []
    for scenario in scenarios:
        for entrance in ENTRANCES:
            for runtime in RUNTIMES:
                root = output / scenario / f"{entrance}-{runtime}"
                try:
                    context = make_context(scenario, root, entrance, runtime, checks)
                except Exception as error:
                    checks.append(context_failure(scenario, entrance, runtime, error))
                    continue
                context.guarded(lambda context=context, scenario=scenario: SCENARIOS[scenario](context))
    return checks


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


def render_markdown(results: Results) -> str:
    failed = [check for check in results.checks if check.status == "failed"]
    lines = [
        "# 基準確認の結果（Issue #1287）",
        "",
        f"- tool_sha: `{results.tool_sha}`（未 commit の変更: {'あり' if results.dirty else 'なし'}）",
        *(
            [
                f"- prepare_tool_sha: `{results.prepare_tool_sha}`"
                f"（未 commit の変更: {'あり' if results.prepare_dirty else 'なし'}。prepare を実行した checkout）"
            ]
            if results.prepare_tool_sha is not None
            else []
        ),
        f"- python: {results.python}",
        f"- 実行: {results.started_at} 〜 {results.finished_at}",
        f"- 確認: {len(results.checks)} 件（passed {len(results.checks) - len(failed)}・failed {len(failed)}）",
        "",
        "| シナリオ | 入口 | ランタイム | 親の行 | 確認 | 期待 | 観測 | 結果 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for check in results.checks:
        cells = [
            check.scenario,
            check.entrance,
            check.controller_runtime,
            ", ".join(check.rows),
            check.check,
            check.expected,
            check.observed,
            check.status,
        ]
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def _claim_output(output: Path) -> bool:
    """存在しない出力ディレクトリを作る。既にあれば前の結果と混ざるので、作らずに False を返す。"""
    if os.path.lexists(output):
        print(f"--output が既にある: {output}（前の結果と混ざらないよう、存在しないパスを指定する）", file=sys.stderr)
        return False
    try:
        output.mkdir(parents=True)
    except FileExistsError:
        print(f"--output が既にある: {output}", file=sys.stderr)
        return False
    return True


def finalize_results(
    directory: Path, checks: list[Check], started_at: str, *, prepare: tuple[str, bool] | None = None
) -> int:
    """results.json・results.md を directory に書き、結果を表示して終了コード（0 か 1）を返す。

    prepare は live finish だけが渡す、live prepare を実行した checkout の（SHA, 未 commit の変更の有無）。
    tool_sha・dirty は、ここで集計する checkout の値。
    """
    tool_sha, dirty = tool_state()
    results = Results(
        tool_sha=tool_sha,
        dirty=dirty,
        prepare_tool_sha=prepare[0] if prepare is not None else None,
        prepare_dirty=prepare[1] if prepare is not None else None,
        python=sys.version.split()[0],
        started_at=started_at,
        finished_at=_timestamp(),
        checks=checks,
    )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (directory / "results.md").write_text(render_markdown(results), encoding="utf-8")
    failed = [check for check in checks if check.status == "failed"]
    print(f"{len(checks)} 件の確認: passed {len(checks) - len(failed)}・failed {len(failed)}（{directory}）")
    for check in failed:
        where = f"{check.scenario} {check.entrance}-{check.controller_runtime}"
        print(f"FAILED {where}: {check.check}\n  観測: {check.observed}", file=sys.stderr)
    return 1 if failed else 0


def command_run(args: argparse.Namespace) -> int:
    requested: list[str] = list(dict.fromkeys(args.scenario or SCENARIOS))
    unknown = [scenario for scenario in requested if scenario not in SCENARIOS]
    if unknown:
        print(f"未知のシナリオ: {', '.join(unknown)}（{', '.join(SCENARIOS)}）", file=sys.stderr)
        return 2
    output = Path(args.output).resolve()
    if not _claim_output(output):
        return 2
    started_at = _timestamp()
    return finalize_results(output, run_all(requested, output), started_at)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="シナリオを通しで実行し、results.json・results.md を書く")
    run.add_argument("--output", type=Path, required=True, help="存在しない出力ディレクトリ")
    run.add_argument("--scenario", action="append", metavar="ID", help="実行するシナリオ（複数可。省略は全件）")
    live = commands.add_parser(
        "live", help="実起動の調査につなぐ（prepare で止まり、司令塔が調査を記録した後に finish で続ける）"
    )
    live_commands = live.add_subparsers(dest="live_command", required=True)
    prepare = live_commands.add_parser(
        "prepare", help="必須の Fix 3 回で初回調査の開始を得て止まり、live/handoff.json を書く"
    )
    prepare.add_argument("--output", type=Path, required=True, help="存在しない出力ディレクトリ")
    prepare.add_argument("--entrance", choices=ENTRANCES, default="single", help="入口（既定: single）")
    prepare.add_argument(
        "--controller-runtime", choices=RUNTIMES, default="claude-code", help="司令塔のランタイム（既定: claude-code）"
    )
    finish = live_commands.add_parser(
        "finish", help="run.json の調査の状態を読んで続きを実行し、live/results.json を書く"
    )
    finish.add_argument("--output", type=Path, required=True, help="live prepare に渡した出力ディレクトリ")
    finish.add_argument(
        "--structural-fix",
        action="store_true",
        help="司令塔が構造修正として採用した Fix があるときだけ付ける（完了していない調査では終了コード 2）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run":
        return command_run(args)
    if args.command == "live" and args.live_command == "prepare":
        return command_live_prepare(args)
    if args.command == "live" and args.live_command == "finish":
        return command_live_finish(args)
    raise ScriptError(f"未対応のサブコマンド: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
