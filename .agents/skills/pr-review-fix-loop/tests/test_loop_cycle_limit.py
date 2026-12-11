"""サイクル上限の元の指定（cycle_limit）の保存・引き継ぎと、起動全体の上限の判定を確かめる。

計画担当（review-fix-planning）の代わりに、テストが確認済みの一覧・採否・記録の投稿・push を行う。
レビュアーの起動は test_loop_review で確かめるので、ここでは成果を置いて再利用（reuse）で計画へ進める。
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

import pytest


def write_verified(env: Any, head: str, model: str = "alpha") -> None:
    """確認済みの一覧の最小の形（tally が読む kind・mode・reviewed_head・inputs だけ）。"""
    verified = env.review_dir / "verified"
    verified.mkdir(parents=True, exist_ok=True)
    document = {
        "kind": "verified",
        "mode": "cycle",
        "reviewed_head": head,
        "inputs": [{"review_file": f"{model}.md", "findings_file": f"findings/{model}-{head[:12]}.json"}],
    }
    (verified / f"{head[:12]}.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


def begin_cycle(loop: Any, env: Any) -> str:
    """成果を置いて cycle_begin（reuse）し、確認済みの一覧を書く。HEAD を返す。"""
    head = env.gh.head()
    env.place_review(head)
    begun = loop.cycle_begin(env.run_dirs[-1], github=env.github)
    assert begun["review"]["mode"] == "reuse"
    write_verified(env, head)
    return head


def tally(loop: Any, run_dir: Path, tmp_path: Path, decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """採否の判断を tmp_path に書いて tally を呼ぶ。"""
    decisions_file = tmp_path / "tally-decisions.json"
    decisions_file.write_text(json.dumps({"decisions": decisions}, ensure_ascii=False), encoding="utf-8")
    result: dict[str, Any] = loop.tally(run_dir, decisions_file=decisions_file)
    return result


def test_explicit_limit_is_not_exceeded_and_is_kept_apart_from_the_default(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    # 明示の 3。2 サイクル消費して閉じ、--launch-from で作り直す。
    first = Path(env.start(max_cycles=3, issue_number=1285)["run_dir"])
    previous_ref: str | None = None
    for n in (1, 2):
        head = begin_cycle(loop, env)
        ref = f"alpha#M-{n}@{head[:12]}"
        decisions = [kit.decision(ref, "fix", "new", reason="M: テスト")]
        if previous_ref is not None:
            # 判断の記録の照合は、前の巡で fix のままの判断をすべて列挙することを求める
            decisions.insert(0, kit.decision(previous_ref, "resolved", "changed", previous_state="fix"))
        tally(loop, first, tmp_path, decisions)
        pushed = env.push(f"{n} サイクル目の修正")
        env.gh.post_record(kit.round_record(n, head, "fixes_pushed", decisions, commit=pushed))
        loop.cycle_end(first, github=env.github, pushed_sha=pushed)
        previous_ref = ref
    loop.finish(first, abort="external: テストの作り直し")
    second = Path(env.start(max_cycles=3, issue_number=1285, launch_from=first)["run_dir"])
    head = begin_cycle(loop, env)
    assert previous_ref is not None
    decisions = [
        kit.decision(previous_ref, "resolved", "changed", previous_state="fix"),
        kit.decision(f"alpha#M-3@{head[:12]}", "fix", "new", reason="M: テスト"),
    ]
    tally(loop, second, tmp_path, decisions)
    pushed = env.push("通算 3 サイクル目の修正")
    # 巡の番号は PR 全体で連なる（作り直した run の中でも前の run の続き）
    env.gh.post_record(kit.round_record(3, head, "fixes_pushed", decisions, commit=pushed))
    loop.cycle_end(second, github=env.github, pushed_sha=pushed)
    # 通算 3 回目で上限に達して終わる（作り直した run の中では 1 回目でも）
    saved = json.loads((second / "run.json").read_text(encoding="utf-8"))
    assert saved["result"]["ended_by"] == "cycle_limit"
    assert saved["cycle_limit"]["source"] == "explicit"
    loop.finish(second)
    # 省略した起動（既定の 3）は、明示の 3 と区別して保存される
    third = Path(env.start(issue_number=1285)["run_dir"])
    limit = json.loads((third / "run.json").read_text(encoding="utf-8"))["cycle_limit"]
    assert (limit["source"], limit["requested"]) == ("default", 3)
    # 3 サイクル目の構造修正の push で上限が 5 に延び、終わらずに次のサイクルへ進む
    ended = structural_cycle(loop, env, kit, tmp_path, third, cycle_round=6)
    assert loop._subcommand_of(ended["next"]) == "cycle-begin"
    saved = json.loads((third / "run.json").read_text(encoding="utf-8"))
    assert saved["result"] is None
    assert saved["cycle_limit"]["effective"] == 5
    extension = saved["cycle_limit"]["extension"]
    assert (extension["before"], extension["after"]) == (3, 5)
    assert "\n" in extension["pending"][0]["reason"]
    loop.finish(third, abort="external: テストの作り直し")
    # 明示の 3 の起動: 同じ構造修正の push でも延長せず、3 サイクル目で cycle_limit で終わる
    fourth = Path(env.start(max_cycles=3, issue_number=1285)["run_dir"])
    ended_explicit = structural_cycle(loop, env, kit, tmp_path, fourth, cycle_round=9)
    saved_explicit = json.loads((fourth / "run.json").read_text(encoding="utf-8"))
    assert saved_explicit["result"]["ended_by"] == "cycle_limit"
    assert saved_explicit["cycle_limit"]["extension"] is None
    assert ended_explicit["cycle_limit"]["not_extended_reason"] == "explicit"
    loop.finish(fourth)
    # 行の対応が中身の無い根拠では延長しない（誤った上限のまま進む表に出ない失敗の代表）
    fifth = Path(env.start(issue_number=1285)["run_dir"])
    ended_empty_rows = structural_cycle(loop, env, kit, tmp_path, fifth, cycle_round=12, rows=[""])
    saved_empty_rows = json.loads((fifth / "run.json").read_text(encoding="utf-8"))
    assert saved_empty_rows["result"]["ended_by"] == "cycle_limit"
    assert saved_empty_rows["cycle_limit"]["extension"] is None
    assert ended_empty_rows["cycle_limit"]["not_extended_reason"] == "no_required_fix"
    # 保存した見送りの理由を読み直しても変わらない（status が別の理由に化ける表に出ない失敗の代表）
    assert (
        loop.status(run_dir=fifth)["cycle_limit"]["not_extended_reason"]
        == ended_empty_rows["cycle_limit"]["not_extended_reason"]
    )
    loop.finish(fifth)
    # コマンド列の登録では、一部の工程だけの argv で延長しない（正式な検証の全体と対応しない表に出ない失敗の代表）
    chain_verify = "./scripts/ci/verify-devenv.sh && ./scripts/ci/sweep.sh"
    _write_projects_toml(env, kit, chain_verify)
    sixth = Path(env.start(issue_number=1285)["run_dir"])
    ended_partial = structural_cycle(loop, env, kit, tmp_path, sixth, cycle_round=15)
    saved_partial = json.loads((sixth / "run.json").read_text(encoding="utf-8"))
    assert ended_partial["cycle_limit"]["not_extended_reason"] == "verification_missing"
    assert saved_partial["cycle_limit"]["extension"] is None
    assert saved_partial["result"]["ended_by"] == "cycle_limit"
    loop.finish(sixth)
    # コマンド列を語に分けた argv（そのままでは実行されない形）でも延長しない（種類 A の閉じる規則の代表）
    seventh = Path(env.start(issue_number=1285)["run_dir"])
    ended_split = structural_cycle(
        loop, env, kit, tmp_path, seventh, cycle_round=18, verify_argv=shlex.split(chain_verify)
    )
    saved_split = json.loads((seventh / "run.json").read_text(encoding="utf-8"))
    assert ended_split["cycle_limit"]["not_extended_reason"] == "verification_missing"
    assert saved_split["cycle_limit"]["extension"] is None
    assert saved_split["result"]["ended_by"] == "cycle_limit"
    loop.finish(seventh)
    # 単一コマンドの登録に戻し、両端の | の無い表・インラインコードの行 ID でも延長する
    # （Markdown の書き方で延長の判定が変わる表に出ない失敗の代表）
    _write_projects_toml(env, kit, "./scripts/ci/verify-devenv.sh")
    eighth = Path(env.start(issue_number=1285)["run_dir"])
    ended_plain = structural_cycle(
        loop,
        env,
        kit,
        tmp_path,
        eighth,
        cycle_round=21,
        checks_body="行 | 内容\n--- | ---\n`row-1` | 構造修正の確認\n",
    )
    assert ended_plain["cycle_limit"]["not_extended_reason"] is None
    saved_plain = json.loads((eighth / "run.json").read_text(encoding="utf-8"))
    assert saved_plain["result"] is None
    assert saved_plain["cycle_limit"]["effective"] == 5
    loop.finish(eighth, abort="external: テストの作り直し")
    # コードブロック（フェンス・インデント）の中の記入例だけでは延長しない
    # （記入例を実際の行として数える表に出ない失敗の代表）
    ninth = Path(env.start(issue_number=1285)["run_dir"])
    ended_example = structural_cycle(
        loop,
        env,
        kit,
        tmp_path,
        ninth,
        cycle_round=24,
        checks_body=(
            "```markdown\n| 行 | 内容 |\n|---|---|\n| row-1 | 構造修正の確認 |\n```\n\n"
            "    | 行 | 内容 |\n    |---|---|\n    | row-1 | 構造修正の確認 |\n"
        ),
    )
    assert ended_example["cycle_limit"]["not_extended_reason"] == "no_required_fix"
    saved_example = json.loads((ninth / "run.json").read_text(encoding="utf-8"))
    assert saved_example["cycle_limit"]["extension"] is None
    assert saved_example["result"]["ended_by"] == "cycle_limit"
    loop.finish(ninth)
    # 単一コマンドの verify に工程を狭めるプロファイルを足した argv では延長しない
    # （一部の工程の実行を全体と見なす表に出ない失敗の代表）
    _write_projects_toml(env, kit, "./scripts/ci/verify.sh")
    tenth = Path(env.start(issue_number=1285)["run_dir"])
    ended_profile = structural_cycle(
        loop, env, kit, tmp_path, tenth, cycle_round=27, verify_argv=["./scripts/ci/verify.sh", "static"]
    )
    assert ended_profile["cycle_limit"]["not_extended_reason"] == "verification_missing"
    saved_profile = json.loads((tenth / "run.json").read_text(encoding="utf-8"))
    assert saved_profile["cycle_limit"]["extension"] is None
    assert saved_profile["result"]["ended_by"] == "cycle_limit"
    loop.finish(tenth)
    # DC-2: 引数を省くと full になる登録の正式な検証（verify.sh full）の記録では延長する
    # （単一コマンドの verify の末尾に full を 1 つだけ足した形は全体の実行として受け付ける）
    tenth_full = Path(env.start(issue_number=1285)["run_dir"])
    ended_full = structural_cycle(
        loop, env, kit, tmp_path, tenth_full, cycle_round=30, verify_argv=["./scripts/ci/verify.sh", "full"]
    )
    assert ended_full["cycle_limit"]["not_extended_reason"] is None
    loop.finish(tenth_full, abort="external: テストの作り直し")
    # DC-3 の文法: インデント（4 つ以上の空白）の ``` はフェンスを開かないので、後ろの実際の表の行を数える
    # （インデントした ``` をフェンスの開始として表の行を読まず、延長しない側に倒れる表に出ない失敗の代表）
    _write_projects_toml(env, kit, "./scripts/ci/verify-devenv.sh")
    eleventh = Path(env.start(issue_number=1285)["run_dir"])
    ended_indented_fence = structural_cycle(
        loop,
        env,
        kit,
        tmp_path,
        eleventh,
        cycle_round=33,
        checks_body="    ```\n| row-1 | 構造修正の確認 |\n",
    )
    assert ended_indented_fence["cycle_limit"]["not_extended_reason"] is None
    saved_indented_fence = json.loads((eleventh / "run.json").read_text(encoding="utf-8"))
    assert saved_indented_fence["result"] is None
    assert saved_indented_fence["cycle_limit"]["effective"] == 5
    loop.finish(eleventh, abort="external: テストの作り直し")
    # DC-3 の文法: 見出しの先頭のセルが row-<n> でも、区切り行の直前の見出しは行 ID に数えない
    # （見出しを行 ID に数えて延長の根拠にしてしまう表に出ない失敗の代表）
    twelfth = Path(env.start(issue_number=1285)["run_dir"])
    ended_header = structural_cycle(
        loop,
        env,
        kit,
        tmp_path,
        twelfth,
        cycle_round=36,
        checks_body="| row-1 | 内容 |\n|---|---|\n| row-2 | 構造修正の確認 |\n",
        rows=["row-1"],
    )
    assert ended_header["cycle_limit"]["not_extended_reason"] == "no_required_fix"
    saved_header = json.loads((twelfth / "run.json").read_text(encoding="utf-8"))
    assert saved_header["cycle_limit"]["extension"] is None
    assert saved_header["result"]["ended_by"] == "cycle_limit"
    loop.finish(twelfth)


def _open_fix_ids(env: Any, kit: Any) -> list[str]:
    """PR のこれまでの記録で fix のままの判断の ID（作り直した run の最初のサイクルで解消する）。"""
    prior = kit.records.read_state(env.gh.comments, expected_pr={"repository": kit.repository, "number": kit.number})
    return [str(item["id"]) for item in prior["decisions"] if item["state"] == "fix"]


def _write_projects_toml(env: Any, kit: Any, verify: str) -> None:
    """PR のリポジトリの verify の入口を projects.toml に書く（延長の検証の照合に使う）。"""
    (env.parent / "projects.toml").write_text(
        "schema_version = 1\n"
        '[workspace]\nrepo = "usaturn/agent-workspace"\nverify = "./scripts/ci/verify-devenv.sh"\n'
        f'[projects.poc]\nrepo = "{kit.repository}"\nverify = "{verify}"\n',
        encoding="utf-8",
    )


def _ensure_projects_toml(env: Any, kit: Any) -> None:
    """PR のリポジトリの verify の入口が未登録なら、既定の単一コマンドを登録する。"""
    if not (env.parent / "projects.toml").exists():
        _write_projects_toml(env, kit, "./scripts/ci/verify-devenv.sh")


def structural_cycle(
    loop: Any,
    env: Any,
    kit: Any,
    tmp_path: Path,
    run_dir: Path,
    *,
    cycle_round: int,
    evidence: bool = True,
    rows: list[str] | None = None,
    verify_argv: list[str] | None = None,
    checks_body: str | None = None,
    empty_commands: bool = False,
) -> dict[str, Any]:
    """必須の Fix を 3 サイクル続けて初回調査を completed にし、構造修正を push して cycle-end する。

    cycle_round は 3 サイクル目（構造修正のサイクル）の PR 全体の巡番号。前の 2 サイクルは cycle_round-2・-1。
    初回調査の起動から結果・裁定の記録、確認表と延長の根拠のファイルの作成、push までを計画担当の代わりに行う。
    rows は延長の根拠の確認表の行の対応（省略時は確認表にある row-1）。
    verify_argv は根拠の検証の argv（省略時は ["./scripts/ci/verify-devenv.sh"]）。
    checks_body は確認表の表の本文（省略時は両端の | のある通常の表）。
    empty_commands が真なら、根拠の verification.commands を空にする（必須チェックのある登録の形）。
    """
    _ensure_projects_toml(env, kit)
    resolutions = [kit.decision(fid, "resolved", "changed", previous_state="fix") for fid in _open_fix_ids(env, kit)]
    previous_ref: str | None = None
    head = ""
    ref = ""
    decisions: list[dict[str, Any]] = []
    request_dir = Path()
    for index in range(3):
        head = begin_cycle(loop, env)
        ref = f"alpha#H-1@{head[:12]}"
        decisions = list(resolutions)
        if previous_ref is not None:
            decisions.append(kit.decision(previous_ref, "resolved", "changed", previous_state="fix"))
        decisions.append(kit.decision(ref, "fix", "new", reason="H: 構造修正の対象"))
        resolutions = []
        round_number = cycle_round - 2 + index
        counted = tally(loop, run_dir, tmp_path, decisions)
        if index < 2:
            pushed = env.push(f"{round_number} サイクル目の修正")
            env.gh.post_record(kit.round_record(round_number, head, "fixes_pushed", decisions, commit=pushed))
            loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed)
            previous_ref = ref
            continue
        # 3 サイクル目: 必須の Fix の連続が 3 に達し、初回調査の pending が作られる
        assert counted["investigation"]["action"] == "start"
        request_dir = Path(counted["investigation"]["request_dir"])
    request_dir.mkdir(parents=True, exist_ok=True)
    (request_dir / "request.md").write_text("初回調査の依頼\n", encoding="utf-8")
    (request_dir / "inputs.json").write_text(
        json.dumps({"target": {"head_sha": head}}, ensure_ascii=False), encoding="utf-8"
    )
    loop.investigation(run_dir, mark="launching", evidence="controller session test-session")
    loop.investigation(run_dir, mark="launched", evidence="agent-test の transcript の最初の行が request.md と一致")
    result_path = request_dir / "result.json"
    verdict_path = request_dir / "verdict.json"
    result_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "initial",
                "target": {"head_sha": head},
                "status": "completed",
                "agent": {"stop_confirmed": True},
                "recommendation": {"choice": "fix_structure"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    verdict_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "decision": "adopt",
                "applies_to_head": {"head": head, "value": "yes"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loop.investigation(run_dir, mark="ended")
    pushed = env.push("構造修正")
    checks = env.review_dir / "structural-checks" / f"{pushed}.md"
    checks.parent.mkdir(parents=True, exist_ok=True)
    checks.write_text(
        f"# 構造修正の確認表\n\n- commit: {pushed}\n- 調査の結果: {result_path}\n- 裁定: {verdict_path}\n\n"
        + (checks_body if checks_body is not None else "| 行 | 内容 |\n|---|---|\n| row-1 | 構造修正の確認 |\n"),
        encoding="utf-8",
    )
    evidence_path: Path | None = None
    if evidence:
        log = tmp_path / f"verify-{pushed[:12]}.log"
        log.write_text("verify ok\n", encoding="utf-8")
        evidence_file = env.review_dir / "structural-checks" / f"{pushed}.extension.json"
        evidence_file.write_text(
            json.dumps(
                {
                    "fixes": [{"id": ref, "rows": rows if rows is not None else ["row-1"]}],
                    "verification": {
                        "head": pushed,
                        "commands": []
                        if empty_commands
                        else [
                            {
                                "argv": verify_argv if verify_argv is not None else ["./scripts/ci/verify-devenv.sh"],
                                "exit_code": 0,
                                "log": str(log),
                            }
                        ],
                    },
                    "pending": [{"check": "sweep", "reason": "後段の確認は未完了\n（理由）"}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        evidence_path = evidence_file
    env.gh.post_record(kit.round_record(cycle_round, head, "fixes_pushed", decisions, commit=pushed))
    result: dict[str, Any] = loop.cycle_end(
        run_dir, github=env.github, pushed_sha=pushed, structural_fix=True, extension_evidence=evidence_path
    )
    return result


def test_extension_is_applied_once_across_rebuilt_runs_and_interrupted_saves(
    loop: Any, env: Any, kit: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = Path(env.start(issue_number=1285)["run_dir"])
    first_run_id = json.loads((first / "run.json").read_text(encoding="utf-8"))["run_id"]
    # 3 サイクル目の cycle-end の 2 つ目の保存（save_cycle）の前で止める
    original_save_cycle = loop.save_cycle
    interrupted = {"done": False}

    def save_cycle_interrupted(run_dir: Path, cycle: Any) -> None:
        if cycle.cycle == 3 and cycle.state == "ended" and not interrupted["done"]:
            interrupted["done"] = True
            raise RuntimeError("save_cycle の途中で中断")
        original_save_cycle(run_dir, cycle)

    monkeypatch.setattr(loop, "save_cycle", save_cycle_interrupted)
    with pytest.raises(RuntimeError):
        structural_cycle(loop, env, kit, tmp_path, first, cycle_round=3)
    monkeypatch.setattr(loop, "save_cycle", original_save_cycle)
    # run.json に未完了の保存が残り、延長は最初の書き込みで確定している
    saved = json.loads((first / "run.json").read_text(encoding="utf-8"))
    assert saved["pending_cycle_end"]["cycle"] == 3
    assert saved["cycle_limit"]["effective"] == 5
    # cycle-3.json は cycle-begin が書いたまま（ended になっていない）。ended の記録は run.json の pending にだけある
    assert json.loads((first / "cycle-3.json").read_text(encoding="utf-8"))["state"] != "ended"
    # 次の cycle-begin が未完了の保存を完了し、拒否せずに 4 サイクル目を始める
    head4 = env.gh.head()
    env.place_review(head4)
    write_verified(env, head4)
    begun = loop.cycle_begin(first, github=env.github)
    assert begun["cycle"] == 4
    saved = json.loads((first / "run.json").read_text(encoding="utf-8"))
    assert saved.get("pending_cycle_end") is None
    assert saved["cycle_limit"]["effective"] == 5
    # 延長後は options.max_cycles も起動全体の上限にそろい、条件 3 の判定が起動全体の残りと一致する
    assert saved["options"]["max_cycles"] == saved["cycle_limit"]["effective"] - saved["launch"]["cycles_carried"]
    assert json.loads((first / "cycle-3.json").read_text(encoding="utf-8"))["state"] == "ended"
    # 閉じて --launch-from で作り直しても、延長は同じ記録のまま引き継ぐ
    loop.finish(first, abort="external: テストの作り直し")
    second = Path(env.start(issue_number=1285, launch_from=first)["run_dir"])
    carried = json.loads((second / "run.json").read_text(encoding="utf-8"))["cycle_limit"]
    assert carried["effective"] == 5
    assert carried["extension"]["run_id"] == first_run_id
    assert carried["extension"]["cycle"] == 3
    # 作り直しの run でも options.max_cycles は起動全体の上限から引き継いだ消費を引いた値（この run の残り）
    rebuilt = json.loads((second / "run.json").read_text(encoding="utf-8"))
    assert rebuilt["options"]["max_cycles"] == carried["effective"] - rebuilt["launch"]["cycles_carried"]
    # 作り直した run の 1 サイクル目（通算 4 回目）で 2 回目の構造修正をしても延長は二度付かない
    head = begin_cycle(loop, env)
    decisions = [kit.decision(fid, "resolved", "changed", previous_state="fix") for fid in _open_fix_ids(env, kit)]
    ref = f"alpha#H-1@{head[:12]}"
    decisions.append(kit.decision(ref, "fix", "new", reason="H: 2 回目の構造修正"))
    tally(loop, second, tmp_path, decisions)
    pushed = env.push("2 回目の構造修正")
    launch = json.loads((second / "run.json").read_text(encoding="utf-8"))["launch"]
    investigation = launch["investigations"][0]
    checks = env.review_dir / "structural-checks" / f"{pushed}.md"
    checks.write_text(
        f"# 2 回目の構造修正の確認表\n\n- commit: {pushed}\n"
        f"- 調査の結果: {investigation['result']['result_file']}\n"
        f"- 裁定: {investigation['verdict']['verdict_file']}\n\n"
        "| 行 | 内容 |\n|---|---|\n| row-1 | 構造修正の確認 |\n",
        encoding="utf-8",
    )
    evidence_path = Path(carried["extension"]["evidence_file"])
    env.gh.post_record(kit.round_record(4, head, "fixes_pushed", decisions, commit=pushed))
    again = loop.cycle_end(
        second, github=env.github, pushed_sha=pushed, structural_fix=True, extension_evidence=evidence_path
    )
    assert again["cycle_limit"]["not_extended_reason"] == "already_extended"
    saved_second = json.loads((second / "run.json").read_text(encoding="utf-8"))
    assert saved_second["cycle_limit"]["effective"] == 5
    assert saved_second["cycle_limit"]["extension"]["run_id"] == first_run_id


def test_extension_is_not_applied_when_required_checks_did_not_succeed(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    # 必須チェックのある登録では、push した SHA の必須チェックが成功していなければ延長しない
    # （成功していない SHA で上限を延ばし、無人のループが止まらない表に出ない失敗の代表）
    (env.parent / "projects.toml").write_text(
        "schema_version = 1\n"
        '[workspace]\nrepo = "usaturn/agent-workspace"\nverify = "./scripts/ci/verify-devenv.sh"\n'
        f'[projects.poc]\nrepo = "{kit.repository}"\nverify = "./scripts/ci/verify.sh"\n'
        'required_checks = ["verify (full)"]\n',
        encoding="utf-8",
    )
    env.gh.check_rollup = [
        {"__typename": "CheckRun", "name": "verify (full)", "status": "COMPLETED", "conclusion": "FAILURE"}
    ]
    run_dir = Path(env.start(issue_number=1285)["run_dir"])
    ended = structural_cycle(loop, env, kit, tmp_path, run_dir, cycle_round=3, empty_commands=True)
    saved = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert ended["cycle_limit"]["not_extended_reason"] == "verification_missing"
    assert saved["cycle_limit"]["extension"] is None
    assert saved["result"]["ended_by"] == "cycle_limit"
    # 空の commands を見ただけで拒否せず、PR の必須チェックを読んで判定した
    assert env.gh.check_reads >= 1
    loop.finish(run_dir)
