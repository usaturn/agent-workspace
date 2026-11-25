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
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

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
    tool_sha: str
    dirty: bool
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
    """確認済みの一覧の最小の形（tally が読む kind・mode・reviewed_head・inputs だけ）。"""
    verified = ctx.env.review_dir / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    document = {
        "kind": "verified",
        "mode": "cycle",
        "reviewed_head": head,
        "inputs": [{"review_file": f"{model}.md", "findings_file": f"findings/{model}-{head[:12]}.json"}],
    }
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
) -> tuple[Path, Path | None]:
    """初回調査の担当の代わりに、依頼の準備物・結果・裁定を書いて --mark で状態を進める。

    launch_failed は起動前に止めた場合なので pending から ended にする。ほかは launching → launched → ended。
    結果は root-cause-investigation.md 7.2 節の result.json、裁定は 8 節の verdict.json（verdict を渡すと書く）。
    helper が verdict.json を読むのは completed で停止確認済みの調査だけ（loop.py の `--mark ended`）なので、
    それ以外の status に verdict を渡しても記録には入らない。置いてあっても裁定にならないことを確かめるために使う。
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
    result_path = request_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    verdict_path: Path | None = None
    if verdict is not None:
        verdict_path = request_dir / "verdict.json"
        verdict_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "decision": verdict,
                    "applies_to_head": {"head": head, "value": applies},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    LOOP.investigation(run_dir, mark="ended")
    return result_path, verdict_path


@contextmanager
def recorded_verdict(run_dir: Path, verdict_file: Path, head: str, *, decision: str = "adopt") -> Generator[None]:
    """初回調査の記録（run.json の launch.investigations[0]）に、verdict.json の裁定を載せた状態にする。

    loop.py の `--mark ended` は completed で停止確認済みの調査にしか裁定を記録しない（verdict.json を読まない）ので、
    失敗・期限切れ・起動不能の調査には helper 経由で裁定を載せられない。launch_state の構造修正の検証が、
    「確認表が参照する調査の state が completed でない」ことを理由に拒否するかを見るため、裁定だけを足した記録を
    作る。with を抜けると、run.json を元の文字列に戻す。
    """
    run_json = run_dir / "run.json"
    original = run_json.read_text(encoding="utf-8")
    run = LOOP.load_run(run_dir)
    launch = json.loads(json.dumps(run.launch))
    launch["investigations"][0]["verdict"] = {
        "decision": decision,
        "applies_to_head": head,
        "applies": "yes",
        "verdict_file": str(verdict_file),
        "verdict_sha256": LOOP.sha256_file(verdict_file),
    }
    run.launch = launch
    LOOP.save_run(run_dir, run)
    try:
        yield
    finally:
        run_json.write_text(original, encoding="utf-8")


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


def _investigation_failed_variant(ctx: Context, variant: str) -> None:
    rows = ["6", "10", "反例: 構造修正なしの自動延長"]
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
    # 構造修正の push に --structural-fix を付けると拒否される
    ctx.mark(rows, label + "構造修正の push を --structural-fix 付きで cycle_end する", "終了コード 2 で拒否される")
    pushed = push_fix(ctx, "構造修正")
    post_record(ctx, 3, third.head, third.decisions, pushed)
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
    # 上の拒否は、helper が裁定を記録しないので「確認表が参照できる調査が 0 件」になった結果である。
    # 調査の state だけが拒否の理由になる入力として、記録に adopt の裁定を載せて同じ push を試す
    ctx.mark(
        rows,
        label + "記録に adopt の裁定を載せて、同じ --structural-fix を試す",
        f"裁定が adopt でも state が {variant} なので拒否される",
    )
    with recorded_verdict(run, verdict_file, third.head):
        carried = saved_run(run)["launch"]["investigations"][0]
        rejection_by_state = refused(
            lambda: LOOP.cycle_end(run, github=ctx.env.github, pushed_sha=pushed, structural_fix=True)
        )
        after_state_refusal = saved_run(run)
    ctx.expect(
        rows,
        label + "裁定が adopt でも、完了していない調査は構造修正の根拠にならず --structural-fix が拒否される",
        f"載せた記録は state が {variant}・verdict が adopt。LoopError の終了コード 2 で、structural_pushes が空",
        {
            "state": carried["state"],
            "verdict": carried["verdict"]["decision"] if carried["verdict"] is not None else None,
            "rejection": describe_error(rejection_by_state) if rejection_by_state is not None else "受け付けられた",
            "structural_pushes": after_state_refusal["launch"]["structural_pushes"],
        },
        carried["state"] == variant
        and carried["verdict"] is not None
        and carried["verdict"]["decision"] == "adopt"
        and rejection_by_state is not None
        and rejection_by_state.code == 2
        and after_state_refusal["launch"]["structural_pushes"] == []
        and after_state_refusal["result"] is None,
    )
    # 既存の手順（通常の cycle_end）では受け付けられ、上限は延びない
    ctx.mark(rows, label + "--structural-fix を付けずに同じ cycle_end を呼ぶ", "受け付けられて上限は延びない")
    ended = end_cycle(ctx, run, 3, third.head, third.decisions, pushed=pushed, post=False)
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


SCENARIOS: dict[str, Callable[[Context], None]] = {
    "no-streak": no_streak,
    "rebuilt-streak": rebuilt_streak,
    "resume-investigation": resume_investigation,
    "investigation-failed": investigation_failed,
}


# --- 実行と出力 ---------------------------------------------------------------------------------------------------


def _git_output(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(TOOL_ROOT), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def run_all(scenarios: Sequence[str], output: Path) -> list[Check]:
    checks: list[Check] = []
    for scenario in scenarios:
        for entrance in ENTRANCES:
            for runtime in RUNTIMES:
                root = output / scenario / f"{entrance}-{runtime}"
                try:
                    context = make_context(scenario, root, entrance, runtime, checks)
                except Exception as error:
                    checks.append(
                        Check(
                            scenario=scenario,
                            rows=[],
                            entrance=entrance,
                            controller_runtime=runtime,
                            check="シナリオの作業 root を作る",
                            expected="作業 root・偽の gh・親 repo を作れる",
                            observed=describe_error(error),
                            status="failed",
                        )
                    )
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


def command_run(args: argparse.Namespace) -> int:
    requested: list[str] = list(dict.fromkeys(args.scenario or SCENARIOS))
    unknown = [scenario for scenario in requested if scenario not in SCENARIOS]
    if unknown:
        print(f"未知のシナリオ: {', '.join(unknown)}（{', '.join(SCENARIOS)}）", file=sys.stderr)
        return 2
    output = Path(args.output).resolve()
    if os.path.lexists(output):
        print(f"--output が既にある: {output}（前の結果と混ざらないよう、存在しないパスを指定する）", file=sys.stderr)
        return 2
    try:
        output.mkdir(parents=True)
    except FileExistsError:
        print(f"--output が既にある: {output}", file=sys.stderr)
        return 2
    started_at = _timestamp()
    checks = run_all(requested, output)
    results = Results(
        tool_sha=_git_output("rev-parse", "HEAD"),
        dirty=bool(_git_output("status", "--porcelain")),
        python=sys.version.split()[0],
        started_at=started_at,
        finished_at=_timestamp(),
        checks=checks,
    )
    (output / "results.json").write_text(results.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (output / "results.md").write_text(render_markdown(results), encoding="utf-8")
    failed = [check for check in checks if check.status == "failed"]
    print(f"{len(checks)} 件の確認: passed {len(checks) - len(failed)}・failed {len(failed)}（{output}）")
    for check in failed:
        where = f"{check.scenario} {check.entrance}-{check.controller_runtime}"
        print(f"FAILED {where}: {check.check}\n  観測: {check.observed}", file=sys.stderr)
    return 1 if failed else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="シナリオを通しで実行し、results.json・results.md を書く")
    run.add_argument("--output", type=Path, required=True, help="存在しない出力ディレクトリ")
    run.add_argument("--scenario", action="append", metavar="ID", help="実行するシナリオ（複数可。省略は全件）")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run":
        return command_run(args)
    raise ScriptError(f"未対応のサブコマンド: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
