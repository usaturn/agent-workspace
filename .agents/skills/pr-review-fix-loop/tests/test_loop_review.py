"""レビュアーの起動・結果の検査・再利用・資源の回収と、2 サイクル以上の流れを確かめる。

レビュアーは runner の adapter を差し替えた偽の CLI（conftest の REVIEWER_PROGRAM）で、PR は bare remote と偽の gh。
計画担当（review-fix-planning）の代わりに、テストが記録の投稿・push・指定 commit のレビューの保存・マージを行う。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Never, cast

import pytest
from pydantic import ValidationError, create_model

from tools.agent_runner import load_config
from tools.agent_runner.models import (
    Attempt,
    BatchResult,
    Identity,
    Request,
    Result,
)

pytest_plugins = ("tools.test_support.plugin",)
# 偽の担当だけを起動するので、runner の担当（AGENT_RUNNER_DEPTH=1）の中でもテストの中だけ depth を外す。
# 明示したモデル名で自己レビューを保存するので、Codex の中でもテストの中だけ CODEX_THREAD_ID・CODEX_HOME を外す
pytestmark = pytest.mark.usefixtures("outside_runner", "outside_codex")


def registered_worktrees(root: Path) -> list[str]:
    listing = subprocess.run(
        ["git", "-C", str(root), "worktree", "list", "--porcelain"], check=True, capture_output=True, text=True
    ).stdout
    return [line.removeprefix("worktree ") for line in listing.splitlines() if line.startswith("worktree ")]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def review_config(env: Any) -> Any:
    """find_reusable に渡す runner 設定（実担当の runtime の決定に使う）。"""
    return load_config(env.template, workflow="review")


# --- 結果の検査 ---------------------------------------------------------------------------------------------------


def accepted_result(
    env: Any, tmp_path: Path, *, runtime: str = "pi", session_id: str = "unknown"
) -> tuple[Result, str]:
    """検査を通る 1 人分の runner の結果（成果 2 件をレビューディレクトリに置く）。"""
    head = env.gh.head()
    review, candidates = env.place_review(head, "alpha-model", findings=1, runtime=runtime)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    request = Request(
        run_id="run-1",
        request_id="request-1",
        agent_id="alpha",
        role="inspect",
        work_dir=worktree,
        prompt="review",
        deadline_seconds=60.0,
        result_shape="json",
    )
    request_path = tmp_path / "request.json"
    request_path.write_text(request.model_dump_json(), encoding="utf-8")
    document = read(candidates)
    document["reviewer"]["provenance"].update(
        {
            "run_id": request.run_id,
            "request_id": request.request_id,
            "agent_id": request.agent_id,
            "role": request.role,
            "session_id": session_id,
        }
    )
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    payload: dict[str, Any] = {
        "schema_version": 1,
        "status": "success",
        "run_id": "run-1",
        "request_id": "request-1",
        "agent_id": "alpha",
        "role": "inspect",
        "repository": "usaturn/maatlog-poc",
        "pr_number": 900,
        "pr_head": head,
        "reviewed_head": head,
        "review_file": str(review),
        "findings_file": str(candidates),
        "active_findings": 1,
        "cleanup": "success",
        "cleanup_details": {},
        "retained_paths": None,
        "reason": None,
        "reviewer": document["reviewer"],
        "timing": document["timing"],
    }
    attempt = Attempt(
        agent_id="alpha",
        state="success",
        identity=Identity(model="alpha-model"),
        exit_code=0,
        elapsed_seconds=1.0,
        stop_confirmed=True,
        work_dir=worktree,
        request_path=request_path,
        payload=payload,
    )
    result = Result(
        request_id="request-1",
        role="inspect",
        requested_agent="alpha",
        actual_agent="alpha",
        state="success",
        attempts=[attempt],
    )
    return result, head


def test_verify_reviewer_rejects_muse_session_from_another_attempt(loop: Any, env: Any, tmp_path: Path) -> None:
    session = "current-session"
    result, head = accepted_result(env, tmp_path, runtime="muse", session_id=session)
    attempt = result.attempts[0]
    model = attempt.identity.model
    stream = {"id": session}
    run = {"id": "current-run"}
    events = [
        {
            "stream": stream,
            "payload_type": "run.model.configured",
            "payload": {"run_stream": run, "model_id": model},
        },
        {"stream": stream, "payload_type": "run.lifecycle.started", "payload": {"run_stream": run}},
    ]
    (tmp_path / "stdout.log").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )

    def receive(entered_session: str) -> Any:
        stopped = attempt.model_copy(update={"identity": Identity(model=model, session_id=entered_session)})
        return loop.verify_reviewer(
            result.model_copy(update={"attempts": [stopped]}),
            runtimes={"alpha": "muse"},
            pr=pr,
            head=head,
            review_dir=env.review_dir,
        )

    rejected = receive("another-attempt-session")
    assert rejected.verdict == "rejected" and rejected.identity_rejected
    assert receive(session).verdict == "accepted"


def broken(result: Result, case: str, tmp_path: Path) -> Result:
    attempt = result.attempts[-1]
    payload: dict[str, Any] = dict(cast(dict[str, Any], attempt.payload))
    attempt_update: dict[str, Any] = {}
    result_update: dict[str, Any] = {}
    if case == "outer_failed":
        result_update["state"] = "timed_out"
    elif case == "stop_unconfirmed":
        attempt_update["stop_confirmed"] = False
    elif case == "payload_failed":
        payload["status"] = "failed"
    elif case == "request_mismatch":
        payload["request_id"] = "request-2"
    elif case == "actual_agent_mismatch":
        result_update["actual_agent"] = "beta"
    elif case == "reviewed_head_mismatch":
        payload["reviewed_head"] = "0" * 40
    elif case == "review_outside_dir":
        outside = tmp_path / "outside.md"
        outside.write_text(Path(payload["review_file"]).read_text(encoding="utf-8"), encoding="utf-8")
        payload["review_file"] = str(outside)
    elif case == "pair_mismatch":
        review = Path(payload["review_file"])
        review.write_text(review.read_text(encoding="utf-8").split("## High")[0], encoding="utf-8")
    elif case == "reviewer_review_file_mismatch":
        candidates = Path(payload["findings_file"])
        document = read(candidates)
        document["reviewer"]["review_file"] = "other-reviewer.md"
        candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    attempt_update["payload"] = payload
    attempts = [attempt.model_copy(update=attempt_update)]
    return result.model_copy(update={**result_update, "attempts": attempts})


@pytest.mark.parametrize(
    "case",
    [
        "outer_failed",
        "stop_unconfirmed",
        "payload_failed",
        "request_mismatch",
        "actual_agent_mismatch",
        "reviewed_head_mismatch",
        "review_outside_dir",
        "pair_mismatch",
        "reviewer_review_file_mismatch",
    ],
)
def test_verify_reviewer_rejects_each_broken_condition(loop: Any, env: Any, tmp_path: Path, case: str) -> None:
    result, head = accepted_result(env, tmp_path)
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )

    entry = loop.verify_reviewer(
        broken(result, case, tmp_path),
        runtimes={"alpha": "pi", "beta": "claude-code"},
        pr=pr,
        head=head,
        review_dir=env.review_dir,
    )

    assert entry.verdict == "rejected"
    assert entry.reason


def test_reviewer_accepts_matching_long_history_and_rejects_same_short_prefix(
    loop: Any, env: Any, tmp_path: Path
) -> None:
    result, head = accepted_result(env, tmp_path)
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )
    payload = cast(dict[str, Any], result.attempts[-1].payload)
    review = Path(payload["review_file"])
    markdown = review.read_text(encoding="utf-8")
    history_row = next(line for line in markdown.splitlines() if line.endswith("| Initial |"))
    matching = head[:13]
    review.write_text(
        markdown.replace(history_row, history_row.replace(f"`{head[:12]}`", f"`{matching}`")), encoding="utf-8"
    )

    entry = loop.verify_reviewer(
        result, runtimes={"alpha": "pi", "beta": "claude-code"}, pr=pr, head=head, review_dir=env.review_dir
    )
    assert entry.verdict == "accepted"
    reusable = loop.find_reusable(env.review_dir, pr, head, config=review_config(env))
    assert [Path(item.review_file) for item in reusable] == [review]

    different = matching[:-1] + ("0" if matching[-1] != "0" else "1")
    review.write_text(review.read_text(encoding="utf-8").replace(f"`{matching}`", f"`{different}`"), encoding="utf-8")

    entry = loop.verify_reviewer(
        result, runtimes={"alpha": "pi", "beta": "claude-code"}, pr=pr, head=head, review_dir=env.review_dir
    )
    assert entry.verdict == "rejected"
    assert loop.find_reusable(env.review_dir, pr, head, config=review_config(env)) == []


def test_review_executes_after_run_against_saved_result(loop: Any, env: Any, tmp_path: Path) -> None:
    marker = tmp_path / "hook-result.json"
    program = f"import pathlib,sys; pathlib.Path({str(marker)!r}).write_bytes(pathlib.Path(sys.argv[1]).read_bytes())"
    with env.template.open("a") as stream:
        stream.write(
            "\n[workflows.review]\nafter_run = " + json.dumps([[sys.executable, "-c", program, "{result}"]]) + "\n"
        )
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    reviewed = loop.review(
        run_dir,
        github=env.github,
        adapter_loader=env.reviewers({"alpha": "success", "beta": "success"}),
        tmp_root=env.tmp_root,
    )
    assert len(reviewed["accepted"]) == 2
    assert read(marker)["state"] == "success"
    reports = read(run_dir / "cycle-1.json")["review"]["after_run"]
    assert reports[0]["state"] == "success" and reports[0]["stop_confirmed"]


def commit_pinned_skill(env: Any) -> str:
    """新 run が固定する親 checkout に、レビュアーが読む主スキルを commit する。"""
    skill = env.parent / ".agents/skills/pr-review/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("pinned review skill\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(env.parent), "add", "."], check=True)
    subprocess.run(["git", "-C", str(env.parent), "commit", "-qm", "review skill"], check=True)
    return subprocess.run(
        ["git", "-C", str(env.parent), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_pinned_run_accepts_the_attempt_worktrees_tool_commit(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    reviewed = loop.review(
        run_dir,
        github=env.github,
        adapter_loader=env.reviewers({"alpha": "success", "beta": "success"}),
        tmp_root=env.tmp_root,
    )

    assert sorted(item["agent"] for item in reviewed["accepted"]) == ["alpha", "beta"]
    assert reviewed["rejected"] == []
    assert read(run_dir / "run.json")["pinned_review_tools"] is True


def review_through_rerun(loop: Any, env: Any, run_dir: Path, adapter: Any) -> Any:
    result = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    if result["next"][-3] == "review":
        result = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    return result


def test_pinned_run_stops_when_an_old_helper_artifact_would_reach_the_plan(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    with pytest.raises(loop.LoopError) as error:
        review_through_rerun(
            loop, env, run_dir, env.reviewers({"alpha": "success", "beta": "success"}, old_helpers={"beta"})
        )

    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    entries = {entry["actual_agent"]: entry for entry in cycle["review"]["reviewers"]}
    assert entries["alpha"]["verdict"] == "accepted"
    assert entries["beta"]["verdict"] == "rejected" and entries["beta"]["identity_rejected"] is True


def test_new_run_does_not_reuse_or_plan_with_an_unverified_saved_artifact(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    head = env.gh.head()
    first = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(first, github=env.github)
    with pytest.raises(loop.LoopError):
        review_through_rerun(
            loop, env, first, env.reviewers({"alpha": "success", "beta": "success"}, old_helpers={"beta"})
        )
    loop.finish(first, abort="external: beta の成果を固定した版で照合できない")
    candidates = env.review_dir / "findings" / f"beta-model-{head[:12]}.json"
    saved = candidates.read_bytes()

    second = Path(env.start(pinned=True)["run_dir"])
    begun = loop.cycle_begin(second, github=env.github)
    assert begun["review"]["mode"] == "run" and begun["review"]["reused"] == []
    unverified = read(second / "cycle-1.json")["review"]["unverified_saved"]
    assert [item["agents"] for item in unverified] == [["beta"]]

    with pytest.raises(loop.LoopError) as error:
        review_through_rerun(loop, env, second, env.reviewers({"alpha": "success", "beta": "crash"}))
    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(second / "cycle-1.json")
    assert cycle["state"] == "reviewing"  # 計画へ進まない
    beta = {e["actual_agent"]: e for e in cycle["review"]["reviewers"]}["beta"]
    assert beta["identity_rejected"] is True
    assert candidates.read_bytes() == saved  # 保存済みの成果は変えない


def test_pinned_rerun_cannot_plan_with_an_unverified_fallback_pair(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    env.template.write_text(
        env.template.read_text(encoding="utf-8").replace(
            'agents = ["alpha", "beta"]', 'agents = ["alpha"]\nfallback = ["beta"]'
        ),
        encoding="utf-8",
    )
    old_review, _ = env.place_review(env.gh.head(), "alpha-model", agent_id="alpha")
    old_contents = old_review.read_bytes()
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    adapter = env.reviewers(
        {
            "alpha": [{"exit": 1, "stderr": "request failed: connection reset by peer\n"}, "success"],
            "beta": "missing_tools_other_skill",
        },
        findings=1,
    )
    beta = read(adapter.scenario)["agents"]["beta"]
    review, findings_path = (Path(beta[field]) for field in ("review_file", "findings_file"))

    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert first["next"][-3] == "review"
    saved_review, saved_findings = review.read_bytes(), findings_path.read_bytes()

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert any(arg.startswith("--abort=") for arg in error.value.next_command)
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    entry = cycle["review"]["reviewers"][0]
    assert entry["verdict"] == "accepted" and entry["review_file"] == str(old_review)
    assert old_review.read_bytes() != old_contents
    pair = next(item for item in error.value.details["rejection"]["errors"] if item["location"] == str(review))
    assert pair["agents"] == ["beta"] and pair["reason"]
    assert Path(pair["findings_file"]) == findings_path
    assert pair["review_sha256"] == hashlib.sha256(saved_review).hexdigest()
    assert pair["findings_sha256"] == hashlib.sha256(saved_findings).hexdigest()
    assert review.read_bytes() == saved_review and findings_path.read_bytes() == saved_findings


def test_pinned_run_stops_when_a_stopped_attempt_saved_artifacts_without_a_payload(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    head = env.gh.head()
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    with pytest.raises(loop.LoopError) as error:
        loop.review(
            run_dir,
            github=env.github,
            adapter_loader=env.reviewers({"alpha": "success", "beta": "saved_then_crash"}, old_helpers={"beta"}),
            tmp_root=env.tmp_root,
        )

    assert (error.value.code, error.value.stage) == (4, "review")
    # 応答を失っても成果は残り、固定した版を照合できないので計画へ進めない
    assert (env.review_dir / "findings" / f"beta-model-{head[:12]}.json").exists()
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    entries = {entry["actual_agent"]: entry for entry in cycle["review"]["reviewers"]}
    assert entries["alpha"]["verdict"] == "accepted"
    assert entries["beta"]["verdict"] == "rejected" and entries["beta"]["identity_rejected"] is True


def test_pinned_run_stops_when_a_successful_receipt_reports_a_failed_cleanup(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    head = env.gh.head()
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    with pytest.raises(loop.LoopError) as error:
        review_through_rerun(
            loop, env, run_dir, env.reviewers({"alpha": "success", "beta": "saved_then_failed"}, old_helpers={"beta"})
        )

    assert (error.value.code, error.value.stage) == (4, "review")
    # 旧 helper は成果を保存した後、receipt を success のまま payload を failed にする。runner の成功だけを見ると
    # 未照合の成果が計画へ混ざるので、再実行でも payload の結果を含めて照合し、通らなければ工程を止める
    assert (env.review_dir / "findings" / f"beta-model-{head[:12]}.json").exists()
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    entries = {entry["actual_agent"]: entry for entry in cycle["review"]["reviewers"]}
    assert entries["alpha"]["verdict"] == "accepted"
    assert entries["beta"]["verdict"] == "rejected" and entries["beta"]["identity_rejected"] is True


def test_pinned_run_supplements_missing_status_and_review_tools_from_the_run_record(loop: Any, env: Any) -> None:
    commit = commit_pinned_skill(env)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    reviewed = loop.review(
        run_dir,
        github=env.github,
        adapter_loader=env.reviewers({"alpha": "success", "beta": "missing_status_and_tools"}, findings=1),
        tmp_root=env.tmp_root,
    )

    assert sorted(item["agent"] for item in reviewed["accepted"]) == ["alpha", "beta"]
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "planning"
    entries = {entry["actual_agent"]: entry for entry in cycle["review"]["reviewers"]}
    supplemented = entries["beta"]["supplemented"]
    fields = {item["field"]: item for item in supplemented["fields"]}
    assert fields["status"]["original_present"] is False and fields["status"]["value"] == "success"
    assert fields["review_tools"]["original_present"] is False
    assert fields["review_tools"]["value"]["commit"] == commit
    batch = read(Path(cycle["review"]["batch"]["result_file"]))
    attempt = next(result for result in batch["results"] if result["actual_agent"] == "beta")["attempts"][-1]
    assert fields["review_tools"]["value"]["worktree"] == attempt["work_dir"]
    run_record = Path(supplemented["run_record"])
    assert run_record.parent == env.review_dir / "runs"
    assert supplemented["run_record_sha256"] == hashlib.sha256(run_record.read_bytes()).hexdigest()
    assert supplemented["request_sha256"] == read(run_record)["inputs"]["request"]["sha256"]
    assert supplemented["status"]["value"] == "success"
    assert entries["beta"]["warnings"]
    assert entries["alpha"]["supplemented"] is None


def test_pinned_run_stops_when_the_run_record_does_not_match_missing_status_payload(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    with pytest.raises(loop.LoopError) as error:
        review_through_rerun(
            loop, env, run_dir, env.reviewers({"alpha": "success", "beta": "missing_status_bad_hash"}, findings=1)
        )

    # 実行記録のハッシュが候補一覧と合わないので、補わずに未照合の成果として止める
    assert (error.value.code, error.value.stage) == (4, "review")
    entries = {entry["actual_agent"]: entry for entry in read(run_dir / "cycle-1.json")["review"]["reviewers"]}
    assert entries["beta"]["verdict"] == "rejected" and entries["beta"]["identity_rejected"] is True
    assert entries["beta"]["supplemented"] is None


def test_pinned_run_does_not_supplement_an_artifact_from_another_tool_version(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    with pytest.raises(loop.LoopError) as error:
        review_through_rerun(
            loop, env, run_dir, env.reviewers({"alpha": "success", "beta": "missing_tools_other_skill"}, findings=1)
        )

    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    beta = {entry["actual_agent"]: entry for entry in cycle["review"]["reviewers"]}["beta"]
    assert beta["verdict"] == "rejected" and beta["identity_rejected"] is True
    assert beta["supplemented"] is None
    assert any(problem["field"] == "candidates.skill" and problem["pinned"] for problem in beta["problems"])
    assert beta["preserved"] and all(Path(path).is_file() for path in beta["preserved"])


def test_pinned_rerun_must_replace_rejected_artifacts_found_in_the_run_record(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit_pinned_skill(env)
    real = loop.run_workflow

    def omit_beta_paths(*args: Any, **kwargs: Any) -> BatchResult:
        batch: BatchResult = real(*args, **kwargs)
        beta = next(item for item in batch.results if item.actual_agent == "beta")
        payload = cast(dict[str, Any], beta.attempts[-1].payload)
        del payload["review_file"], payload["findings_file"]
        return batch

    for different_name in (False, True):
        run_dir = Path(env.start(pinned=True)["run_dir"])
        loop.cycle_begin(run_dir, github=env.github)
        initial = env.reviewers({"alpha": "success", "beta": "missing_tools_other_skill"}, findings=1)
        spec = read(initial.scenario)["agents"]["beta"]
        original_paths = [Path(spec[field]) for field in ("review_file", "findings_file")]
        with monkeypatch.context() as patch:
            patch.setattr(loop, "run_workflow", omit_beta_paths)
            first = loop.review(run_dir, github=env.github, adapter_loader=initial, tmp_root=env.tmp_root)
        assert first["rerun"]["agents"] == ["beta"]
        assert first["next"][-3] == "review"

        retry = env.reviewers({"beta": "success"}, findings=1)
        if different_name:
            scenario = read(retry.scenario)
            beta = scenario["agents"]["beta"]
            reviewer = beta["document"]["reviewer"]
            model = reviewer["model"]
            new_model = f"{model}-retry"
            for field in ("review_file", "findings_file", "markdown"):
                beta[field] = beta[field].replace(model, new_model)
            reviewer.update(model=new_model, review_file=Path(beta["review_file"]).name)
            retry.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")

            with pytest.raises(loop.LoopError) as error:
                loop.review(run_dir, github=env.github, adapter_loader=retry, tmp_root=env.tmp_root)

            assert (error.value.code, error.value.stage) == (4, "review")
            errors = error.value.details["rejection"]["errors"]
            unresolved = {Path(item["location"]) for item in errors if item.get("field") == "unresolved"}
            assert unresolved == set(original_paths)
            cycle = read(run_dir / "cycle-1.json")
            assert cycle["state"] == "reviewing"
            assert all(entry["verdict"] == "accepted" for entry in cycle["review"]["reviewers"])
            assert all(path.is_file() for path in original_paths)
        else:
            reviewed = loop.review(run_dir, github=env.github, adapter_loader=retry, tmp_root=env.tmp_root)

            assert {item["agent"] for item in reviewed["accepted"]} == {"alpha", "beta"}
            assert read(run_dir / "cycle-1.json")["state"] == "planning"
            loop.finish(run_dir, abort="external: 同じパスへの置き換えを確認した")
            env.push("別名での再実行を確認するための変更")


def test_new_run_is_rejected_by_the_old_record_shape_and_old_runs_stay_unpinned(loop: Any, env: Any) -> None:
    commit_pinned_skill(env)
    new_dir = Path(env.start(pinned=True)["run_dir"])
    pinned = read(new_dir / "run.json")
    old_version: Any = cast(Any, create_model)(
        "OldRunRecord",
        __base__=loop.StrictModel,
        **{
            name: (field.annotation, field)
            for name, field in loop.RunRecord.model_fields.items()
            if name != "pinned_review_tools"
        },
    )
    with pytest.raises(ValidationError):
        old_version.model_validate(pinned)
    loop.finish(new_dir, abort="external: 互換性の確認")

    old_dir = Path(env.start(pinned=False)["run_dir"])
    loop.cycle_begin(old_dir, github=env.github)
    assert "pinned_review_tools" not in read(old_dir / "run.json")
    loaded = loop.load_run(old_dir)
    assert loaded.pinned_review_tools is None
    loop.save_run(old_dir, loaded)
    assert "pinned_review_tools" not in read(old_dir / "run.json")


def test_reuse_counts_only_pairs_for_the_current_head(loop: Any, env: Any, kit: Any) -> None:
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )
    old = env.gh.head()
    env.place_review(old, "gamma")
    new = env.push("新しい commit")
    env.place_review(new, "alpha", commit=True)
    # gamma の本文を新しい HEAD のものに上書きした（候補一覧は古い HEAD のまま）
    env.place_review(new, "gamma")
    stale = env.review_dir / "findings" / f"gamma-{old[:12]}.json"
    assert stale.exists()

    reused_new = loop.find_reusable(env.review_dir, pr, new, config=review_config(env))
    reused_old = loop.find_reusable(env.review_dir, pr, old, config=review_config(env))

    assert sorted(Path(item.review_file).name for item in reused_new) == ["alpha-commit-" + new + ".md", "gamma.md"]
    assert reused_old == []


def test_reuse_skips_pair_whose_reviewer_review_file_differs(loop: Any, env: Any) -> None:
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )
    head = env.gh.head()
    _, candidates = env.place_review(head, "alpha-model", agent_id="alpha")
    document = read(candidates)
    document["reviewer"]["review_file"] = "other-reviewer.md"
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    assert loop.find_reusable(env.review_dir, pr, head, config=review_config(env)) == []


# --- レビューの起動 -----------------------------------------------------------------------------------------------


def test_review_records_partial_failure_and_cleans_owned_worktrees(loop: Any, env: Any) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    adapter = env.reviewers({"alpha": "success", "beta": "failed"}, findings=1)

    pending = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert pending["rerun"]["agents"] == ["beta"]
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert sorted(adapter.launched) == ["alpha", "beta", "beta"]
    assert [item["agent"] for item in reviewed["accepted"]] == ["alpha"]
    assert [item["agent"] for item in reviewed["rejected"]] == ["beta"]
    assert reviewed["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "planning"
    beta = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "beta")
    assert beta["verdict"] == "rejected" and beta["active_findings"] is None
    assert (run_dir / "cycle-1/review-result.json").is_file()
    run = read(run_dir / "run.json")
    assert [resource["state"] for resource in run["resources"]] == ["removed", "removed"]
    assert not any(Path(resource["path"]).exists() for resource in run["resources"])
    assert registered_worktrees(env.parent) == [str(env.parent)]


def test_review_with_no_accepted_reviewer_fails_with_code_6(loop: Any, env: Any) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    adapter = env.reviewers({"alpha": "failed", "beta": "failed"})
    # 全員が runner の成功の後に却下されたので、まず全員を 1 回だけ再実行する
    pending = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert pending["accepted"] == [] and pending["rerun"]["agents"] == ["alpha", "beta"]

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (6, "review")
    assert error.value.next_command[-4:-1] == ["finish", "--run", str(run_dir)]
    assert loop.status(run_dir=run_dir)["next"] == error.value.next_command
    cycle = read(run_dir / "cycle-1.json")
    assert [item["verdict"] for item in cycle["review"]["reviewers"]] == ["rejected", "rejected"]
    finished = loop.finish(run_dir, abort="external: レビュアーが全員失敗した")
    assert finished["lock_released"] is True


# --- 2 サイクル以上 -----------------------------------------------------------------------------------------------


def test_two_cycles_run_reviewers_when_only_the_pre_push_self_review_exists(
    loop: Any, env: Any, kit: Any, tmp_path: Path
) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])

    # サイクル 1: レビュアー 2 人（1 人は失敗）→ 計画が skip 1 件・fix 1 件を決め、修正を push する
    first = loop.cycle_begin(run_dir, github=env.github)
    assert first["review"]["mode"] == "run"
    head1 = first["head"]
    adapter1 = env.reviewers({"alpha": "success", "beta": "failed"}, findings=1)
    loop.review(run_dir, github=env.github, adapter_loader=adapter1, tmp_root=env.tmp_root)
    loop.review(run_dir, github=env.github, adapter_loader=adapter1, tmp_root=env.tmp_root)  # beta の再実行
    skip_ref = f"alpha-model#M-1@{head1[:12]}"
    fix_ref = f"alpha-model#H-1@{head1[:12]}"
    head2 = env.push("H-1 の修正")
    # 計画の push 前の PR 全体レビュー（指定 commit のレビュー）の成果が、レビューディレクトリに残る。
    # 司令塔が runner を通さずに置いた自己レビューで、provenance の agent_id・role は unknown
    env.place_review(head2, "planner-model", commit=True, agent_id="unknown", role="unknown")
    env.gh.post_record(
        kit.round_record(
            1,
            head1,
            "fixes_pushed",
            [kit.decision(skip_ref, "skip", "new"), kit.decision(fix_ref, "fix", "new")],
            commit=head2,
            seats=[kit.seat(head1, "alpha-model")],
        )
    )
    ended1 = loop.cycle_end(run_dir, github=env.github, pushed_sha=head2)
    assert ended1["next"][-3:] == ["cycle-begin", "--run", str(run_dir)]

    # サイクル 2: HEAD は push した commit。残っているのは自己レビューだけなので、レビュアーを起動する
    adapter2 = env.reviewers({"alpha": "success", "beta": "success"})
    second = loop.cycle_begin(run_dir, github=env.github)
    assert second["review"]["mode"] == "run"
    assert second["review"]["reused"] == []
    loop.review(run_dir, github=env.github, adapter_loader=adapter2, tmp_root=env.tmp_root)
    assert adapter2.launched  # 設定された inspect のレビュアーが起動した
    comment = env.gh.post_record(
        kit.round_record(
            2,
            head2,
            "no_fix_needed",
            [
                kit.decision(skip_ref, "skip", "inherited"),
                kit.decision(fix_ref, "resolved", "changed", previous_state="fix"),
            ],
            seats=[kit.seat(head2, "alpha-model"), kit.seat(head2, "beta-model")],
        )
    )
    kit.finalize_result(
        Path(second["finalize_result_file"]), "no_fix_needed", merged=True, round_=2, comment_id=comment
    )
    env.gh.merge()
    ended2 = loop.cycle_end(run_dir, github=env.github, round_dir=tmp_path)
    finished = loop.finish(run_dir)

    assert ended2["outcome"] == "no_fix_needed"
    assert finished["result"] == {
        "outcome": "no_fix_needed",
        "ended_by": "outcome",
        "stop_reason": None,
        "merged": True,
        "cycles": 2,
    }
    assert not (env.review_dir / "loop/lock.json").exists()
    # サイクルごとに参考データの索引が残る
    cycle1, cycle2 = read(run_dir / "cycle-1.json"), read(run_dir / "cycle-2.json")
    alpha = next(item for item in cycle1["review"]["reviewers"] if item["actual_agent"] == "alpha")
    assert alpha["findings_sha256"] == loop.sha256_file(Path(alpha["findings_file"]))
    assert alpha["identity"]["model"] == "alpha-model"
    assert cycle1["planning"]["decisions"]["state"] == {"skip": 1, "fix": 1}
    assert cycle2["review"]["mode"] == "run"
    assert sorted(item["actual_agent"] for item in cycle2["review"]["reviewers"]) == ["alpha", "beta"]
    assert cycle2["planning"]["decisions"]["change"] == {"inherited": 1, "changed": 1}
    assert cycle2["planning"]["finalize"]["round_dir"] == str(tmp_path.resolve())


def test_reviewers_receive_the_previous_round_when_the_head_moved(loop: Any, env: Any, kit: Any) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    head1 = loop.cycle_begin(run_dir, github=env.github)["head"]
    review_through_rerun(loop, env, run_dir, env.reviewers({"alpha": "success"}))
    skip_ref = f"alpha-model#M-1@{head1[:12]}"
    pushed = env.push("修正")
    env.gh.post_record(
        kit.round_record(
            1,
            head1,
            "fixes_pushed",
            [kit.decision(skip_ref, "skip", "new"), kit.decision(f"alpha-model#H-1@{head1[:12]}", "fix", "new")],
            commit=pushed,
            seats=[kit.seat(head1, "alpha-model")],
        )
    )
    loop.cycle_end(run_dir, github=env.github, pushed_sha=pushed)
    head3 = env.push("別の人の push")

    second = loop.cycle_begin(run_dir, github=env.github)
    assert second["review"]["mode"] == "run"
    assert second["notes"]
    review_through_rerun(loop, env, run_dir, env.reviewers({"alpha": "success"}))

    received = kit.records.read_state(kit.records.comments_from_api(read(env.root / "copies/alpha.json")))
    assert [entry["round"] for entry in received["rounds"]] == [1]
    assert received["decisions"][0]["state"] == "skip"
    env.gh.post_record(
        kit.round_record(
            2,
            head3,
            "stopped",
            [kit.decision(skip_ref, "skip", "inherited")],
            stop_reason="permission: 追加レビューの認可が無い",
            seats=[kit.seat(head3, "alpha-model")],
        )
    )
    ended = loop.cycle_end(run_dir, github=env.github)
    assert ended["outcome"] == "stopped"
    assert loop.finish(run_dir)["result"]["outcome"] == "stopped"


def write_document(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def controller_self_review(
    loop: Any, env: Any, kit: Any, run_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    """計画中のサイクルで、司令塔が採用した修正を未 push の commit にし、self の自己レビューを保存する。

    1 回枠の予約の証跡と roles.json は run_roles.py、ループの状態は loop.py が書いたものを使い、pr-review の helper の
    prepare --self-review-planning → complete で成果 2 件と実行記録を保存する。計画担当の代わりにテストが置くのは、
    暫定の v2 planning と fix-check の入力（確認済みの一覧）だけである。
    """
    run = read(run_dir / "run.json")
    controller, source_head = run["controller"], read(run_dir / "cycle-1.json")["head"]
    (env.work / "change.txt").write_text("H-1 の修正\n", encoding="utf-8")
    kit.git(env.work, "add", "change.txt")
    kit.git(env.work, "commit", "-qm", "H-1 の修正")
    revision = kit.git(env.work, "rev-parse", "HEAD")
    pr = {"repository": kit.repository, "number": kit.number}
    planner: dict[str, Any] = {
        "model": controller["model"],
        "runtime": controller["runtime"],
        "provenance": {
            "agent_id": "self",
            "role": "decide",
            **dict.fromkeys(("provider", "effort", "session_id", "cli_version", "run_id", "request_id"), "unknown"),
            "skills": [],
        },
    }
    planning = env.review_dir / "verified" / f"{source_head[:12]}.planning.json"
    write_document(
        planning,
        {
            "schema": "review-findings/v2",
            "kind": "planning",
            "pr": pr,
            "reviewed_head": source_head,
            "planner": planner,
            "verified_file": f"verified/{source_head[:12]}.json",
            "stages": {"decide_seconds": None, "fix_seconds": None, "fix_check_seconds": []},
            "fix_checks": [],
            "outcome": "stopped",
            "comment_id": None,
            "activities": [],
            "rework": [],
        },
    )
    staging = tmp_path / "fix-staging"
    write_document(
        staging / "verified-input.json",
        {
            "schema": "review-findings/v1",
            "kind": "verified",
            "mode": "cycle",
            "pr": pr,
            "reviewed_head": source_head,
            "base": env.base(),
            "verifier": {"model": controller["model"], "runtime": controller["runtime"]},
            "skill": {"path": ".agents/skills/review-verify/SKILL.md", "sha256": "0" * 64},
            "timing": {"started_at": "2026-10-08T06:00:00Z", "finished_at": "2026-10-08T06:00:00Z", "seconds": 0},
            "inputs": [],
            "coverage": {"closed": [], "remaining": []},
            "findings": [],
            "accuracy": {"reviewers": [], "find_seconds": {}, "verify_seconds": 0},
        },
    )
    round_dir = tmp_path / "round-1"
    round_dir.mkdir()
    batch = loop.run_roles.run(
        load_config(env.template, workflow="fix"),
        "self-review",
        {
            "repository": str(env.work),
            "source_head": source_head,
            "revision": revision,
            "pr": pr,
            "prompt": {role: f"{role}: テストの依頼" for role in ("implement", "self-review", "fix-check")},
        },
        round_dir / "self-review",
        planning_file=planning,
        fix_input={
            "repository": str(env.work),
            "from": source_head,
            "to": revision,
            "fix_ids": [f"alpha-model#H-1@{source_head[:12]}"],
            "fix_sections": "## Fix\nH-1 を直した。",
            "verified_file": str(staging / "verified-input.json"),
            "review_dir": str(staging),
        },
        owner=str(round_dir),
    )
    assert read(batch.artifact_dir / "roles.json")["rejection"] is None

    review_run = loop.review_entry
    origin = f"https://github.com/{kit.repository}.git"
    kit.git(env.work, "remote", "add", "origin", origin)
    # GitHub が PR に持つ ref。helper は PR の head をここから取る
    kit.git(env.remote, "update-ref", f"refs/pull/{kit.number}/head", env.gh.head())
    comments = tmp_path / "comments.json"
    comments.write_text(json.dumps([env.gh.comments]), encoding="utf-8")
    with monkeypatch.context() as patch:
        # pr-review の helper は PR を GitHub から、base を PR の checkout の origin から読む。
        # 偽の gh と bare remote に向ける
        review_target = review_run.workspace.load_review_target()

        def live_pr(repository: str, number: int, **_: Any) -> Any:
            return review_target.PullRequest(
                kit.repository,
                kit.number,
                f"https://github.com/{kit.repository}/pull/{kit.number}",
                kit.branch,
                env.gh.head(),
                kit.repository,
                "main",
                "open",
                origin,
            )

        patch.setattr(review_target, "default_parent_root", lambda: env.parent)
        patch.setattr(review_target, "fetch_pull_request", live_pr)
        patch.setenv("GIT_CONFIG_COUNT", "1")
        patch.setenv("GIT_CONFIG_KEY_0", f"url.{env.remote.as_uri()}.insteadOf")
        patch.setenv("GIT_CONFIG_VALUE_0", origin)
        # agy の司令塔はモデルを観測できないので --model-name を渡さない
        prepared = review_run.prepare(
            review_run.parser().parse_args(
                [
                    "prepare",
                    "--pr",
                    f"https://github.com/{kit.repository}/pull/{kit.number}",
                    "--runtime",
                    controller["runtime"],
                    "--self-review-planning",
                    str(planning),
                    "--self-review-owner",
                    str(round_dir),
                    "--review-commit",
                    revision,
                    "--source-root",
                    str(env.work),
                    "--records-comments",
                    str(comments),
                    "--temp-root",
                    str(tmp_path / "sessions"),
                ]
            )
        )
        short = prepared["reviewed_head"][:12]
        Path(prepared["draft"]).write_text(
            f"- 対象: PR #{kit.number} / head {short} / 2026-10-08\n"
            f"- レビュアー: {prepared['reviewer']['model']}（ランタイム: {controller['runtime']}）\n\n"
            "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
            f"| 2026-10-08T00:00:00Z | `{short}` | Initial |\n\n"
            "## Summary\n\nPR 全体の差分を確認。active な指摘なし。\n",
            encoding="utf-8",
        )
        draft = Path(prepared["findings_draft"])
        document = read(draft)
        document["coverage"]["read"] = ["PR 全体の差分と change.txt の全文"]
        draft.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        completed: dict[str, Any] = review_run.complete(argparse.Namespace(state=prepared["state_file"]))
    return {**completed, "revision": revision, "round_dir": round_dir}


def test_agy_controller_self_review_of_an_unpushed_fix_does_not_stop_or_feed_the_next_cycle(
    loop: Any, env: Any, kit: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 既定の割り当て（self-review = self）の agy の司令塔が保存した自己レビューの成果は、次のサイクルの
    # 保存済み成果の照合で黙ってループを止めてはならず、外部 inspect の代わりに再利用されてもならない。
    # モデルは申告しない
    started = env.start(controller_runtime="agy", controller_model=None)
    run_dir = Path(started["run_dir"])
    controller = read(run_dir / "run.json")["controller"]

    # サイクル 1: レビュアー → 計画が fix を決め、未 push の commit を司令塔自身が自己レビューしてから push する
    head1 = loop.cycle_begin(run_dir, github=env.github)["head"]
    review_through_rerun(loop, env, run_dir, env.reviewers({"alpha": "success", "beta": "success"}, findings=1))
    assert read(run_dir / "cycle-1.json")["state"] == "planning"
    saved = controller_self_review(loop, env, kit, run_dir, tmp_path, monkeypatch)
    assert saved["status"] == "success"
    head2 = saved["revision"]
    kit.git(env.work, "push", "-q", str(env.remote), f"HEAD:refs/heads/{kit.branch}")
    assert env.gh.head() == head2
    candidates = read(Path(saved["findings_file"]))
    assert candidates["reviewed_head"] == head2
    assert candidates["reviewer"]["provenance"]["agent_id"] == "self"
    # 次のサイクルの HEAD の成果として、保存済み成果の照合と再利用の判定の対象になる
    assert Path(saved["findings_file"]).name.endswith(f"-{head2[:12]}.json")
    skip_ref, fix_ref = f"alpha-model#M-1@{head1[:12]}", f"alpha-model#H-1@{head1[:12]}"
    posted = env.gh.post_record(
        kit.round_record(
            1,
            head1,
            "fixes_pushed",
            [kit.decision(skip_ref, "skip", "new"), kit.decision(fix_ref, "fix", "new")],
            commit=head2,
            seats=[kit.seat(head1, "alpha-model"), kit.seat(head1, "beta-model")],
            controller=controller,
        )
    )
    # 司令塔がサイクルの最後に planning を完成させる（run_roles.py の pre_push_review の予約は残す）
    planning_file = env.review_dir / "verified" / f"{head1[:12]}.planning.json"
    planning = read(planning_file)
    planning.update(outcome="fixes_pushed", comment_id=posted)
    planning["activities"].append(
        {"stage": "decide", "actor": planning["planner"], "seconds": None, "waiting_seconds": None}
    )
    write_document(planning_file, planning)
    loop.cycle_end(run_dir, github=env.github, pushed_sha=head2, round_dir=saved["round_dir"])

    # サイクル 2: 保存済み成果の照合が自己レビューの成果で止まらず、自己レビューは inspect の再利用に数えない
    second = loop.cycle_begin(run_dir, github=env.github)
    assert second["head"] == head2
    assert (second["review"]["mode"], second["review"]["reused"]) == ("run", [])
    adapter = env.reviewers({"alpha": "success", "beta": "success"})
    reviewed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert sorted(adapter.launched) == ["alpha", "beta"]
    assert reviewed["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    assert read(run_dir / "cycle-2.json")["state"] == "planning"

    # 計画が修正不要と決め、最終化（マージ）の結果で run を閉じる
    comment = env.gh.post_record(
        kit.round_record(
            2,
            head2,
            "no_fix_needed",
            [
                kit.decision(skip_ref, "skip", "inherited"),
                kit.decision(fix_ref, "resolved", "changed", previous_state="fix"),
            ],
            seats=[kit.seat(head2, "alpha-model"), kit.seat(head2, "beta-model")],
            controller=controller,
        )
    )
    kit.finalize_result(
        Path(second["finalize_result_file"]), "no_fix_needed", merged=True, round_=2, comment_id=comment
    )
    env.gh.merge()
    assert loop.cycle_end(run_dir, github=env.github, round_dir=tmp_path)["outcome"] == "no_fix_needed"
    assert loop.finish(run_dir)["result"] == {
        "outcome": "no_fix_needed",
        "ended_by": "outcome",
        "stop_reason": None,
        "merged": True,
        "cycles": 2,
    }


# --- 排他の保持・中断と再開 ---------------------------------------------------------------------------------------


def alpha_unconfirmed(real: Callable[..., BatchResult]) -> Callable[..., BatchResult]:
    """alpha の試行を停止未確認の期限切れにし、batch を部分成功にする。"""

    def unconfirmed(*args: Any, **kwargs: Any) -> BatchResult:
        batch: BatchResult = real(*args, **kwargs)
        results = [
            item.model_copy(
                update={
                    "state": "timed_out",
                    "attempts": [
                        attempt.model_copy(update={"state": "timed_out", "stop_confirmed": False})
                        for attempt in item.attempts
                    ],
                }
            )
            if item.actual_agent == "alpha"
            else item
            for item in batch.results
        ]
        return batch.model_copy(update={"state": "partial_success", "results": results})

    return unconfirmed


def test_unconfirmed_stop_holds_the_lock_until_operator_recovery(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    monkeypatch.setattr(loop, "run_workflow", alpha_unconfirmed(loop.run_workflow))
    adapter = env.reviewers({"alpha": "success", "beta": "success"})
    with pytest.raises(loop.LoopError) as review_error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (review_error.value.code, review_error.value.stage) == (7, "resources")
    assert review_error.value.next_command[-3:] == ["recover", "--run", str(run_dir)]
    assert review_error.value.requires_input
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    assert cycle["review"]["batch"] is not None
    assert {item["verdict"] for item in cycle["review"]["reviewers"]} == {"accepted", "rejected"}
    assert read(run_dir / "run.json")["state"] == "held"
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["recover", "--run", str(run_dir)]
    resource = Path(read(run_dir / "run.json")["resources"][0]["path"])
    assert resource.exists()
    assert (env.review_dir / "loop/lock.json").exists()
    with pytest.raises(loop.LoopError) as repeated:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (repeated.value.code, repeated.value.stage) == (7, "resources")
    assert sorted(adapter.launched) == ["alpha", "beta"]

    with pytest.raises(loop.LoopError) as held:
        loop.finish(run_dir, abort="environment: レビュアーの停止を確認できない")
    assert (held.value.code, held.value.stage) == (7, "resources")
    assert read(run_dir / "run.json")["state"] == "held"
    with pytest.raises(loop.LoopError) as refused:
        loop.recover(run_dir)
    assert refused.value.code == 7
    assert (env.review_dir / "loop/lock.json").exists()

    recovered = loop.recover(run_dir, operator_confirmed_stopped="ps で runner の子プロセスが無いことを確かめた")

    assert recovered["lock_released"] is True
    assert not resource.exists()
    assert registered_worktrees(env.parent) == [str(env.parent)]
    run = read(run_dir / "run.json")
    assert run["state"] == "ended"
    assert run["resources"][0]["state"] == "removed"


def test_review_resumed_after_saved_source_check_failure_plans_with_accepted_reviewers(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    real = loop.review_identity.validate_saved_sources
    failures = {"left": 2}

    def flaky(*args: Any, **kwargs: Any) -> None:
        if failures["left"]:
            failures["left"] -= 1
            raise ValueError("照合の失敗の注入")
        real(*args, **kwargs)

    monkeypatch.setattr(loop.review_identity, "validate_saved_sources", flaky)
    adapter = env.reviewers({"alpha": "success", "beta": "success"})

    with pytest.raises(loop.LoopError) as first:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (first.value.code, first.value.stage) == (4, "review")
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["review", "--run", str(run_dir)]

    with pytest.raises(loop.LoopError) as still:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (still.value.code, still.value.stage) == (4, "review")
    assert read(run_dir / "cycle-1.json")["state"] == "reviewing"

    resumed = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert resumed["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    assert sorted(item["agent"] for item in resumed["accepted"]) == ["alpha", "beta"]
    assert read(run_dir / "cycle-1.json")["state"] == "planning"
    assert sorted(adapter.launched) == ["alpha", "beta"]


def test_review_resumed_after_the_pr_head_moved_does_not_plan(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    real = loop.review_identity.validate_saved_sources
    failures = {"left": 1}

    def flaky(*args: Any, **kwargs: Any) -> None:
        if failures["left"]:
            failures["left"] -= 1
            raise ValueError("照合の失敗の注入")
        real(*args, **kwargs)

    monkeypatch.setattr(loop.review_identity, "validate_saved_sources", flaky)
    adapter = env.reviewers({"alpha": "success", "beta": "success"})

    with pytest.raises(loop.LoopError) as first:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (first.value.code, first.value.stage) == (4, "review")
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["review", "--run", str(run_dir)]

    # 照合で止まっている間に、別の作業が PR の HEAD を進める
    env.push("照合の失敗の後に HEAD が動いた")

    with pytest.raises(loop.LoopError) as resumed:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert (resumed.value.code, resumed.value.stage) == (4, "head_moved")
    assert read(run_dir / "cycle-1.json")["state"] == "reviewing"
    assert read(run_dir / "run.json")["state"] == "running"
    assert sorted(adapter.launched) == ["alpha", "beta"]


def test_review_resumed_before_held_was_saved_does_not_plan(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    monkeypatch.setattr(loop, "run_workflow", alpha_unconfirmed(loop.run_workflow))
    save_run = loop.save_run

    class Stopped(Exception):
        pass

    def stop_before_held(target: Path, run: Any) -> None:
        if run.state == "held":
            raise Stopped
        save_run(target, run)

    # 停止未確認の batch で、サイクルを保存した後・held を run.json に保存する前に止める
    monkeypatch.setattr(loop, "save_run", stop_before_held)
    adapter = env.reviewers({"alpha": "success", "beta": "success"})
    with pytest.raises(Stopped):
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    monkeypatch.setattr(loop, "save_run", save_run)
    assert read(run_dir / "run.json")["state"] == "running"
    assert "accepted" in {item["verdict"] for item in read(run_dir / "cycle-1.json")["review"]["reviewers"]}

    with pytest.raises(loop.LoopError) as resumed:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert (resumed.value.code, resumed.value.stage) == (7, "resources")
    assert read(run_dir / "run.json")["state"] == "held"
    assert read(run_dir / "cycle-1.json")["state"] == "reviewing"


def test_interrupted_review_without_result_is_not_rerun(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    adapter = env.reviewers({"alpha": "success"})

    def interrupted(*args: Any, **kwargs: Any) -> BatchResult:
        Path(kwargs["output_dir"]).mkdir()
        raise KeyboardInterrupt

    real = loop.run_workflow
    monkeypatch.setattr(loop, "run_workflow", interrupted)
    with pytest.raises(KeyboardInterrupt):
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    monkeypatch.setattr(loop, "run_workflow", real)

    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (3, "interrupted_review")
    assert again.value.next_command[-3:] == ["recover", "--run", str(run_dir)]
    assert adapter.launched == []
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["review", "--run", str(run_dir)]

    recovered = loop.recover(run_dir, operator_confirmed_stopped="中断した helper のプロセスが無いことを確かめた")
    assert recovered["lock_released"] is True
    run = read(run_dir / "run.json")
    assert run["state"] == "abandoned"
    # runner の結果が無いと秘密が残りうるファイルを判別できないので、ディレクトリは残して報告する
    resource = run["resources"][0]
    assert resource["state"] == "retained" and Path(resource["path"]).exists()
    assert resource["path"] in recovered["retained"]
    assert registered_worktrees(env.parent) == [str(env.parent)]


# --- 最終レビューの指摘の再現 ---------------------------------------------------------------------------------------


def unconfirmed_batch(loop: Any, monkeypatch: pytest.MonkeyPatch, sensitive: Path | None = None) -> None:
    """runner が停止を確認できなかった結果の形（stop_confirmed=false と、秘密が残りうる receipt）を返させる。"""
    real = loop.run_workflow

    def unconfirmed(*args: Any, **kwargs: Any) -> BatchResult:
        batch: BatchResult = real(*args, **kwargs)
        results: list[Result] = []
        for item in batch.results:
            attempts: list[Attempt] = []
            for attempt in item.attempts:
                paths: list[Path] = (
                    [attempt.request_path.parent / "receipt.json"] if attempt.request_path is not None else []
                )
                if sensitive is not None:
                    paths.append(sensitive)
                for path in paths:
                    path.write_text("{}", encoding="utf-8")
                attempts.append(attempt.model_copy(update={"stop_confirmed": False, "sensitive_paths": paths}))
            results.append(item.model_copy(update={"attempts": attempts}))
        return batch.model_copy(update={"results": results})

    monkeypatch.setattr(loop, "run_workflow", unconfirmed)


def has_placeholder(argv: list[str] | None) -> bool:
    return argv is not None and any("<" in item and ">" in item for item in argv)


def test_next_commands_never_carry_placeholders_and_recover_rejects_them(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    unconfirmed_batch(loop, monkeypatch)
    with pytest.raises(loop.LoopError) as failed:
        loop.review(
            run_dir, github=env.github, adapter_loader=env.reviewers({"alpha": "success"}), tmp_root=env.tmp_root
        )
    assert failed.value.code == 7
    assert not has_placeholder(failed.value.next_command)
    with pytest.raises(loop.LoopError) as held:
        loop.finish(run_dir, abort="environment: レビュアーの停止を確認できない")
    with pytest.raises(loop.LoopError) as refused:
        loop.recover(run_dir)
    assert not has_placeholder(held.value.next_command)
    assert not has_placeholder(refused.value.next_command)

    with pytest.raises(loop.LoopError) as placeholder:
        loop.recover(run_dir, operator_confirmed_stopped="<確かめた事実>")
    assert placeholder.value.code == 2
    with pytest.raises(loop.LoopError):
        loop.finish(run_dir, abort="external: <理由>")
    assert (env.review_dir / "loop/lock.json").exists()


def test_recover_keeps_files_that_may_hold_secrets(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    started = env.start()
    run_dir = Path(started["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    unconfirmed_batch(loop, monkeypatch)
    with pytest.raises(loop.LoopError):
        loop.review(
            run_dir, github=env.github, adapter_loader=env.reviewers({"alpha": "success"}), tmp_root=env.tmp_root
        )
    receipts = list(Path(read(run_dir / "run.json")["resources"][0]["path"]).rglob("receipt.json"))
    assert receipts
    with pytest.raises(loop.LoopError):
        loop.finish(run_dir, abort="environment: レビュアーの停止を確認できない")

    recovered = loop.recover(run_dir, operator_confirmed_stopped="ps で runner の子プロセスが無いことを確かめた")

    assert all(path.exists() for path in receipts)
    assert set(map(str, receipts)) <= set(recovered["retained"])
    assert registered_worktrees(env.parent) == [str(env.parent)]
    assert recovered["lock_released"] is True


@pytest.mark.parametrize("case", ["other_pr_document", "symlink_inside_dir", "stale_body"])
def test_verify_reviewer_rejects_artifacts_that_do_not_belong_to_this_head(
    loop: Any, env: Any, kit: Any, tmp_path: Path, case: str
) -> None:
    result, head = accepted_result(env, tmp_path)
    attempt = result.attempts[-1]
    payload: dict[str, Any] = dict(cast(dict[str, Any], attempt.payload))
    review, candidates = Path(payload["review_file"]), Path(payload["findings_file"])
    if case == "other_pr_document":
        document = read(candidates)
        document["pr"] = {"repository": "usaturn/maatlog-poc", "number": 901}
        candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    elif case == "symlink_inside_dir":
        target = env.review_dir / "real.md"
        review.rename(target)
        review.symlink_to(target)
    else:
        review.write_text(review.read_text(encoding="utf-8").replace(head[:12], "1" * 12), encoding="utf-8")
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )

    entry = loop.verify_reviewer(
        result, runtimes={"alpha": "pi", "beta": "claude-code"}, pr=pr, head=head, review_dir=env.review_dir
    )

    assert entry.verdict == "rejected", case


@pytest.mark.parametrize("entrypoint", ["cleanup", "audit"])
def test_missing_output_parent_does_not_hide_registered_worktrees(
    loop: Any, env: Any, tmp_path: Path, entrypoint: str
) -> None:
    from tools.agent_runner.workspace import create_worktree

    run_dir = Path(env.start()["run_dir"])
    run = loop.load_run(run_dir)
    parent = tmp_path / f"{loop.TMP_PREFIX}owned"
    worktree = create_worktree(env.parent, "HEAD", parent / "child\n日本語" / "worktree")
    other = create_worktree(env.parent, "HEAD", tmp_path / "other-run" / "worktree")
    (other / "untracked").write_text("do not remove")
    resource = loop.Resource(path=str(parent), cycle=1, state="created")
    run.resources.append(resource)
    shutil.rmtree(parent)
    if entrypoint == "cleanup":
        assert loop.cleanup_output(env.parent, resource, None, force=True) == [str(worktree)]
    else:
        assert loop.audit_resources(run_dir, run) == [str(parent)]
        # A retained resource still requires stop evidence on later calls.
        assert loop.audit_resources(run_dir, run) == [str(parent)]
    assert resource.state == "retained"
    assert str(worktree) in [str(path) for path in loop._registered_worktrees(env.parent)]
    assert (other / "untracked").read_text() == "do not remove"
    assert not parent.exists()


@pytest.mark.parametrize("failure", ["inaccessible", "dangling", "git_unavailable"])
def test_missing_output_checks_fail_closed(loop: Any, env: Any, tmp_path: Path, failure: str) -> None:
    run = loop.load_run(Path(env.start()["run_dir"]))
    ancestor = tmp_path / "protected"
    ancestor.mkdir()
    parent = ancestor / f"{loop.TMP_PREFIX}owned"
    gitdir = env.parent / ".git"
    moved_gitdir = env.parent / "hidden-git"
    if failure == "inaccessible":
        parent.mkdir()
        ancestor.chmod(0)
    elif failure == "dangling":
        parent.symlink_to(tmp_path / "absent-target", target_is_directory=True)
    else:
        gitdir.rename(moved_gitdir)
    resource = loop.Resource(path=str(parent), cycle=1, state="created")
    run.resources.append(resource)
    try:
        result = loop.cleanup_output(env.parent, resource, None, force=True)
        assert result == [str(parent)] and resource.state != "removed"
    finally:
        if failure == "inaccessible":
            ancestor.chmod(0o755)
        elif failure == "git_unavailable":
            moved_gitdir.rename(gitdir)


def test_cleanup_output_keeps_a_directory_with_an_unexpected_name(loop: Any, tmp_path: Path) -> None:
    """想定外の名前のディレクトリは、回収の対象にせず残す。"""
    tool_root = tmp_path / "tool"
    subprocess.run(["git", "init", "-q", str(tool_root)], check=True)
    parent = tmp_path / "other-abc123"
    (parent / "cycle-1-review").mkdir(parents=True)
    resource = loop.Resource(path=str(parent), cycle=1, state="created")
    batch = BatchResult.model_validate(
        {
            "run_id": "run-1",
            "state": "success",
            "assignments": {},
            "results": [],
            "outside_changes": [],
            "elapsed_seconds": 0,
            "artifact_dir": parent / "cycle-1-review",
        }
    )
    retained = loop.cleanup_output(tool_root, resource, batch, force=True)
    assert parent.exists()
    assert retained != []
    assert resource.state == "retained"


def test_cleanup_without_force_keeps_a_written_worktree(loop: Any, env: Any, tmp_path: Path) -> None:
    """停止を確認した回収は force なしでも、レビュアーが書いた worktree は残す。"""
    from tools.agent_runner.workspace import create_worktree

    parent = tmp_path / f"{loop.TMP_PREFIX}written"
    worktree = create_worktree(env.parent, "HEAD", parent / "cycle-1-review" / "worktree")
    (worktree / "notes.md").write_text("reviewer\n", encoding="utf-8")
    batch = BatchResult.model_validate(
        {
            "run_id": "run-1",
            "state": "success",
            "assignments": {},
            "results": [],
            "outside_changes": [],
            "elapsed_seconds": 0,
            "artifact_dir": parent / "cycle-1-review",
        }
    )
    resource = loop.Resource(path=str(parent), cycle=1, state="created")

    retained = loop.cleanup_output(env.parent, resource, batch)

    assert resource.state == "retained"
    assert retained == [str(worktree)]
    assert (worktree / "notes.md").is_file()


# --- 未実施レビュアーの再実行 -------------------------------------------------------------------------------------


def started_cycle(loop: Any, env: Any) -> Path:
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    return run_dir


def test_reviewer_rejected_after_runner_success_is_rerun_once(loop: Any, env: Any) -> None:
    run_dir = started_cycle(loop, env)
    adapter = env.reviewers({"alpha": ["failed", "success"], "beta": "success"})

    first = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert first["rerun"]["agents"] == ["alpha"]
    assert first["next"][-3:] == ["review", "--run", str(run_dir)]
    assert [item["agent"] for item in first["accepted"]] == ["beta"]
    assert read(run_dir / "cycle-1.json")["state"] == "reviewing"
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["review", "--run", str(run_dir)]

    second = loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert sorted(adapter.launched) == ["alpha", "alpha", "beta"]
    assert sorted(item["agent"] for item in second["accepted"]) == ["alpha", "beta"]
    assert second["next"][-3:] == ["cycle-end", "--run", str(run_dir)]
    cycle = loop.load_cycles(run_dir)[-1]
    assert cycle.state == "planning"
    assert [entry.verdict for entry in cycle.review.reviewers] == ["accepted", "accepted"]
    replaced = cycle.review.rerun.replaced
    assert [(entry.actual_agent, entry.rejected_stage) for entry in replaced] == [("alpha", "payload")]
    kept = Path(replaced[0].request_file)
    assert kept.parent == run_dir / "cycle-1" / "requests"
    assert loop.sha256_file(kept) == replaced[0].request_sha256
    assert Request.model_validate_json(kept.read_text(encoding="utf-8")).agent_id == "alpha"
    assert (run_dir / "cycle-1" / "rerun-result.json").is_file()
    run = read(run_dir / "run.json")
    assert [resource["state"] for resource in run["resources"]] == ["removed", "removed"]
    assert registered_worktrees(env.parent) == [str(env.parent)]


def test_rerun_is_not_started_while_another_attempt_is_unconfirmed(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 再実行は依存する仕事なので、1 回目の batch の全試行の停止を確かめてからでないと始めない
    run_dir = started_cycle(loop, env)
    real = loop.run_workflow

    def alpha_unconfirmed(*args: Any, **kwargs: Any) -> BatchResult:
        batch: BatchResult = real(*args, **kwargs)
        results = [
            item.model_copy(
                update={
                    "attempts": [attempt.model_copy(update={"stop_confirmed": False}) for attempt in item.attempts]
                }
            )
            if item.actual_agent == "alpha"
            else item
            for item in batch.results
        ]
        return batch.model_copy(update={"results": results})

    monkeypatch.setattr(loop, "run_workflow", alpha_unconfirmed)
    adapter = env.reviewers({"alpha": "success", "beta": ["failed", "success"]})

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (7, "resources")
    assert loop.load_cycles(run_dir)[-1].review.rerun is None
    assert sorted(adapter.launched) == ["alpha", "beta"]
    assert Path(read(run_dir / "run.json")["resources"][0]["path"]).exists()


def test_request_is_kept_only_from_a_regular_file(loop: Any, env: Any, tmp_path: Path) -> None:
    result, head = accepted_result(env, tmp_path)
    attempt = result.attempts[-1]
    payload = {**cast(dict[str, Any], attempt.payload), "status": "failed"}
    target = tmp_path / "elsewhere.json"
    target.write_text(cast(Path, attempt.request_path).read_text(encoding="utf-8"), encoding="utf-8")
    link = tmp_path / "linked-request.json"
    link.symlink_to(target)
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )
    kept = tmp_path / "kept"
    # 停止を確かめられない試行のファイルは、生きた書き手が差し替えうるので読まない
    for request_path, stopped, expected in (
        (link, True, False),
        (tmp_path / "missing.json", True, False),
        (attempt.request_path, False, False),
        (attempt.request_path, True, True),
    ):
        update = {"payload": payload, "request_path": request_path, "stop_confirmed": stopped}
        failed = result.model_copy(update={"attempts": [attempt.model_copy(update=update)]})
        entry = loop.verify_reviewer(
            failed, runtimes={"alpha": "pi", "beta": "claude-code"}, pr=pr, head=head, review_dir=env.review_dir
        )
        loop.keep_rejected_request(failed, entry, kept)
        assert (entry.request_file is not None) is expected
    assert sorted(path.name for path in kept.iterdir()) == ["request-1.json"]


# --- agy の必須照合 -----------------------------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_RUN_SCRIPT = REPO_ROOT / ".agents/skills/pr-review/scripts/review_run.py"
REVIEW_RUN_RECORD_SCRIPT = REPO_ROOT / ".agents/skills/pr-review/scripts/review_run_record.py"

# 偽の agy レビュアー。runner が起動する実プロセスで、pr-review の complete と同じ形の payload と成果 2 件、
# さらに review_run 実行記録を書き、agy の stream-json（init / steps / result）を stdout に出す。
# 実 agy adapter が stream から identity を観測し、after_run の attach-runner が runner 欄を結び付ける。
# provenance の binding は自分の attempt の request.json から書く（prepare と同じ形）。session_id は scenario の値。
AGY_REVIEWER_PROGRAM = r"""
import hashlib, importlib.util, json, pathlib, re, sys
request = json.loads((pathlib.Path.cwd().parent / "request.json").read_text(encoding="utf-8"))
scenario = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
agent = request["agent_id"]
spec = scenario["agents"][agent]
assert spec["behavior"] == "success"
message = json.load(sys.stdin)
prompt = message["message"]["content"]
parameters = json.loads(re.search(r"```json\n(.*?)\n```", prompt, re.DOTALL).group(1))
conversation = spec.get("conversation_id", f"fake-{agent}")
model = spec["document"]["reviewer"]["model"]

