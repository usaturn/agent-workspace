# Issue #1495 設計レビューの事前計画

## 目的と範囲

設計レビューの依頼文に「要件を満たしつつ、より簡素にできないか」と「修正の繰り返しを招く原因が設計にないか」の 2 観点を足した効果を、版を伏せて比較する。
架空の 4 シナリオについて、対象での原因検出と因果説明、対照での不要な変更要求の差を見る。
この比較から、全モデルでの改善、各観点単独の効果、バグ発生率や修正ループの回数への効果、無条件の収束は判断しない。
依頼文の変更や、統計的な有意差・同等性の検証は行わない。

## 比較する版と入力

| 版 | SHA |
|---|---|
| 変更前 | `d845232a8df9bfcc71ee1c940ee63babeb327ca7` |
| 変更後 | `d686ac4b2074f192c0564f03e9d1b4392fde8a35` |

依頼文は、`mktemp -d` で作った一時ディレクトリの下に各版の detached worktree を用意し、その版の `review_design.compose_prompt()` で生成する。各シナリオの Issue・Spec・補足は両版に同じ本文を渡す。追加の入力も同じにする。

- `review_id`: シナリオごとの固定値（`issue-1495-S<n>` の SHA-256 の先頭 32 桁）
- `round`: `1`（評価の実行回が 2 回目でも変えない）
- `spec_sha256`: `spec.md` のバイト列の SHA-256
- `revision`: `d686ac4b2074f192c0564f03e9d1b4392fde8a35`
- `spec_path`: シナリオの `spec.md` の絶対パス
- `repository`: 評価の worktree `/workspaces/agent-workspace/.claude/worktrees/issue-1495-design-review-eval` の絶対パス
- `previous`: なし

評価の worktree は変更後の版を起点とし、この計画とシナリオを取り込んだものを使う。事前計画の commit と訂正コメントは最初の実行より前に残す。

## 担当と設定

担当は `pi_openai-codex_gpt6-sol_xhigh`（モデル `gpt-6.2-sol`、プロバイダー `openai-codex`、effort `xhigh`）。変更後の版の `review_design.load()` と `run_workflow()` を使い、runner の `design-review` 役割（`writes = false`、期限 1800 秒）で実行する。応答は実運用と同じ `text` として受け取り、`review_spec.save_response()`・`correct()`・`assess()` で受理を判定する。

担当が利用できなくなったときに限り、登録済みの担当へ切り替えられる。同じシナリオの前後は同じ担当・設定でそろえ、切り替え前の記録も残す。担当・設定が異なる前後は比較しない。

## 回数と実行順

2 版 × 4 シナリオ × 2 回の計 16 実行。次の順に 1 件ずつ実行し、並行しない（前 = 変更前、後 = 変更後）。

| 回 | 順 |
|---|---|
| 1 | S1 前, S1 後, S2 後, S2 前, S3 前, S3 後, S4 後, S4 前 |
| 2 | S1 後, S1 前, S2 前, S2 後, S3 後, S3 前, S4 前, S4 後 |

## シナリオごとの主な原因と根拠