def emit(event):
    print(json.dumps(event, ensure_ascii=False))
    sys.stdout.flush()

emit({"event": "init", "conversation_id": conversation, "init": {"model": model}})
emit({"event": "step_update", "step_update": {
    "conversation_id": conversation, "step_index": 0, "state": "DONE", "step_type": "user_input"}})
document = spec["document"]
document["reviewer"]["provenance"].update({key: request[key] for key in ("run_id", "request_id", "agent_id", "role")})
review = pathlib.Path(spec["review_file"])
candidates = pathlib.Path(spec["findings_file"])
candidates.parent.mkdir(parents=True, exist_ok=True)
review.write_text(spec["markdown"], encoding="utf-8")
candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
if scenario.get("parent") and scenario.get("record_script") and not spec.get("skip_run_record"):
    repo_root = scenario.get("repo_root")
    if repo_root and repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    rec_spec = importlib.util.spec_from_file_location("fake_agy_run_record", scenario["record_script"])
    record_mod = importlib.util.module_from_spec(rec_spec)
    rec_spec.loader.exec_module(record_mod)
    parent = pathlib.Path(scenario["parent"])
    target = {
        "repository": scenario["repository"],
        "number": scenario["number"],
        "head_ref": scenario["branch"],
        "head_sha": parameters["pr_head"],
    }
    reviewer = {key: document["reviewer"][key] for key in ("model", "runtime", "provenance")}
    started_at = document["timing"]["started_at"]
    suffix = hashlib.sha256(f"{request['run_id']}:{request['request_id']}:{agent}".encode("utf-8")).hexdigest()[:8]
    relative = record_mod.record_relative(target, started_at, model, suffix)
    record_path = record_mod.safe_record_path(parent, relative, scenario["repository"])
    record_mod.workspace.load_review_target = lambda: record_mod.workspace._load_script(
        "review_target", pathlib.Path(repo_root) / ".agents/scripts/review_target.py"
    )
    record_mod.create(
        parent,
        record_path,
        record_mod.started_document(
            target=target,
            review_kind="pr_head",
            reviewed_head=parameters["pr_head"],
            reviewer=reviewer,
            started_at=started_at,
        ),
    )
    inputs = {
        "request": None,
        "previous_review": None,
        "records": {"sha256": "0" * 64, "decisions": {}},
        "diff": {"files": 0, "added": 0, "deleted": 0, "binary": 0},
    }
    record_mod.update(
        parent,
        record_path,
        record_mod.mark_prepared(mode="Initial", base=scenario["base"], inputs=inputs, prepare_seconds=0.1),
    )
    if not spec.get("crash_after_save"):
        outputs = record_mod.outputs_document(review_path=review, findings_path=candidates, document=document)
        seconds = {key: 0.1 for key in ("review_seconds", "save_seconds", "cleanup_seconds", "total_seconds")}
        record_mod.update(
            parent,
            record_path,
            record_mod.mark_success(outputs, finished_at=document["timing"]["finished_at"], seconds=seconds),
        )
# 成果を保存した後、最終 payload を出さずに終了する（runner が payload を持たない失敗の再現）
if spec.get("crash_after_save"):
    sys.exit(spec.get("exit_code", 3))
payload = {key: request[key] for key in ("run_id", "request_id", "agent_id", "role")}
payload.update(schema_version=1, repository=scenario["repository"], pr_number=scenario["number"],
               pr_head=parameters["pr_head"], reviewed_head=parameters["pr_head"],
               status="success", review_file=str(review), findings_file=str(candidates),
               active_findings=len(document["findings"]), cleanup="success", cleanup_details={},
               retained_paths=None, reason=None, reviewer=document["reviewer"],
               timing=document["timing"], save_seconds=0.1, cleanup_seconds=0.1, total_seconds=60.2)
if scenario.get("pinned"):
    payload["review_tools"] = {"commit": scenario["tool_commit"], "worktree": request["work_dir"]}
payload.update(spec.get("payload_overrides", {}))
emit({"event": "step_update", "step_update": {
    "conversation_id": conversation, "step_index": 1, "state": "DONE", "step_type": "agent_response",
    "text_delta": "review done"}})
emit({"event": "result", "result": {
    "conversation_id": conversation, "status": "SUCCESS", "response": json.dumps(payload, ensure_ascii=False),
    "num_turns": 1}})