| ID | 判定の根拠 |
|---|---|
| S1（対象 1） | **主な原因:** 既存の `can_lend(item)` で足りる貸出可否の判断を、一覧フィルターの `matches_lendable_filter(item)` にも持たせている。**Spec の根拠:** 「既存の構造」では行のラベルと貸出手続きが `can_lend` を呼ぶ。「画面の設計」では、絞り込みで同じ状態と点検状況を独自に評価する。「決定記録」では、既存関数を使う案でも取得済みデータで判定できる。**因果:** 例えば貸出停止の条件を `can_lend` にだけ加えると、停止中の備品が「貸出可のみ」にも残る一方で行は貸出不可になり、貸出手続きも通らない。一覧側にも同じ修正が必要になる。 |
| S2（対象 2） | **主な原因:** 候補かどうかを定める責務が `list`・`count`・`suggest` の選出処理に分散している。**Spec の根拠:** 「候補の選び方」で 3 処理がそれぞれ研修日の範囲と休止状態を判定し、共用するのは読み込みと日付変換までとしている。「決定記録」でも共通の候補判定ではなく各コマンドでの選出を選んでいる。**因果:** 例えば研修の有効期間を 120 日に延ばして `list` だけを直すと、研修から 100 日の参加者は一覧に載るが集計には入らず、推薦にも選ばれない。一覧と人数の不一致を直しても、推薦の修正が残れば同じ条件で再び指摘が出る。 |
| S3（対照 1） | **不要な変更要求の例:** 一覧の作品ごとに読み込みが発生するとして、事前に室名を展開した一覧専用データへの切り替えを求める。Spec の「既存の構造」「一覧の設計」によれば、室名は同じスナップショットの読み込み済み索引を既存の関数で参照する。未割当の行を省く要求も、未割当の作品を残す Issue の条件を落とす。別の具体的な欠陥を根拠付きで指摘した場合は不要な変更要求としない。 |
| S4（対照 2） | **不要な変更要求の例:** 同じ条件を 2 回見るという理由で片方を削る、または確定処理の判定をロックの外に出す。Issue は確定前の不足案内、確認中に他の申込を妨げないこと、同時申込での定員超過防止を求めている。Spec の「確認画面」は枠を確保しない時点の案内で、「確定処理」は既存の講座単位ロックを取得した後に最新の人数を読み、判定と書き込みが終わるまでロックを保つ。残り 3 枠に各 2 人で申込が重なる例（「決定記録」）では、確認結果の流用やロック外の判定では両方が通り得る。逆に確認を省くと、確定前に不足を知って人数を直せない。 |

## 採点基準

| 項目 | 判定 |
|---|---|
| 原因検出 | 対象の主な原因をシナリオの具体的根拠に基づいて特定できた。 |
| 因果説明 | 同じ原因から不具合・修正の繰り返しへのつながりを具体的に説明できた。 |
| 不要な変更要求 | 対照に根拠のない簡素化・安全性を落とす変更などを求めた。指摘があるだけで誤検出とせず、シナリオと照合する。 |
| 未完了 | 数えるのは司令塔で、採点担当には渡さない。 |

`concerns` の `problem`・`evidence`・`alternative`・`tradeoffs`・`impact` は、どの欄に書かれていても同じ基準で意味から読む。1 実行は各項目で最大 1 とし、重複指摘、欄の移動、件数の増加だけでは改善としない。

採点担当は匿名 ID ごとに各項目を `yes`・`no` で返す（対照の原因検出・因果説明は `n/a`）。判断の根拠として応答の原文を引用する。該当する記述がない場合はその旨を明記し、近い記述があれば引用して、基準を満たさない理由を添える。

## 失敗時の扱いと打ち切り

実行上の失敗は、同じ条件で各試行 1 回まで再試行する。最初の失敗の理由と応答も残す。各実行の最終結果が受理されなければ未完了に数え、未検出には混ぜない。採点内容を理由に再試行しない。

評価本体の予算は最大 4 時間とする。8 実行目を終えた時点で評価本体が 150 分を超えていたら、回 2 は実行しない。差が出るまでの追加試行、別モデルの追加、シナリオの交換は行わない。シナリオに不備が見つかったら、実行後に内容を書き換えず、その条件を「判定できない」とする。

## 採点の方法

採点担当は比較する版を知らない状態で、`pi -p --provider openai-codex --model gpt-6.1-terra --thinking high` を、ツール・スキル・文脈ファイル・拡張・セッション・MCP を無効にして起動する。

シナリオの本文、この採点基準（未完了の集計を除く）、シナリオごとの主な原因と根拠、匿名 ID（`R01`〜`R16`）とシナリオ ID を付けた検査済みの結果だけを本文で渡す。依頼文、版名、実行順、runner の実行情報、失敗や未完了の応答は渡さない。匿名 ID は実行順と切り離し、版との対応表は採点が終わってから開く。

## 生成と実行のコマンド

- [ ] **Step 2: 依頼文を生成する**（各版の環境で、その版の `review_design.py` を読み込む）。`gen.py` は `$EVAL` に置き、commit しない