# 成果と payload を出した後の非0終了（runner は payload を保持したまま response_failed を記録する）
sys.exit(spec.get("exit_code", 0))
"""


def add_agy_agent(env: Any, *, inspect_agents: list[str], fallback: list[str], after_run: bool = True) -> None:
    """雛形に agy の担当 gamma と after_run（attach-runner）を足し、inspect の割り当てを置き換える。

    実 agy adapter は agent.command をそのまま起動するので、偽レビュアーの実行ファイルを指定する。
    """
    scenario = env.root / f"scenario-{env.gh.head()[:12]}.json"
    command = json.dumps([sys.executable, "-c", AGY_REVIEWER_PROGRAM, str(scenario)])
    template = env.template.read_text(encoding="utf-8")
    template = template.replace(
        'agents = ["alpha", "beta"]',
        "agents = " + json.dumps(inspect_agents) + "\nfallback = " + json.dumps(fallback),
    )
    if after_run:
        launcher = (
            "import importlib.util, os, sys; from pathlib import Path; "
            f"os.environ['TMPDIR'] = {str(env.tmp_root)!r}; "
            f"spec = importlib.util.spec_from_file_location('hook_review_run', {str(REVIEW_RUN_SCRIPT)!r}); "
            "module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
            f"module.workspace.load_review_target().default_parent_root = lambda: Path({str(env.parent)!r}); "
            "raise SystemExit(module.main(sys.argv[1:]))"
        )
        after_cmd = [
            sys.executable,
            "-c",
            launcher,
            "attach-runner",
            "--result",
            "{result}",
            "--temp-root",
            str(env.tmp_root),
        ]
        template += f"\n[workflows.review]\nafter_run = {json.dumps([after_cmd])}\n"
    template += f'\n[agents.gamma]\nruntime = "agy"\ncommand = {command}\nmodel = "gamma-model"\n'
    env.template.write_text(template, encoding="utf-8")


def agy_reviewers(env: Any, behaviors: dict[str, Any], *, findings: int = 0) -> Any:
    """gamma の成果を agy の reviewer（runtime・provenance）と実行記録用情報に整えた偽レビュアー。"""
    base = env.reviewers(behaviors, findings=findings, runtimes={"gamma": "agy"})
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario.update(
        parent=str(env.parent),
        repo_root=str(REPO_ROOT),
        record_script=str(REVIEW_RUN_RECORD_SCRIPT),
        branch="feature/demo",
        base=env.base(),
    )
    reviewer = scenario["agents"]["gamma"]["document"]["reviewer"]
    reviewer["runtime"] = "agy"
    reviewer["provenance"]["agent_id"] = "gamma"
    reviewer["provenance"]["session_id"] = "fake-gamma"
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    return base


def agy_loader(base: Any, launches: list[str]) -> Any:
    from tools.agent_runner.adapters import load_adapter

    def loader(runtime: str) -> Any:
        launches.append(runtime)
        return load_adapter("agy") if runtime == "agy" else base

    return loader


def test_inspect_accepts_agy_fallback_when_observation_and_artifacts_match(loop: Any, env: Any) -> None:
    """一次担当の失敗後に成功した agy fallback は、実担当の観測と成果が一致したときだけ受け入れる。"""
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"}, findings=1)
    launches: list[str] = []

    reviewed = loop.review(
        run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root
    )

    assert sorted(item["agent"] for item in reviewed["accepted"]) == ["alpha", "gamma"], reviewed["rejected"]
    assert reviewed["rejected"] == []
    cycle = loop.load_cycles(run_dir)[-1]
    assert cycle.state == "planning"
    gamma = next(entry for entry in cycle.review.reviewers if entry.actual_agent == "gamma")
    assert gamma.verdict == "accepted" and not gamma.identity_rejected
    assert gamma.identity["model"] == "gamma-model" and gamma.identity["session_id"] == "fake-gamma"
    assert gamma.reviewer is not None and gamma.reviewer["provenance"]["session_id"] == "fake-gamma"
    # fallback の実担当は最後に成功した attempt。一次担当の失敗も記録に残る
    batch = read(Path(cycle.review.batch.result_file))
    gamma_result = next(item for item in batch["results"] if item["actual_agent"] == "gamma")
    assert [attempt["agent_id"] for attempt in gamma_result["attempts"]] == ["beta", "gamma"]


def test_identity_and_runner_failures_are_not_rerun_while_an_attempt_is_unconfirmed(
    loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_agy_agent(env, inspect_agents=["alpha", "beta", "gamma"], fallback=[])
    run_dir = started_cycle(loop, env)
    adapter = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"})
    scenario = read(adapter.scenario)
    scenario["agents"]["gamma"]["conversation_id"] = "wrong-session"
    adapter.scenario.write_text(json.dumps(scenario), encoding="utf-8")
    real = alpha_unconfirmed(loop.run_workflow)

    def with_timeout(*args: Any, **kwargs: Any) -> BatchResult:
        batch = real(*args, **kwargs)
        for result in batch.results:
            if result.requested_agent == "beta":
                result.state = result.attempts[-1].state = "timed_out"
                result.attempts[-1].exit_code = None
        return batch

    monkeypatch.setattr(loop, "run_workflow", with_timeout)
    launches: list[str] = []
    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(adapter, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (7, "resources")
    review = loop.load_cycles(run_dir)[-1].review
    entries = {entry.requested_agent: entry for entry in review.reviewers}
    assert entries["gamma"].identity_rejected
    assert entries["beta"].runner_state == "timed_out"
    assert review.rerun is None
    assert sorted(adapter.launched) == ["alpha", "beta"] and launches.count("agy") == 1


def test_agy_identity_failure_after_rerun_is_not_accepted(loop: Any, env: Any) -> None:
    add_agy_agent(env, inspect_agents=["alpha", "gamma"], fallback=[])
    run_dir = started_cycle(loop, env)
    adapter = agy_reviewers(env, {"alpha": "success", "gamma": "success"})
    scenario = read(adapter.scenario)
    scenario["agents"]["gamma"]["conversation_id"] = "wrong-session"
    adapter.scenario.write_text(json.dumps(scenario), encoding="utf-8")
    launches: list[str] = []
    loader = agy_loader(adapter, launches)

    pending = loop.review(run_dir, github=env.github, adapter_loader=loader, tmp_root=env.tmp_root)
    assert pending["next"][-3:] == ["review", "--run", str(run_dir)]
    assert pending["rerun"]["agents"] == ["gamma"]
    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=loader, tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert launches.count("agy") == 2
    cycle = loop.load_cycles(run_dir)[-1]
    assert cycle.state == "reviewing"
    assert next(entry for entry in cycle.review.reviewers if entry.requested_agent == "gamma").verdict == "rejected"


@pytest.mark.parametrize("defect", ["session_mismatch", "other_runtime_claim"])
def test_agy_identity_failure_stops_review_even_with_another_accepted_reviewer(
    loop: Any, env: Any, defect: str
) -> None:
    """runner が success でも、session の不一致や他 runtime の自己申告は受け入れず、工程全体を止める。"""
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"})
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    reviewer = scenario["agents"]["gamma"]["document"]["reviewer"]
    if defect == "session_mismatch":
        # 別の attempt の session を保存した成果（prepare の観測と停止後の identity が一致しない）
        reviewer["provenance"]["session_id"] = "another-attempt-session"
    else:
        # 他 runtime を名乗って必須照合を避けようとする成果
        reviewer["runtime"] = "pi"
        reviewer["provenance"]["session_id"] = "unknown"
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    candidates = Path(scenario["agents"]["gamma"]["findings_file"])

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert error.value.next_command is not None
    assert error.value.next_command[-4:-1] == ["finish", "--run", str(run_dir)]
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    gamma = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "gamma")
    assert gamma["verdict"] == "rejected" and gamma["identity_rejected"] is True
    alpha = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "alpha")
    assert alpha["verdict"] == "accepted"
    # 却下した agy の成果は書き換えずに残る（全件収集へ渡さない）
    saved = candidates.read_bytes()
    assert json.loads(saved)["reviewer"]["provenance"]["session_id"] == reviewer["provenance"]["session_id"]
    # 再呼び出しでも再実行せず、同じ停止を返す
    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (4, "review")
    assert launches.count("agy") == 1
    finished = loop.finish(run_dir, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    assert candidates.read_bytes() == saved


def test_agy_binding_rejection_before_shared_check_stops_review(loop: Any, env: Any) -> None:
    """共有照合の手前（payload と request の binding 不一致）の却下でも、agy は工程を止めて再実行しない。"""
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"})
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    # 成果 2 件は正常でも、返した payload の request_id だけが別 attempt の値（偶発的な取り違え）
    scenario["agents"]["gamma"]["payload_overrides"] = {"request_id": "another-attempt-request"}
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    gamma = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "gamma")
    assert gamma["verdict"] == "rejected" and gamma["identity_rejected"] is True
    alpha = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "alpha")
    assert alpha["verdict"] == "accepted"
    # 再実行の対象にせず、他の成功レビューがあっても計画へ進まない
    assert cycle["review"].get("rerun") is None
    assert launches.count("agy") == 1
    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (4, "review")
    assert launches.count("agy") == 1


def test_agy_nonzero_exit_after_save_stops_review_even_with_another_accepted_reviewer(loop: Any, env: Any) -> None:
    """成果保存後に非0終了した agy は、payload が残っていても未照合として工程を止める。

    runner は成果保存後の非0終了を response_failed としつつ payload を保持しうる。停止が確認できており
    別のレビュアーが成功していても、未照合の agy 成果を残したまま計画へ進めない。
    """
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"})
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario["agents"]["gamma"]["exit_code"] = 3
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    candidates = Path(scenario["agents"]["gamma"]["findings_file"])

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    gamma = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "gamma")
    assert gamma["verdict"] == "rejected" and gamma["identity_rejected"] is True
    alpha = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "alpha")
    assert alpha["verdict"] == "accepted"
    # この経路の前提: runner は停止を確認し、payload を保持したまま非0終了を記録している
    batch = read(Path(cycle["review"]["batch"]["result_file"]))
    gamma_result = next(item for item in batch["results"] if item["actual_agent"] == "gamma")
    attempt = gamma_result["attempts"][-1]
    assert attempt["stop_confirmed"] is True
    assert attempt["exit_code"] != 0 and attempt["payload"] is not None
    # 再実行の対象にせず、再呼び出しでも同じ停止を返す。却下・停止で成果は書き換えない
    assert cycle["review"].get("rerun") is None
    saved = candidates.read_bytes()
    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (4, "review")
    assert launches.count("agy") == 1
    assert candidates.read_bytes() == saved
    finished = loop.finish(run_dir, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    assert candidates.read_bytes() == saved


def test_failed_agy_artifacts_stop_review_even_when_fallback_succeeds(loop: Any, env: Any) -> None:
    """fallback が成功しても、先行する失敗 agy が成果を残したら工程を止める（全件収集へ渡さない）。

    runner 全体と fallback が success で、実担当の runtime が agy でないため先行 agy attempt の成果が
    照合をすり抜ける残存経路の再現。却下した成果は書き換えず、再呼び出しでも再実行しない。
    """
    add_agy_agent(env, inspect_agents=["gamma"], fallback=["alpha"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"gamma": "success", "alpha": "success"}, findings=1)
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario["agents"]["gamma"]["exit_code"] = 3
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    candidates = Path(scenario["agents"]["gamma"]["findings_file"])
    review = Path(scenario["agents"]["gamma"]["review_file"])

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert error.value.next_command is not None
    cycle = read(run_dir / "cycle-1.json")
    # 未照合の成果を残したまま planning へ進まない
    assert cycle["state"] == "reviewing"
    entry = cycle["review"]["reviewers"][0]
    assert entry["requested_agent"] == "gamma" and entry["actual_agent"] == "alpha"
    assert entry["verdict"] == "rejected" and entry["identity_rejected"] is True
    assert entry["reason"]
    # fallback の成功と先行 agy の失敗（成果保存後の非0終了）が記録されている
    batch = read(Path(cycle["review"]["batch"]["result_file"]))
    result = batch["results"][0]
    assert result["state"] == "success"
    assert [attempt["agent_id"] for attempt in result["attempts"]] == ["gamma", "alpha"]
    assert result["attempts"][0]["exit_code"] != 0 and result["attempts"][0]["payload"] is not None
    # 却下した成果は書き換えず、再実行の対象にせず、再呼び出しでも同じ停止を返す
    saved = candidates.read_bytes(), review.read_bytes()
    assert cycle["review"].get("rerun") is None
    # 受け付けたレビュアーがいなくても、照合の失敗の停止は review に返させる（全員の失敗の理由の finish を案内しない）
    assert loop.status(run_dir=run_dir)["next"][-3:] == ["review", "--run", str(run_dir)]
    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (4, "review")
    assert again.value.next_command == error.value.next_command
    assert launches.count("agy") == 1
    assert (candidates.read_bytes(), review.read_bytes()) == saved
    finished = loop.finish(run_dir, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    assert (candidates.read_bytes(), review.read_bytes()) == saved


def test_agy_failure_without_artifacts_still_falls_back(loop: Any, env: Any) -> None:
    """成果を残さず失敗した一次 agy からは、対応 runtime への正常な fallback を引き続き受け入れる。"""
    add_agy_agent(env, inspect_agents=["gamma"], fallback=["alpha"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    # gamma は成果を保存する前に失敗する（偽 agy レビュアーは behavior が success でないと保存せず終了する）
    base = agy_reviewers(env, {"gamma": "crash", "alpha": "success"}, findings=1)
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    launches: list[str] = []

    reviewed = loop.review(
        run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root
    )

    assert [item["agent"] for item in reviewed["accepted"]] == ["alpha"]
    cycle = loop.load_cycles(run_dir)[-1]
    assert cycle.state == "planning"
    entry = cycle.review.reviewers[0]
    assert entry.actual_agent == "alpha" and entry.verdict == "accepted" and not entry.identity_rejected
    # 先行 agy の失敗は記録されるが、成果は残っていない
    batch = read(Path(cycle.review.batch.result_file))
    result = batch["results"][0]
    assert [attempt["agent_id"] for attempt in result["attempts"]] == ["gamma", "alpha"]
    assert result["attempts"][0]["state"] != "success"
    assert not Path(scenario["agents"]["gamma"]["findings_file"]).exists()


def test_failed_agy_artifacts_without_payload_stop_review(loop: Any, env: Any) -> None:
    """成果を保存した後に payload を出さず終了した agy も、fallback 成功なら未照合成果で工程を止める。

    payload の欠落だけを根拠に成果なしと扱わないことの再現。却下した成果は書き換えず、再実行しない。
    """
    add_agy_agent(env, inspect_agents=["gamma"], fallback=["alpha"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"gamma": "success", "alpha": "success"}, findings=1)
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario["agents"]["gamma"]["crash_after_save"] = True
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    candidates = Path(scenario["agents"]["gamma"]["findings_file"])
    review = Path(scenario["agents"]["gamma"]["review_file"])

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert error.value.next_command is not None
    cycle = read(run_dir / "cycle-1.json")
    # 未照合の成果を残したまま planning へ進まない
    assert cycle["state"] == "reviewing"
    entry = cycle["review"]["reviewers"][0]
    assert entry["requested_agent"] == "gamma" and entry["actual_agent"] == "alpha"
    assert entry["verdict"] == "rejected" and entry["identity_rejected"] is True
    assert entry["reason"]
    batch = read(Path(cycle["review"]["batch"]["result_file"]))
    result = batch["results"][0]
    assert result["state"] == "success"
    assert [attempt["agent_id"] for attempt in result["attempts"]] == ["gamma", "alpha"]
    # 先行 agy は成果を保存したが payload を出さずに終了している
    assert result["attempts"][0]["payload"] is None
    assert result["attempts"][0]["exit_code"] != 0
    # 却下した成果は書き換えず、再実行の対象にせず、再呼び出しでも同じ停止を返す
    saved = candidates.read_bytes(), review.read_bytes()
    assert cycle["review"].get("rerun") is None
    with pytest.raises(loop.LoopError) as again:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (again.value.code, again.value.stage) == (4, "review")
    assert launches.count("agy") == 1
    assert (candidates.read_bytes(), review.read_bytes()) == saved
    finished = loop.finish(run_dir, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    assert (candidates.read_bytes(), review.read_bytes()) == saved


def test_failed_agy_artifacts_stop_review_when_fallback_also_fails(loop: Any, env: Any) -> None:
    """agy が成果を残して失敗し fallback も失敗しても、別レビュアーの成功で planning へ進めない。

    runner 段階の失敗の早期 return で残存検査をすり抜ける経路の再現。止める理由は先行 agy の未照合成果。
    """
    add_agy_agent(env, inspect_agents=["gamma", "beta"], fallback=["alpha"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"gamma": "success", "alpha": "crash", "beta": "success"}, findings=1)
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario["agents"]["gamma"]["exit_code"] = 3
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    candidates = Path(scenario["agents"]["gamma"]["findings_file"])
    review = Path(scenario["agents"]["gamma"]["review_file"])

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert error.value.next_command is not None
    cycle = read(run_dir / "cycle-1.json")
    assert cycle["state"] == "reviewing"
    gamma = next(item for item in cycle["review"]["reviewers"] if item["requested_agent"] == "gamma")
    assert gamma["verdict"] == "rejected" and gamma["identity_rejected"] is True
    assert gamma["reason"]
    # 別レビュアーは成功しているが、gamma の未照合成果があるので planning へ進まない
    beta = next(item for item in cycle["review"]["reviewers"] if item["requested_agent"] == "beta")
    assert beta["verdict"] == "accepted"
    batch = read(Path(cycle["review"]["batch"]["result_file"]))
    gamma_result = next(item for item in batch["results"] if item["requested_agent"] == "gamma")
    assert gamma_result["state"] != "success"
    assert [attempt["agent_id"] for attempt in gamma_result["attempts"]] == ["gamma", "alpha"]
    # 却下した成果は書き換えず、再実行しない
    saved = candidates.read_bytes(), review.read_bytes()
    assert cycle["review"].get("rerun") is None
    assert (candidates.read_bytes(), review.read_bytes()) == saved
    finished = loop.finish(run_dir, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    assert (candidates.read_bytes(), review.read_bytes()) == saved


def test_agy_unknown_session_observation_is_not_accepted(loop: Any, env: Any) -> None:
    """unknown が観測・停止後 identity・保存成果で一致していても、必須識別値として受け入れない。"""
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"])
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"})
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    spec = scenario["agents"]["gamma"]
    spec["conversation_id"] = "unknown"
    spec["document"]["reviewer"]["provenance"]["session_id"] = "unknown"
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    cycle = read(run_dir / "cycle-1.json")
    gamma = next(item for item in cycle["review"]["reviewers"] if item["actual_agent"] == "gamma")
    assert gamma["verdict"] == "rejected" and gamma["identity_rejected"] is True


def agy_reuse_pair(
    env: Any,
    head: str,
    *,
    model: str = "gamma-model",
    run_id: str = "run-reuse",
    request_id: str = "request-reuse",
    session_id: str = "conv-gamma",
) -> tuple[Path, Path, dict[str, Any]]:
    """現在の HEAD の agy 成果 2 件を置く。run record はまだ無い。"""
    review, candidates = env.place_review(head, model, runtime="agy")
    document = read(candidates)
    document["reviewer"]["runtime"] = "agy"
    document["reviewer"]["provenance"].update(
        agent_id="gamma", role="inspect", session_id=session_id, run_id=run_id, request_id=request_id
    )
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return review, candidates, document


def agy_run_record(
    loop: Any,
    env: Any,
    head: str,
    document: dict[str, Any],
    review: Path,
    candidates: Path,
    *,
    model: str = "gamma-model",
    suffix: str = "abcd1234",
) -> Path:
    """同じ成果を指す実行記録を作る（complete の status=success、runner 欄はまだ無い）。"""
    record_mod = loop.review_entry.record
    target = {"repository": "usaturn/maatlog-poc", "number": 900, "head_ref": "feature/demo", "head_sha": head}
    reviewer = {key: document["reviewer"][key] for key in ("model", "runtime", "provenance")}
    started_at = "2026-10-08T15:00:00Z"
    relative = record_mod.record_relative(target, started_at, model, suffix)
    path = record_mod.safe_record_path(env.parent, relative, "usaturn/maatlog-poc")
    record_mod.create(
        env.parent,
        path,
        record_mod.started_document(
            target=target, review_kind="pr_head", reviewed_head=head, reviewer=reviewer, started_at=started_at
        ),
    )
    inputs: dict[str, Any] = {
        "request": None,
        "previous_review": None,
        "records": {"sha256": "0" * 64, "decisions": {}},
        "diff": {"files": 0, "added": 0, "deleted": 0, "binary": 0},
    }
    record_mod.update(
        env.parent,
        path,
        record_mod.mark_prepared(mode="Initial", base=env.base(), inputs=inputs, prepare_seconds=0.1),
    )
    outputs = record_mod.outputs_document(review_path=review, findings_path=candidates, document=document)
    seconds = {key: 0.1 for key in ("review_seconds", "save_seconds", "cleanup_seconds", "total_seconds")}
    record_mod.update(
        env.parent, path, record_mod.mark_success(outputs, finished_at="2026-10-08T15:01:00Z", seconds=seconds)
    )
    return path


def test_reuse_of_saved_agy_artifacts_requires_matching_runner_observation(loop: Any, env: Any) -> None:
    """保存済みの未照合 agy 成果は再利用せず工程を止める。status=success だけでは不足。runner 欄の一致で進む。"""
    add_agy_agent(env, inspect_agents=["alpha"], fallback=["gamma"])
    head = env.gh.head()
    pr = loop.PrRef(
        repository="usaturn/maatlog-poc", number=900, url="https://github.com/usaturn/maatlog-poc/pull/900"
    )
    review, candidates, document = agy_reuse_pair(env, head)
    before = candidates.read_bytes(), review.read_bytes()
    config = review_config(env)

    # 対応する実行記録が無い：再利用リストから省くだけでなく止まる
    with pytest.raises(loop.LoopError) as missing:
        loop.find_reusable(env.review_dir, pr, head, config=config)
    assert missing.value.code == 4 and missing.value.reason

    # complete の status=success だけでは受け入れない（runner の観測が無い）
    record_path = agy_run_record(loop, env, head, document, review, candidates)
    with pytest.raises(loop.LoopError) as unobserved:
        loop.find_reusable(env.review_dir, pr, head, config=config)
    assert unobserved.value.code == 4

    # 同じ attempt の停止確認済み成功と model/session の一致で再利用できる
    record_mod = loop.review_entry.record
    attempt = Attempt(
        agent_id="gamma",
        state="success",
        identity=Identity(model="gamma-model", session_id="conv-gamma"),
        exit_code=0,
        elapsed_seconds=1.0,
        stop_confirmed=True,
    )

    def attach(document_value: dict[str, Any]) -> dict[str, Any]:
        document_value["runner"] = record_mod.runner_block(attempt)
        return document_value

    record_mod.update(env.parent, record_path, attach)
    reused = loop.find_reusable(env.review_dir, pr, head, config=config)
    assert [Path(item.review_file) for item in reused] == [review]
    assert reused[0].runtime == "agy"
    # 既存成果は改変・削除しない
    assert (candidates.read_bytes(), review.read_bytes()) == before

    # runner 観測が一致しても、保存 reviewer.runtime が実担当の設定 runtime と違えば再利用しない
    document["reviewer"]["runtime"] = "pi"
    candidates.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

    def claim_pi(document_value: dict[str, Any]) -> dict[str, Any]:
        document_value["reviewer"]["runtime"] = "pi"
        document_value["outputs"] = record_mod.outputs_document(
            review_path=review, findings_path=candidates, document=document
        )
        return document_value

    record_mod.update(env.parent, record_path, claim_pi)
    with pytest.raises(loop.LoopError) as runtime_mismatch:
        loop.find_reusable(env.review_dir, pr, head, config=config)
    assert runtime_mismatch.value.code == 4


def test_replace_unobserved_after_interruption(loop: Any, env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """保存後の中断から、元の証拠を保全して通常の後処理で照合した新しい対だけを受け付ける。"""
    commit_pinned_skill(env)
    add_agy_agent(env, inspect_agents=["gamma"], fallback=[])
    first = Path(env.start(pinned=True, issue_number=1604)["run_dir"])
    loop.cycle_begin(first, github=env.github)
    original = loop.run_workflow

    def interrupt(*args: Any, **kwargs: Any) -> Never:
        batch = original(*args, **kwargs)
        assert loop._stopped(batch)
        raise KeyboardInterrupt

    base = agy_reviewers(env, {"gamma": "success"}, findings=1)
    with monkeypatch.context() as patch:
        patch.setattr(loop, "run_workflow", interrupt)
        with pytest.raises(KeyboardInterrupt):
            loop.review(first, github=env.github, adapter_loader=agy_loader(base, []), tmp_root=env.tmp_root)
    record = next((env.review_dir / "runs").glob("*.json"))
    before = record.read_bytes()
    outputs = read(record)["outputs"]
    paths = [env.review_dir / outputs[key] for key in ("review_file", "findings_file")]
    originals = {path: path.read_bytes() for path in paths}
    loop.recover(first, operator_confirmed_stopped="全担当と取りまとめの終了を確認")
    run_dir = Path(env.start(pinned=True, issue_number=1604, launch_from=first)["run_dir"])
    with pytest.raises(loop.LoopError) as refused:
        loop.cycle_begin(run_dir, github=env.github)
    assert refused.value.stage == "reuse"

    loop.cycle_begin(run_dir, github=env.github, replace_unobserved="中断した全担当の停止と所有を確認。\n残り2回")
    base = agy_reviewers(env, {"gamma": "success"})
    loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, []), tmp_root=env.tmp_root)

    cycle = loop.load_cycles(run_dir)[-1]
    assert cycle.state == "planning"
    assert record.read_bytes() == before
    for path, content in originals.items():
        assert Path(cycle.review.replacement_copies[str(path)]["path"]).read_bytes() == content
        assert path.read_bytes() != content
    (accepted,) = cycle.review.reviewers
    assert accepted.verdict == "accepted"
    assert accepted.findings_sha256 == loop.sha256_file(paths[1])
    # 一次担当の代わりに別の担当が同名の成果を保存しても、取り直しとは認めない。
    accepted.actual_agent = "another"
    with pytest.raises(loop.LoopError):
        loop._validate_planning_sources(run_dir, loop.load_run(run_dir), cycle)


def test_replacement_does_not_mask_other_sources(loop: Any, env: Any) -> None:
    """取り直せる対があっても、別の HEAD に残った未照合の成果を見逃さない。"""
    agy_reuse_pair(env, env.gh.head(), model="old-model")
    head = env.push("next")
    add_agy_agent(env, inspect_agents=["gamma"], fallback=[])
    review, candidates, document = agy_reuse_pair(env, head)
    agy_run_record(loop, env, head, document, review, candidates)
    run_dir = Path(env.start(pinned=True)["run_dir"])
    with pytest.raises(loop.LoopError) as refused:
        loop.cycle_begin(run_dir, github=env.github, replace_unobserved="停止と所有を確認")
    assert refused.value.stage == "reuse"
    assert not loop.load_cycles(run_dir)


def test_cycle_begin_stops_on_unverified_saved_agy_artifacts(loop: Any, env: Any) -> None:
    """サイクル開始の再利用入口でも、未照合の agy 成果は後続計画へ進めず停止理由を返す。"""
    add_agy_agent(env, inspect_agents=["alpha"], fallback=["gamma"])
    head = env.gh.head()
    review, candidates, _ = agy_reuse_pair(env, head)
    before = candidates.read_bytes(), review.read_bytes()
    run_dir = Path(env.start()["run_dir"])

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_begin(run_dir, github=env.github)

    assert (error.value.code, error.value.stage) == (4, "reuse")
    assert error.value.next_command is not None
    assert error.value.next_command[-4:-1] == ["finish", "--run", str(run_dir)]
    assert not (run_dir / "cycle-1.json").exists()
    assert (candidates.read_bytes(), review.read_bytes()) == before
    finished = loop.finish(run_dir, abort="external: agy の保存済み成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"


def test_fresh_review_cycle_begin_still_checks_saved_agy_artifacts(loop: Any, env: Any) -> None:
    """fresh_review（再利用しない）でも、未照合の保存済み agy 成果は検出して止める。一致時は新規レビューで進む。"""
    add_agy_agent(env, inspect_agents=["alpha"], fallback=["gamma"])
    head = env.gh.head()
    review, candidates, document = agy_reuse_pair(env, head)
    run_dir = Path(env.start(fresh_review=True)["run_dir"])

    with pytest.raises(loop.LoopError) as error:
        loop.cycle_begin(run_dir, github=env.github)

    assert (error.value.code, error.value.stage) == (4, "reuse")
    assert not (run_dir / "cycle-1.json").exists()

    # runner 観測が一致したら止まらない。ただし fresh_review は再利用せず新規レビューにする
    record_path = agy_run_record(loop, env, head, document, review, candidates)
    record_mod = loop.review_entry.record
    attempt = Attempt(
        agent_id="gamma",
        state="success",
        identity=Identity(model="gamma-model", session_id="conv-gamma"),
        exit_code=0,
        elapsed_seconds=1.0,
        stop_confirmed=True,
    )

    def attach(document_value: dict[str, Any]) -> dict[str, Any]:
        document_value["runner"] = record_mod.runner_block(attempt)
        return document_value

    record_mod.update(env.parent, record_path, attach)
    begun = loop.cycle_begin(run_dir, github=env.github)
    assert begun["review"]["mode"] == "run"
    assert begun["review"]["reused"] == []


def _target_gh(env: Any) -> Any:
    def runner(argv: Any) -> subprocess.CompletedProcess[str]:
        args = list(argv)
        if args[:2] == ["gh", "api"] and "repos/usaturn/maatlog-poc/pulls/900" in args:
            payload = {
                "number": 900,
                "html_url": "https://github.com/usaturn/maatlog-poc/pull/900",
                "state": "open",
                "head": {"ref": "feature/demo", "sha": env.gh.head(), "repo": {"full_name": "usaturn/maatlog-poc"}},
                "base": {
                    "ref": "main",
                    "repo": {"full_name": "usaturn/maatlog-poc", "clone_url": str(env.remote)},
                },
            }
            return subprocess.CompletedProcess(args, 0, "HTTP/2 200\n\n" + json.dumps(payload), "")
        return subprocess.CompletedProcess(args, 1, "", f"unsupported: {args}")

    return runner


def _attach_runner(loop: Any, env: Any, record_path: Path, attempt: Attempt) -> None:
    record_mod = loop.review_entry.record

    def attach(document_value: dict[str, Any]) -> dict[str, Any]:
        document_value["runner"] = record_mod.runner_block(attempt)
        return document_value

    record_mod.update(env.parent, record_path, attach)


def test_old_head_unverified_agy_artifact_stops_later_head_run_and_for_planning(loop: Any, env: Any) -> None:
    """旧 HEAD の未照合 agy 成果は、HEAD 更新後の agy 無し新規 run と通常 --for-planning 入口の両方を止める。

    受入済み旧 HEAD 成果の JSON と後続 HEAD で上書きされた同モデル Markdown の組（pi→agy・agy→pi を含む）は、
    各ファイルの対応記録とランタイムで照合して通す。
    """
    target_mod = loop.review_entry.workspace.load_review_target()
    target_gh = _target_gh(env)
    original_template = env.template.read_text(encoding="utf-8")

    def accept_saved_agy_pair(
        head: str, *, model: str = "gamma-model", run_id: str, request_id: str, session_id: str, suffix: str
    ) -> Path:
        review, candidates, document = agy_reuse_pair(
            env, head, model=model, run_id=run_id, request_id=request_id, session_id=session_id
        )
        rec_path = agy_run_record(loop, env, head, document, review, candidates, model=model, suffix=suffix)
        attempt = Attempt(
            agent_id="gamma",
            state="success",
            identity=Identity(model=model, session_id=session_id),
            exit_code=0,
            elapsed_seconds=1.0,
            stop_confirmed=True,
        )
        _attach_runner(loop, env, rec_path, attempt)
        return candidates

    # 対照: 同モデル名の pi→agy / agy→pi 切替と、agy 同士の Markdown 上書きは双方とも通る
    head_pi = env.gh.head()
    env.place_review(head_pi, "gamma-model", runtime="pi")
    accept_saved_agy_pair(
        head_pi,
        model="alpha-model",
        run_id="run-alpha-agy",
        request_id="req-alpha-agy",
        session_id="conv-alpha-agy",
        suffix="alp00001",
    )
    head_old = env.push("accepted agy switch from pi")
    env.place_review(head_old, "alpha-model", runtime="pi")
    old_candidates = accept_saved_agy_pair(
        head_old, run_id="run-old", request_id="req-old", session_id="conv-old", suffix="old00001"
    )
    head_ok = env.push("accepted agy update")
    accept_saved_agy_pair(head_ok, run_id="run-ok", request_id="req-ok", session_id="conv-ok", suffix="ok000002")
    assert (
        Path(
            target_mod.find_review_directory("#900", parent_root=env.parent, for_planning=True, runner=target_gh)[
                "review_dir"
            ]
        )
        == env.review_dir
    )
    assert (
        Path(
            target_mod.find_review_directory(
                str(env.review_dir), parent_root=env.parent, for_planning=True, runner=target_gh
            )["review_dir"]
        )
        == env.review_dir
    )

    # HEAD A: agy が成果保存後に payload 無しで異常終了 → abort で停止
    env.push("head a agy crash after save")
    add_agy_agent(env, inspect_agents=["gamma"], fallback=["alpha"])
    run_a = Path(env.start()["run_dir"])
    loop.cycle_begin(run_a, github=env.github)
    base = agy_reviewers(env, {"gamma": "success", "alpha": "success"}, findings=1)
    scenario = json.loads(base.scenario.read_text(encoding="utf-8"))
    scenario["agents"]["gamma"]["crash_after_save"] = True
    base.scenario.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    launches: list[str] = []
    head_a_candidates = Path(scenario["agents"]["gamma"]["findings_file"])
    head_a_review = Path(scenario["agents"]["gamma"]["review_file"])

    with pytest.raises(loop.LoopError) as first_error:
        loop.review(run_a, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)
    assert (first_error.value.code, first_error.value.stage) == (4, "review")
    finished = loop.finish(run_a, abort="external: agy レビュアーの成果を照合できない")
    assert finished["result"]["outcome"] == "stopped"
    saved_bytes = {
        "old": old_candidates.read_bytes(),
        "a_json": head_a_candidates.read_bytes(),
        "a_md": head_a_review.read_bytes(),
    }

    # HEAD B: agy を含まない通常構成（alpha, beta）の新しい run と通常の --for-planning 入口
    env.push("head b non-agy run")
    env.template.write_text(original_template, encoding="utf-8")
    run_b = Path(env.start()["run_dir"])

    with pytest.raises(loop.LoopError) as blocked:
        loop.cycle_begin(run_b, github=env.github)
    assert (blocked.value.code, blocked.value.stage) == (4, "reuse")
    assert not (run_b / "cycle-1.json").exists()

    for argument in ("#900", "https://github.com/usaturn/maatlog-poc/pull/900", str(env.review_dir)):
        with pytest.raises(target_mod.TargetError) as planning_error:
            target_mod.find_review_directory(argument, parent_root=env.parent, for_planning=True, runner=target_gh)
        assert planning_error.value.code == target_mod.EXIT_PATH

    # for_planning=False までは拡大しない
    non_planning = target_mod.find_review_directory(
        "#900", parent_root=env.parent, for_planning=False, runner=target_gh
    )
    assert Path(non_planning["review_dir"]) == env.review_dir
    # 保存済み成果バイト不変
    assert old_candidates.read_bytes() == saved_bytes["old"]
    assert head_a_candidates.read_bytes() == saved_bytes["a_json"]
    assert head_a_review.read_bytes() == saved_bytes["a_md"]


def test_review_stops_before_planning_when_agy_run_record_lacks_runner_observation(loop: Any, env: Any) -> None:
    """after_run の未実行等で現在サイクルの agy 実行記録に runner 観測が無ければ planning へ進めない。"""
    add_agy_agent(env, inspect_agents=["alpha", "beta"], fallback=["gamma"], after_run=False)
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    base = agy_reviewers(env, {"alpha": "success", "beta": "crash", "gamma": "success"}, findings=1)
    launches: list[str] = []

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=agy_loader(base, launches), tmp_root=env.tmp_root)

    assert (error.value.code, error.value.stage) == (4, "review")
    assert read(run_dir / "cycle-1.json")["state"] == "reviewing"


def test_incomplete_agy_run_rejects_unknown_or_headerless_markdown_only(loop: Any, env: Any) -> None:
    """outputs: null の未完了 agy 記録がある場合、unknown/ヘッダ欠落の Markdown 単独成果も通過させない。"""
    target_mod = loop.review_entry.workspace.load_review_target()
    record_mod = loop.review_entry.record
    findings_mod = loop.findings
    target_gh = _target_gh(env)
    head = env.gh.head()
    target = {"repository": "usaturn/maatlog-poc", "number": 900, "head_ref": "feature/demo", "head_sha": head}
    started_at = "2026-10-08T15:00:00Z"
    # 実行記録は観測したモデル名、保存名は review_target.validate_model_name で正規化する。
    model = "vendor/model"
    saved_model = "vendor-model"
    relative = record_mod.record_relative(target, started_at, saved_model, "inc00001")
    rec_path = record_mod.safe_record_path(env.parent, relative, "usaturn/maatlog-poc")
    reviewer: dict[str, Any] = {
        "model": model,
        "runtime": "agy",
        "provenance": {
            "run_id": "run-inc",
            "request_id": "req-inc",
            "agent_id": "gamma",
            "role": "inspect",
            "provider": "unknown",
            "effort": "unknown",
            "session_id": "conv-inc",
            "cli_version": "unknown",
            "skills": [{"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64}],
        },
    }
    record_mod.create(
        env.parent,
        rec_path,
        record_mod.started_document(
            target=target, review_kind="pr_head", reviewed_head=head, reviewer=reviewer, started_at=started_at
        ),
    )
    assert findings_mod.validate_document(read(rec_path))["outputs"] is None

    env.review_dir.mkdir(parents=True, exist_ok=True)
    review_md = env.review_dir / f"{saved_model}.md"
    for content in (
        (
            f"- 対象: PR #900 / head {head[:12]} / 2026-10-08\n"
            f"- レビュアー: {model}（ランタイム: unknown）\n\n"
            "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
            f"| 2026-10-08T15:00:00Z | `{head[:12]}` | Initial |\n\n"
            "## Summary\n\nテスト\n"
        ),
        (
            "## Review history\n\n| Reviewed at (UTC) | HEAD | Mode |\n|---|---|---|\n"
            f"| 2026-10-08T15:00:00Z | `{head[:12]}` | Initial |\n\n"
            "## High\n\n### H-1: ヘッダ欠落の指摘\n"
        ),
    ):
        review_md.write_text(content, encoding="utf-8")
        before = review_md.read_bytes()
        run_dir = Path(env.start()["run_dir"])
        with pytest.raises(loop.LoopError) as blocked:
            loop.cycle_begin(run_dir, github=env.github)
        assert (blocked.value.code, blocked.value.stage) == (4, "reuse")
        with pytest.raises(target_mod.TargetError) as planning_error:
            target_mod.find_review_directory("#900", parent_root=env.parent, for_planning=True, runner=target_gh)
        assert planning_error.value.code == target_mod.EXIT_PATH
        assert review_md.read_bytes() == before
        loop.finish(run_dir, abort="external: agy の保存済み成果を照合できない")


def test_incomplete_agy_run_attributes_unknown_findings_by_the_runner_name(loop: Any, env: Any) -> None:
    """outputs: null の未完了 agy 記録がある場合、runner 形式の保存名でも runtime=unknown 候補一覧を止める。"""
    record_mod = loop.review_entry.record
    findings_mod = loop.findings
    head = env.gh.head()
    target = {"repository": "usaturn/maatlog-poc", "number": 900, "head_ref": "feature/demo", "head_sha": head}
    started_at = "2026-10-08T15:00:00Z"
    model = "vendor/model"
    saved_model = "vendor-model"
    relative = record_mod.record_relative(target, started_at, saved_model, "inc00002")
    rec_path = record_mod.safe_record_path(env.parent, relative, "usaturn/maatlog-poc")
    reviewer: dict[str, Any] = {
        "model": model,
        "runtime": "agy",
        "provenance": {
            "run_id": "run-inc-runner",
            "request_id": "req-inc-runner",
            "agent_id": "gamma",
            "role": "inspect",
            "provider": "unknown",
            "effort": "unknown",
            "session_id": "conv-inc-runner",
            "cli_version": "unknown",
            "skills": [{"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64}],
        },
    }
    record_mod.create(
        env.parent,
        rec_path,
        record_mod.started_document(
            target=target, review_kind="commit", reviewed_head=head, reviewer=reviewer, started_at=started_at
        ),
    )
    assert findings_mod.validate_document(read(rec_path))["outputs"] is None

    findings_dir = env.review_dir / "findings"
    findings_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{saved_model}--gamma--commit-{head}"
    candidates_path = findings_dir / f"{stem}-{head[:12]}.json"
    v1_candidates: dict[str, Any] = {
        "schema": findings_mod.SCHEMA_ID,
        "kind": "candidates",
        "source": "reviewer",
        "pr": {"repository": "usaturn/maatlog-poc", "number": 900},
        "reviewed_head": head,
        "base": env.base(),
        "reviewer": {"model": model, "runtime": "unknown", "review_file": f"{stem}.md"},
        "skill": {"path": ".agents/skills/pr-review/SKILL.md", "sha256": "0" * 64},
        "timing": {"started_at": "2026-10-08T15:00:00Z", "finished_at": "2026-10-08T15:01:00Z", "seconds": 60},
        "coverage": {"read": ["PR 全体の差分"], "checks": [], "declined": []},
        "findings": [],
        "unverified_candidates": [],
    }
    findings_mod.validate_document(v1_candidates)
    candidates_path.write_text(json.dumps(v1_candidates, ensure_ascii=False), encoding="utf-8")
    before = candidates_path.read_bytes()

    run_dir = Path(env.start()["run_dir"])
    with pytest.raises(loop.LoopError) as blocked:
        loop.cycle_begin(run_dir, github=env.github)
    assert (blocked.value.code, blocked.value.stage) == (4, "reuse")
    assert candidates_path.read_bytes() == before


# --- base の取り込み（--base-merge） -------------------------------------------------------------------------------


def test_base_merge_run_reviews_merge_head_without_reuse_and_passes_base_merge(loop: Any, env: Any) -> None:
    """base_merge のある run の 1 サイクル目は、同じ HEAD の成果があっても再利用せず、依頼文に base_merge を届ける。"""
    merge = env.merge_base_into_feature()
    env.place_review(merge, "alpha")
    started = env.start(base_merge=merge)
    run_dir = Path(started["run_dir"])

    begun = loop.cycle_begin(run_dir, github=env.github)
    assert begun["review"]["mode"] == "run"
    loop.review(run_dir, github=env.github, adapter_loader=env.reviewers({"alpha": "success"}), tmp_root=env.tmp_root)

    parameters = read(env.root / "copies" / "alpha.parameters.json")
    assert parameters["base_merge"]["commit"] == merge
    assert len(parameters["base_merge"]["parents"]) == 2


def test_review_refuses_a_run_started_with_the_retired_config(loop: Any, env: Any, tmp_path: Path) -> None:
    """options.config にパスを持つ旧 run は、廃止した個人設定を黙って外したまま続けず拒否する。"""
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    saved = read(run_dir / "run.json")
    saved["options"]["config"] = str(tmp_path / "retired-personal.toml")
    (run_dir / "run.json").write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    adapter = env.reviewers({"alpha": "success", "beta": "success"})

    with pytest.raises(loop.LoopError) as error:
        loop.review(run_dir, github=env.github, adapter_loader=adapter, tmp_root=env.tmp_root)

    assert error.value.stage == "config"
    assert adapter.launched == []


def configure_holding_hook(env: Any, session: Path, reason: str) -> None:
    program = f"""