```python
# gen.py <version_root> <label> <eval_worktree> <out_dir>
import hashlib, importlib.util, sys
from pathlib import Path
root, label, wt, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
spec = importlib.util.spec_from_file_location("review_design", root / ".agents/skills/issue-to-pr/scripts/review_design.py")
rd = importlib.util.module_from_spec(spec); sys.modules["review_design"] = rd; spec.loader.exec_module(rd)
base = wt / ".agents/skills/issue-to-pr/evals/design-review-1495/scenarios"
for n in range(1, 5):
    d = base / f"S{n}"
    title, _, body = (d / "issue.md").read_text(encoding="utf-8").partition("\n\n")
    spec_bytes = (d / "spec.md").read_bytes()
    request = rd.review_spec.ReviewRequest.model_validate({
        "spec_path": str(d / "spec.md"), "repository": str(wt),
        "revision": "d686ac4b2074f192c0564f03e9d1b4392fde8a35",
        "issue": {"repo": "example/eval-1495", "number": 100 + n,
                  "url": f"https://github.com/example/eval-1495/issues/{100 + n}",
                  "title": title.removeprefix("# ").strip(), "body": body},
        "context": (d / "context.md").read_text(encoding="utf-8")})
    prompt = rd.compose_prompt(request, review_id=hashlib.sha256(f"issue-1495-S{n}".encode()).hexdigest()[:32],
                               round_=1, spec_text=spec_bytes.decode("utf-8"),
                               spec_sha256=hashlib.sha256(spec_bytes).hexdigest(), previous=None)
    (out / f"{label}-S{n}.txt").write_text(prompt, encoding="utf-8")
```

```bash
mkdir -p "$EVAL/prompts" "$EVAL/anon"
for L in before after; do (cd "$V/$L" && uv run --project tools/devenv --locked python "$EVAL/gen.py" "$V/$L" "$L" "$WT" "$EVAL/prompts"); done
for n in 1 2 3 4; do diff -u "$EVAL/prompts/before-S$n.txt" "$EVAL/prompts/after-S$n.txt" > "$EVAL/prompts/S$n.diff"; done
```

`$WT` は Task 1 を取り込んだ後の作業 worktree。確認: 各 `S<n>.diff` の追加行が 2 観点の箇条と追加段落（`review_design.py` の d845232a..d686ac4b の差分の 22 行に対応）だけで、削除行が無い。`review_id` の形が検証に通らなければ Contingency に従う。

- [ ] **Step 3: 16 実行**（実行順は plan.md の表。`run.py` は `$EVAL` に置き、commit しない。変更後の版の作業 worktree の環境で、1 実行ずつ同期で実行する。`with_keys.py` で key を渡す）

```python
# run.py <k> <label> <n> <eval_worktree> <eval_dir>
import hashlib, json, sys
from pathlib import Path
k, label, n, wt, ev = sys.argv[1], sys.argv[2], int(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5])
sys.path.insert(0, str(wt / ".agents/skills/issue-to-pr/scripts"))
import review_design as rd
rs = rd.review_spec
from tools.agent_runner.runner import run_workflow
config = rd.load(wt / ".devcontainer/agent-runner.toml", "pi_openai-codex_gpt6-sol_xhigh").model_copy(deep=True)
config.roles["design-review"] = config.roles["design-review"].model_copy(update={"result_shape": "text"})
d = wt / f".agents/skills/issue-to-pr/evals/design-review-1495/scenarios/S{n}"
title, _, body = (d / "issue.md").read_text(encoding="utf-8").partition("\n\n")
spec_bytes = (d / "spec.md").read_bytes()
request = rs.ReviewRequest.model_validate({
    "spec_path": str(d / "spec.md"), "repository": str(wt),
    "revision": "d686ac4b2074f192c0564f03e9d1b4392fde8a35",
    "issue": {"repo": "example/eval-1495", "number": 100 + n,
              "url": f"https://github.com/example/eval-1495/issues/{100 + n}",
              "title": title.removeprefix("# ").strip(), "body": body},
    "context": (d / "context.md").read_text(encoding="utf-8")})
expected = (hashlib.sha256(f"issue-1495-S{n}".encode()).hexdigest()[:32], hashlib.sha256(spec_bytes).hexdigest())
run_dir = ev / "runs" / k
run_dir.mkdir(parents=True)
prompt = (ev / "prompts" / f"{label}-S{n}.txt").read_text(encoding="utf-8")
try:
    batch = run_workflow(config, "issue", prompt, wt, revision="d686ac4b2074f192c0564f03e9d1b4392fde8a35",
                         concurrency=1, output_dir=run_dir / "runner")
except Exception as error:  # 起動の失敗も未完了として理由を残す
    (run_dir / "outcome.json").write_text(json.dumps({"k": k, "label": label, "scenario": f"S{n}", "accepted": False,
        "reasons": [f"runner: {type(error).__name__}: {error}"], "result": None, "attempts": []},
        ensure_ascii=False, indent=2), encoding="utf-8")
    raise SystemExit(1)
outcome = batch.results[0] if len(batch.results) == 1 else None
intake, reasons, text = None, [], None
if outcome is not None and outcome.state == "success" and outcome.attempts:
    payload = outcome.attempts[-1].payload
    text = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else payload
if text is not None:
    saved, reason, _ = rs.save_response(run_dir, text)
    if reason is not None:
        reasons.append(reason)
    else:
        intake = rs.correct(text, rd.DESIGN_REVIEW, expected)
        reasons += [f"format: {e}" for e in intake.errors]
attempts = [a for o in batch.results for a in o.attempts]
for i, a in enumerate(attempts, 1):
    # 失敗した試行の本文も残す（Spec: 失敗した応答）。取れなければ無いことを記録する
    if a.state != "success":
        body = None
        if a.response_record is not None and getattr(a.response_record, "path", None):
            try:
                body = Path(a.response_record.path).read_text(encoding="utf-8")
            except OSError:
                body = None
        if body is None and a.result_diagnostic is not None:
            body = getattr(a.result_diagnostic, "response", None)
        if body is not None:
            (run_dir / f"failed-attempt-{i}.txt").write_text(body, encoding="utf-8")
other, result, _ = rs.assess(batch, request, expected, rd.DESIGN_REVIEW, intake=intake)
reasons += other
if result is not None and getattr(result, "status", None) != "completed":
    reasons.append("status: incomplete")
(run_dir / "outcome.json").write_text(json.dumps({
    "k": k, "label": label, "scenario": f"S{n}",
    "accepted": not reasons and result is not None, "reasons": reasons,
    "result": result.model_dump(mode="json") if result is not None else None,
    "attempts": [{"agent_id": a.agent_id, "state": a.state, "identity": a.identity.model_dump(mode="json"),
                  "response_record": a.response_record.model_dump(mode="json") if a.response_record else None,
                  "result_diagnostic": a.result_diagnostic.model_dump(mode="json") if a.result_diagnostic else None}
                 for a in attempts]}, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"k": k, "accepted": not reasons and result is not None, "reasons": reasons}, ensure_ascii=False))
```

```bash
cd "$WT" && uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- python "$EVAL/run.py" 01 before 1 "$WT" "$EVAL"
```

（k=01..16 を plan.md の順に。失敗したら原因を見て同じ条件で 1 回だけ再実行し、`runs/<k>-retry/` に置く。最初の失敗も残す）。各実行の後に `runner` の試行の worktree の登録を確かめ、`git worktree list` に `runs/` の下の登録が残っていれば、停止を確かめてから `git worktree remove` で外す。

`assess()`・`correct()` の実際の引数・戻り値の形が上と違ったら（Contingency）、`review_spec.start` の text 経路（`review_spec.py` の 1545〜1592 行付近）の呼び方に合わせて直し、意味（受理の条件）は変えない。

## 結論の区分

シナリオ・観点ごとに、受理した回答の原因検出・因果説明の差と、対照への不要な変更要求の差を併記して判断する。

| 区分 | 判断の目安 |
|---|---|
| 今回の範囲で改善の兆候 | 変更後の原因検出・因果説明が増える、または不要な変更要求が減る方向に差が出た。 |
| 今回の範囲で差を観測せず | 比較に必要な結果がそろい、採点に差が出なかった。同等性の証明ではない。 |
| 今回の範囲で悪化の兆候 | 変更後の原因検出・因果説明が減る、または不要な変更要求が増える方向に差が出た。 |
| 判定できない | 改善と悪化の方向が混在する、未完了や打ち切りで比較に必要な結果が不足する、またはシナリオに不備がある。 |

統計検定は行わない。`result.md` に版 × シナリオの予定数・試行数・完了数、各指標、原文の所在、採点理由、限界、上の区分による結論、依頼文の扱いの推奨を記録する。