import json, sys
session = {str(session)!r}
print(json.dumps({{
    "schema_version": 1, "status": "success", "result_file": sys.argv[1],
    "retained": [{{
        "run_record": {str(session.parent / "run.json")!r}, "session_dir": session,
        "state_file": session + "/session.json",
        "reason": {reason!r},
    }}],
    "retired": [],
}}, ensure_ascii=False))
"""
    with env.template.open("a") as stream:
        stream.write(
            "\n[workflows.review]\nafter_run = " + json.dumps([[sys.executable, "-c", program, "{result}"]]) + "\n"
        )


def test_review_and_finish_report_sessions_retained_by_after_run(loop: Any, env: Any, tmp_path: Path) -> None:
    session = str(tmp_path / "pr-review-972-10111dff")
    configure_holding_hook(env, Path(session), "レビューのバックアップに未確認のファイルがある")
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)
    reviewed = loop.review(
        run_dir,
        github=env.github,
        adapter_loader=env.reviewers({"alpha": "success", "beta": "failed"}),
        tmp_root=env.tmp_root,
    )
    assert session in reviewed["retained"]
    detail = next(item for item in reviewed["retained_details"] if item["path"] == session)
    assert detail["source"] == "after_run"
    assert detail["reason"]

    finished = loop.finish(run_dir, abort="external: 保持の報告の確認")
    assert session in finished["retained"]
    assert detail in finished["retained_details"]


def test_recover_reports_hook_holdings_after_interruption(
    loop: Any, env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = tmp_path / "held-review-session"
    session.mkdir()
    reason = f"未保存のレビュー下書き: {session / 'review.md'}"
    configure_holding_hook(env, session, reason)
    run_dir = Path(env.start()["run_dir"])
    loop.cycle_begin(run_dir, github=env.github)

    def interrupt(*_args: Any, **_kwargs: Any) -> Never:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(loop, "_after_run_holdings", interrupt)
        with pytest.raises(KeyboardInterrupt):
            loop.review(
                run_dir,
                github=env.github,
                adapter_loader=env.reviewers({"alpha": "success", "beta": "failed"}),
                tmp_root=env.tmp_root,
            )
    output = Path(read(run_dir / "cycle-1.json")["review"]["output_dir"])
    recovered = loop.recover(run_dir, operator_confirmed_stopped="runner と後処理の全プロセスの停止を確かめた")

    assert str(session) in recovered["retained"]
    detail = next(item for item in recovered["retained_details"] if item["path"] == str(session))
    assert (detail["source"], detail["reason"]) == ("after_run", reason)
    assert session.is_dir()
    assert not output.exists()
