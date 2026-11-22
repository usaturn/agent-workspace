# #1244 停止した run の基準値（2026-11-22 測定）

## 1. 目的

親 [#1242](https://github.com/usaturn/agent-workspace/issues/1242) の基準値の表の「形式以外を含む、自律復旧可能なのに終了した run の件数」を計測する。復旧機能がそろってから 2 週間後に、同じ母集団の取り方と判定基準で比較する。

## 2. 起票時の測定との関係

起票時の実行記録 242 件、停止した run 107 件と、今回取り出した集合は同じ。各 run に停止が 1 要素ずつあり、今回の分類は 107 停止、73 Issue。起票時の形式関連 16 件（14 Issue）は、今回の `format` 15 件と `partial_format` 1 件にすべて含まれ、外れたものはない。今回の `format`・`partial_format` は合わせて 17 件（15 Issue）。増えた 1 件は #956 で、認証待ちという表示ではなく、行分割で完了イベントを正しく取り出せなかったことを原因として `format` に入れた。#1145 は形式検査の拒否が形式の不一致によるものか特定できず、`partial_format` とした。

## 3. 取り出しの手順

対象は `usaturn/agent-workspace` の Issue コメント。コメントの `created_at` が **2026-11-09T00:00:00+09:00〜2026-11-21T20:42:59Z** の範囲にあり、作者がこのリポジトリの owner（実行記録の投稿に使う認証アカウント）であるものを対象とする。両端を含む。起票時の最終記録は #1197 の `issuecomment-7068954191`（JST 11-22 05:42）。この時刻より後の記録は含めない。API の `since` は `updated_at` に対する絞り込みなので、期間より前の日付にする。

リポジトリの root で実行する。`gh` は読み取りのみ。Claude Code・Pi のどちらでも同じコマンドを使う。Python 3.14 以上と `uv` があれば `.venv` がない worktree でも `uv run --project tools/devenv --locked` で実行できる。

- **照合（既定）:** 分類済みの `baseline.json` と突き合わせる。別の期間では `STOP_FROM`・`STOP_TO`・`STOP_SINCE` と、分類済みファイルの `STOP_BASELINE` を指定する。`STOP_SINCE` は `STOP_FROM` より前にする。
- **書き出し:** `STOP_EXPORT_DIR` に `uv run --no-project python .agents/scripts/agent_tmp.py mkdir stop-eval` で作ったディレクトリを指定する。分類済みファイルは読まず、そのディレクトリに `run-records.json` を新規作成する。`stops` に停止した run の停止要素を並べ、`completed_runs` に `merged`・`pr_created` の全記録の `stops` と `tasks` を、照合に使うコメントの情報とともに残す。停止の `reason` は分類時にこの一時領域でのみ読み、成果物やコメントに写さない。

取得した印付き本文と抽出途中の結果は一時領域に置く。理由の文は端末に出力せず、停止の照合には UTF-8 の SHA-256 を使う。取得に失敗した場合は、取得できたコメントの件数と `created_at` の範囲（印・作者・期間の絞り込み前）を出し、残りを未計測として終了コード 2 で終わる。照合も書き出しも行わない。

```bash
(
    set -euo pipefail
    umask 077
    T=$(mktemp -d)
    trap 'rm -rf -- "${T:?}"' EXIT
    F=${STOP_BASELINE:-.agents/skills/issue-to-pr/evals/stop-recovery-1242/baseline.json}
    repo=usaturn/agent-workspace
    from=${STOP_FROM:-2026-11-09T00:00:00+09:00}
    to=${STOP_TO:-2026-11-21T20:42:59Z}
    since=${STOP_SINCE:-2026-11-01T00:00:00Z}
    export_dir=${STOP_EXPORT_DIR:-}
    main_root=
    if [[ -n "$export_dir" ]]; then
        main_root=$(uv run --no-project python .agents/scripts/agent_tmp.py root)
    fi

    gh_exit=0
    gh api --paginate "repos/$repo/issues/comments?since=$since&per_page=100" --jq '
        .[] | {id, url: .html_url, created_at, author: .user.login,
               body: ((.body // "") | if contains("issue-format:run-record:v1") then . else null end)}
    ' > "$T/comments.jsonl" || gh_exit=$?

    uv run --project tools/devenv --locked python - \
        "$T" "$F" "$from" "$to" "${repo%%/*}" "$gh_exit" "$export_dir" "$main_root" <<'PY'
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

scratch, baseline, first, last, author, gh_exit, export_dir, main_root = sys.argv[1:]
scratch = Path(scratch)
start, end = map(datetime.fromisoformat, (first, last))
if start > end:
    raise SystemExit("期間の終端が始端より前です")
export_file = None
if export_dir and gh_exit == "0":
    directory = Path(export_dir)
    destination = directory.resolve(strict=True)
    root = Path(main_root)
    agents = (root / "tmp/agents").resolve(strict=True)
    info = destination.stat()
    if (directory.is_symlink() or not agents.is_relative_to(root)
            or destination.parent != agents or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise SystemExit("書き出し先には agent_tmp.py mkdir で作った専用ディレクトリを指定してください")
    export_file = destination / "run-records.json"

body = scratch / "body.txt"
stops = Counter()
stop_counts = Counter()
outcomes = Counter()
exported_stops = []
completed_runs = []
fetched = marked = rejected = other_skill = completed_with_stops = completed_stops = 0
earliest = latest = None

with (scratch / "comments.jsonl").open(encoding="utf-8") as comments:
    for line in comments:
        comment = json.loads(line)
        created_at = datetime.fromisoformat(comment["created_at"])
        fetched += 1
        earliest = created_at if earliest is None else min(earliest, created_at)
        latest = created_at if latest is None else max(latest, created_at)
        if (comment["body"] is None or comment["author"] != author
                or not start <= created_at <= end):
            continue
        marked += 1
        body.write_bytes(comment["body"].encode("utf-8"))
        result = subprocess.run(
            ["uv", "run", "--project", "tools/devenv", "--locked", "python",
             ".agents/scripts/issue_format.py", "extract", "--kind", "run-record",
             "--file", str(body)],
            capture_output=True,
        )
        if result.returncode not in (0, 1) or not result.stdout:
            raise SystemExit(f"抽出コマンドの失敗: comment_id={comment['id']}")
        extracted = json.loads(result.stdout)
        if extracted["status"] != "ok":
            rejected += 1
            print(f"抽出できないコメント: {comment['id']}")
            continue
        record = extracted["value"]
        if record["skill"] != "issue-to-pr":
            other_skill += 1
            continue
        outcome = record["outcome"]
        outcomes[outcome] += 1
        comment_id = comment["id"]
        if export_file is not None:
            run = {
                "comment_id": comment_id, "url": comment["url"],
                "issue": record["issue"]["number"], "created_at": comment["created_at"],
                "outcome": outcome,
                **{key: record[key] for key in ("started_at", "active_minutes", "pr")},
            }
        if outcome in {"merged", "pr_created"}:
            if record["stops"]:
                completed_with_stops += 1
                completed_stops += len(record["stops"])
            if export_file is not None:
                completed_runs.append({**run, "stops": record["stops"], "tasks": record["tasks"]})
            continue
        stop_counts[comment_id] += len(record["stops"])
        for index, stop in enumerate(record["stops"]):
            digest = sha256(stop["reason"].encode("utf-8")).hexdigest()
            stops[comment_id, index, digest] += 1
            if export_file is not None:
                exported_stops.append({**run, "stop_index": index, **stop, "reason_sha256": digest})

span = f"{earliest.isoformat()}〜{latest.isoformat()}" if earliest is not None else "なし"
print(f"取得できたコメント {fetched} 件（created_at の範囲: {span}）")
print(f"印あり={marked} 抽出できないもの={rejected} 対象外のスキル={other_skill}")
print(f"実行記録={outcomes.total()} 内訳={dict(sorted(outcomes.items()))}")
print(f"停止した run の停止={stops.total()}")
print(f"完了済みで停止を含む run={completed_with_stops} 停止要素={completed_stops}", flush=True)

if gh_exit != "0":
    print(f"取得が途中で失敗した（gh の終了コード {gh_exit}）。残りは未計測。", file=sys.stderr)
    raise SystemExit(2)
if export_file is not None:
    with export_file.open("x", encoding="utf-8") as stream:
        json.dump({"stops": exported_stops, "completed_runs": completed_runs},
                  stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"書き出し: 停止 {len(exported_stops)} 件、完了済み run {len(completed_runs)} 件 → {export_file}")
    raise SystemExit(0)

with Path(baseline).open(encoding="utf-8") as stream:
    classified = json.load(stream)["stops"]
expected = Counter((s["comment_id"], s["stop_index"], s["reason_sha256"]) for s in classified)
expected_counts = Counter(s["comment_id"] for s in classified)
if stop_counts != expected_counts or stops != expected:
    raise SystemExit("分類と不一致: コメントごとの停止数、停止のキー、理由の SHA-256 を確認")
print("分類と一致: コメントごとの停止数、停止のキー、理由の SHA-256")
PY
)
```

照合のキーは `(comment_id, stop_index)`（`stop_index` は 0 始まり）。司令塔が取り出した印付きコメントは 243 件で、すべて対象の作者だった。抽出できた記録は 242 件（`merged` 135、`stopped` 107）、抽出できないものは 1 件（`issuecomment-6737127505`。本文に印の文字列があるだけでブロックはない）。対象外のスキルの記録は 0 件。`merged`・`pr_created` の停止要素は停止した run に数えない。今回は `merged` 5 件に 7 要素あり、`pr_created` の記録はなかった。単独の `/pr-review-fix-loop` は実行記録コメントを投稿しないので対象外。停止原因の修正もこの調査の対象外。

## 4. 分類と判定の基準

以下の 4・4.1・5.1〜5.4 は分類に使った規則の番号。停止は `outcome: stopped` の `stops[]` の 1 要素。同じ run に複数の停止があれば個別に分類する。run はコメント 1 件。同じ Issue の別 run は別に数え、Issue の数は別に集計する。run の判定はその停止のうち `none` > `undetermined` > `agent` > `controller` の順で最も優先度の高いもの。

### 4. 原因の分類（`causes`）

複数の原因があればすべて記録し、原因ごとに数える。付録（版 `8d5276e8`）の ID と、親 #1242 の「1. 成果と境界」で対応する子のキーを各原因に付ける。

| キー | 意味 |
|---|---|
| `format` | 出力の形・欄・値・JSON・保存先の名前・帰属や版の欄だけの不一致 |
| `partial_format` | 形式でも形式以外でも同じ検査に当たり、どちらか特定できない |
| `user_config` | 利用者の指定・agent-runner の設定の拒否 |
| `controller_input` | 司令塔の入力・引数・記録の誤り |
| `others_state` | 他のセッション・PR・Issue・GitHub の状態 |
| `unauditable` | 監査不能な登録・作業範囲外の変更・隔離の失敗 |
| `human_auth` | 人の認証・承認・権限 |
| `secret` | 秘密情報 |
| `stop_unconfirmed` | 担当や資源が停止したことを確認できない |
| `incomplete` | 担当や司令塔の作業が未完了（`incomplete`、`BLOCKED`、`needs_judgment`、`decide` の `stop` など） |
| `agent_transient` | 担当の一時的な失敗（期限・応答・起動・利用上限） |
| `record_mismatch` | 記録や照合の不整合・破損 |
| `spec_change` | Spec や入力の変化 |
| `base_git` | base・branch・worktree・git |
| `limit` | 回数・サイクル・予算の上限 |
| `verification` | 検証の失敗 |
| `github_runner` | GitHub・ランナー・後処理の失敗、想定外の例外 |
| `loop_state` | ループの状態や順序の違反 |
| `delegation_limit` | 委任の範囲や利用者が明示した制限 |
| `user_instruction` | 付録外: 利用者による明示の中止・一時停止・延期 |
| `outside_appendix` | 付録外: 付録の版より前に停止しなくなった箇所（Herdr のペイン）、ボード外のスキル（rst-writer）の停止 |

最後の 2 分類は helper の停止箇所を扱う付録の 17 分類では扱えないため追加した。子のキー `none` はこの 2 分類と、ボード外の停止（Issue が禁じる並行編集）だけに使う。復旧の主体の `none` とは別の値。

### 4.1 付録の ID と子のキーの引き方

理由の文の語や helper 名から下表で ID を引き、親の ID→子の表で子のキーを引く。下表にない ID でも、付録の行の発生条件に当たれば使える。ID が 1 つに絞れなければ `appendix_ids: []` のままにし、`note` に候補を書く。候補がすべて同じ子の担当なら `child_keys` はその子にする。候補が別々の子にまたがるか、どの ID にも当たらなければ `child_keys: ["unclassified"]` として件数を出す。ID は推測で 1 つに決めない。付録外であることが分かるものは表のとおり `none` にする。

| 手がかり | 付録の ID | 子のキー（代表例） |
|---|---|---|
| 設計レビューの結果の形の失敗（`invalid_result`、結果ファイルがない） | A-18・A-19 | `review-format` |
| Spec レビューの結果の形の失敗（不正な JSON、末尾カンマ、複数 JSON、余分なキー、必須欄の欠け、キー名の誤り、payload の欠け、adapter の取り出しの誤り） | A-31〜A-36・A-38・A-39 のうち該当するもの | `review-format` |
| Spec レビューの `response.txt` の保存失敗 | A-37 | `review-attempt` |
| 設計・Spec レビューの担当や `self` が `incomplete` | A-22・A-28・A-42・A-52 | `review-attempt` |
| 設計・Spec レビューのランナーが戻らない、停止未確認 | A-53 | `review-attempt` |
| 設計・Spec レビューの `timed_out`・`response_failed`・`launch_failed`（利用上限・`rate_limit` を除く） | A-20（設計）・A-40（Spec） | `review-attempt` |
| 設計・Spec レビューの認証・承認待ち、利用上限・`rate_limit` など除外される `cause` | A-21・A-41 | `review-attempt` |
| 設計・Spec レビューの `outside_changes` | A-24・A-44 | `review-attempt` |
| 設計・Spec レビューの `decide` の `stop` | A-27・A-51 | `review-attempt` |
| レビュー中の Spec の変化 | A-23・A-43 | `review-flow` |
| 設計・Spec レビューの起動前の拒否（checkout の監査、担当の変更条件、門の状態） | A-25・A-48 | `review-flow` |
| 設計・Spec レビューの `check` の拒否 | A-6・A-7 | `review-flow` |
| `loop.py check-options` の拒否（`duplicate_model`、設定にない agent） | A-4 | `entry-base` |
| Task 結果の形の失敗（`TaskResult` に合わない、短い SHA、余分なキー） | A-55・A-56 | `task-result` |
| Task の報告の帰属と worktree の実体の不一致 | A-60 | `task-result` |
| Task の担当が `BLOCKED`・`NEEDS_CONTEXT` | A-59 | `task-flow` |
| Task の担当の `timed_out`・`response_failed`・`launch_failed` | A-57 | `task-flow` |
| Task の `blockers` の認証・承認待ち | A-58 | `task-flow` |
| Task の `rejected`（`outside_changes`） | A-61 | `task-flow` |
| ループのレビュアーの結果に `status`・`review_tools` がない | B-38・B-43 | `loop-review-supplement` |
| ループのレビュアーの失敗、保存済み成果の照合失敗（agy を含む） | B-16・B-36・B-60・B-62 | `loop-review-recover` |
| ループのサイクル上限 | B-76 | `loop-cycle-end` |
| ループの base の競合取り込みの回数 | B-88 | `loop-base-conflict` |
| `finalize.py` でのマージ失敗（GitHub の失敗） | C-34 | `fix-finalize` |
| `run_roles.py` の修正担当の失敗・利用上限・`BLOCKED` | C-16・C-25 | `fix-roles-result` |
| `run_roles.py` の自己レビュー・修正確認の担当の失敗 | C-17・C-22 | `fix-roles-result` |
| `run_roles.py` の staging・`outside_changes` | C-19・C-20 | `fix-roles-result` |
| 自己レビュー・修正確認の 1 回の枠の消費 | C-15 | `fix-roles-setup` |
| ランナーの adapter による取り出し・分類の誤り（三連の backtick、`splitlines`、認証の誤分類） | C-55・C-59 | `runner-result`（停止した工程の行も付ける） |
| Herdr のペイン、利用者の指示、rst-writer、Issue が禁じる並行編集 | なし | `none` |

### 5.1 委任と権限

当時の利用者の指示（`issue-to-pr` は推奨案で PR まで、`--merge` はマージまで）、Issue・親 Issue が利用者に留保した判断、AGENTS.md の権限と禁止、利用者指定の担当・オプションを使う。見直し対象の helper・スキルの停止規則そのものは制約にしない（親の「作るもの」4・7）。

`run-record` に `--merge`・固定担当・オプションの欄はない。判定に必要なら、(1) 理由の文（`--design-review`・`--spec-review`・`--implement` の指定は固定担当とみなす）、(2) 同じ Issue の実行記録・コメント、(3) その run の Spec の決定記録の順に読み、根拠を `evidence_urls` または `note` に記録する。値が分からず、値によって判定が変わるなら `undetermined`。変わらなければ調べなくてよい。

### 5.2 判定の値と裏付け

まず原因ごとに候補を挙げ（5.3）、次の 3 点でその候補が当時実行できたかを確かめる。

- **委任:** 固定した担当やオプションを変えず、人の操作を要さない。
- **安全条件:** 理由の文や同じ Issue の後の記録から、試行の停止、秘密情報や作業範囲外の変更がないこと（外部の変更なら別のセッションによるものと分かること）を確かめる。文が否定していなければ `stop_confirmed` などの明記がないだけでは否定しない。ただし停止未確認や `sensitive_paths` の記載があれば裏付けはない。
- **予算:** 実際の正式な予算、使った分、必要な分を確かめる。見積もり（`estimate`）、担当の期限、一律の時間は裏付けに使わない。
  1. 台帳を優先する。`tmp/agents/issue-<N>-run-record.*/record/*/result.json` の `url` が実行記録コメントの URL と一致する run の `budget.jsonl` を `issue_budget.py show` で読み、`budget_seconds`・`active_seconds`・`remaining_seconds` を使う。
  2. 台帳がなければ、その run の Spec・Plan の正式な予算と実行記録の `active_minutes`（同じ Issue の先行 run 分を含む）を使う。`active_minutes` は停止時点ではなく run の終わりまでのため、残り時間は控えめに出る。
  3. 理由の文に正式な予算や残りがあれば使う。必要な分は、同じ手段の実測（待機なら解除までの時間）と、Plan の「実行予算」にある後続 phase の目安の合計。Plan は同じ run の `documents.json` か Spec の決定記録から特定する。正式な予算・使用分・必要分が揃わないか、残りが足りなければ裏付けはない。

新たに予算を使わず、停止した工程を終えられる手段は、予算の裏付けを要しない。たとえば、記録済みの原文・成果を補正するだけで結果を受け取れる場合や、表示の失敗を無視して続けられる場合。委任された判断を記録する場合も、記録だけで次の工程に進めると確認できた場合に限る。停止した工程を終えるのに担当の起動・待機・レビューや検証のやり直しが要る場合は、当時の予算でその手段を実行できた裏付けが必要。停止理由が予算・上限なら、追加の起動がないだけでは予算の裏付けを省かない。

| `subject` | 判定 |
|---|---|
| `agent` | 同じ担当に原因を伝えて待機なしで依頼し直せたことを裏付けられる |
| `controller` | 司令塔による根拠に基づく補正、入力訂正、委任された判断、待機・再照合（待機後の再依頼を含む）、外部変更の隔離、表示失敗の無視などで続けられたことを裏付けられる |
| `none` | 当時の委任内で有効な手段が残らないことを裏付けられる。`reason_code` を付ける |
| `undetermined` | 候補が実行できた裏付けがないか、`none` の裏付けもない。`note` に不足している根拠を書く |

各停止に `candidates` と、予算の出どころ、正式な予算・使用分・必要分とその根拠を `budget` に記録する。不明な値は `null`。

| `none` の `reason_code` | 条件 |
|---|---|
| `human_auth` | 人の認証・承認・操作が実際に必要 |
| `user_stop` | 利用者が中止・一時停止・延期を明示 |
| `user_specified_config` | 明示指定が設定・規則に反し、指定を読み替える権限がない |
| `fixed_agent_unavailable` | 固定担当の利用上限の解除が予算の残りより後と分かる。解除見込みが不明なら `undetermined` |
| `user_reserved_judgment` | Issue・親 Issue が留保した利用者の判断が実際に必要 |
| `no_progress` | 方法を変えても同じ失敗・無進捗が続いた記録がある。同じ依頼の反復だけでは該当しない |
| `budget_exhausted` | 正式な予算・期限・利用者が明示した上限に達した記録がある |
| `user_prohibited` | 明示された禁止・作業範囲を守って目的を満たせる経路がない |
| `secret_unresolved` | 秘密を公開しない方法で漏えいの疑いを解消できない |
| `unsafe_resource` | 停止・所有・監査・隔離を確保できず、二重実行や他者の作業の破壊を避ける正規の手段がないと分かる |

### 5.3 停止ごとの判定規則

`response_failed`・`invalid_result` などの状態名は症状であり、先に理由の文と根拠から原因を決める。たとえば API key 未設定は規則 4、adapter の取り出しの誤りは規則 1、照合失敗は規則 15。症状しか分からないときは症状の規則（2 など）を使い、原因が文にないことを `note` に記録する。`agent`・`controller` の候補は 5.2 の裏付けがなければ `undetermined`。複数原因の判定は `none` > `undetermined` > `agent` > `controller` の順でまとめる。ただし 1 つの復旧だけで停止自体が解消し他の手段が不要なら、その判定を採り、理由を `note` に記録する。

1. **形式の不一致:** 原文・保存済みの成果・git object・ループの値（`tool_commit`・`work_dir` など）から一意に補正できれば `controller`。余分なキー、キー名、末尾カンマ、`status`・`review_tools`、補える短い SHA、adapter の取り出しが例。`severity` など内容の欠け・payload の欠け・詳細不明の形式失敗は `agent` の候補。
2. **担当の一時的な失敗:** 期限切れ、無応答、取り消し、HTTP 429 の過負荷、ツールの安全確認による拒否などは `agent` の候補。固定担当の失敗が続いても、文脈追加など方法変更を試していなければ候補を残し、回数を `note` に書く。待機後の再依頼は `controller` の候補。方法を変えても同じ失敗が続いた記録があれば `none`（`no_progress`）。方法変更できないとの記述だけでは該当しない。版・帰属の欄だけの欠けで必要な値がループにあれば規則 1、実際に別の版・HEAD で作業したなら成果を保全し正しい版でやり直す `agent`、区別できなければ両方を候補にして `undetermined`。
3. **利用上限:** 解除時刻が分かり、予算内で待てるなら `controller`。固定担当の解除が予算の残りより後と分かれば `none`（`fixed_agent_unavailable`）。解除の見込みか固定担当かどうかが不明なら `undetermined`。
4. **認証:** 認証・API key の未設定が確かなら `none`（`human_auth`）。`awaiting_authentication` が誤分類と分かれば実際の原因で判定する。認証失効か遮断か区別できない（Cloudflare の 403 など）、または期限切れと認証待ちが併記されているなら `undetermined`。
5. **設計・Spec レビューの `decide` の `stop`・仕様判断:** blocking だけか `needs_judgment` を含むかは分けない。止まった問いと同じ問いが Issue・親 Issue の未決事項や明示の承認要求で利用者に留保されていれば `none`（`user_reserved_judgment`）。留保されていなければ、目的・制約・既存の根拠から推奨案を選び、採否を記録する手段を `controller` の候補にする。1 回目の設計レビューで `blocking` の指摘を採用した場合（`recheck`）、または 1 回目の Spec レビューで `important` の指摘を採用した場合（`rereview`）は、その工程を終えるのに 2 回目のレビューが要る。設計レビューでは、作るものを変える指摘の採用など、ほかの再確認条件にも注意する。止まったのが 2 回目で採否の記録だけで進める場合や、再確認の条件に当たらないと確認できた場合は、その根拠を `note` に書き、予算の裏付けなしで `controller` としてよい。2 回目が要るか不明なら要るものとして扱い、5.2 の予算の裏付けがなければ `undetermined` にする。本文を読めなければ `undetermined`。本文は停止時点のものを使い、`lastEditedAt` が停止より後なら `userContentEdits` で当時の本文を確認できなければ `undetermined`。`needs_judgment` や問いの記載の有無は `note` に残すだけとする。
6. **利用者指定の拒否:** 設定にない agent や `duplicate_model` は `none`（`user_specified_config`）。
7. **利用者が明示した中止・一時停止・延期:** 他の原因があっても `none`（`user_stop`）。
8. **main worktree・親 checkout の外部変更:** `outside_changes` が別のセッションによると分かれば隔離して続ける `controller`（#1099）。
9. **別セッションの本体のない登録で起動前監査が拒否:** 登録を外さず監査対象から除いてよいかの規則が未定のため `undetermined`（`recovery-contract`・`runner-result` の範囲）。
10. **司令塔の入力・手順の誤りや局所的な回数の枠:** staging の指定漏れ、レビュー中の Spec 編集、1 回の自己レビュー枠、同じ起動での 2 回目の base 競合は `controller`。
11. **ループのサイクル上限:** `cycle_limit` の既定値 3 を run の上限と扱うか、進捗があれば続けられるかは `recovery-contract` の規則で決まり、進捗や残り予算も記録にないため `undetermined`。
12. **並行編集の禁止:** Issue が禁じる並行編集は、他の run の終了時刻と残り予算が分からないため `undetermined`。
13. **Herdr のペインを特定できない:** 表示の失敗なので `controller`（#1168 で続ける規則になった）。
14. **ボード外のスキルの確認:** rst-writer の profile がない場合、当時の文から利用者への留保か司令塔が推奨案で決めてよいかを判断できないため `undetermined`。
15. **その他:** 親の「作るもの」4 の表の該当行で判定し、行を `note` に書く。判定できなければ `undetermined`。

### 5.4 根拠

コメントの URL と、理由の文の SHA-256（UTF-8 のバイト列）を `url`・`reason_sha256` に記録する。同じ Issue の後の実行記録や本文を根拠にしたら `evidence_urls` に追加する。理由の文は転載しない。ローカルの根拠は `docs_draft/superpowers/` や `tmp/agents/issue-<N>-run-record.*` のようにディレクトリの種類だけを示す。

## 5. 結果

### 原因ごと（延べ数）

| 原因 | 件数 |
|---|---:|
| `agent_transient` | 18 |
| `base_git` | 1 |
| `controller_input` | 1 |
| `delegation_limit` | 1 |
| `format` | 16 |
| `github_runner` | 3 |
| `human_auth` | 5 |
| `incomplete` | 34 |
| `limit` | 11 |
| `loop_state` | 1 |
| `others_state` | 3 |
| `outside_appendix` | 5 |
| `partial_format` | 1 |
| `record_mismatch` | 1 |
| `secret` | 0 |
| `spec_change` | 1 |
| `stop_unconfirmed` | 0 |
| `unauditable` | 8 |
| `user_config` | 5 |
| `user_instruction` | 6 |
| `verification` | 1 |
| 合計 | 122 |

### 復旧の主体ごと

| `subject` | 停止 | run | Issue |
|---|---:|---:|---:|
| `agent` | 0 | 0 | 0 |
| `controller` | 15 | 15 | 15 |
| `none` | 13 | 13 | 11 |
| `undetermined` | 79 | 79 | 62 |
| 全体 | 107 | 107 | 73 |

Issue 数は停止の判定ごとに重複を除く。同じ Issue が主体の異なる複数の停止を持てるので、列の合計は全体の Issue 数とは一致しない。

| `none` の `reason_code` | 停止 |
|---|---:|
| `human_auth` | 2 |
| `user_specified_config` | 5 |
| `user_stop` | 6 |

### 子のキーごと

同じ停止が同じキーに複数回当たってもそのキーでは 1 件。別々のキーに当たる停止は各キーで数える。

| 子のキー | 延べ数 | うち `agent`・`controller` の停止 |
|---|---:|---:|
| `entry-base` | 5 | 0 |
| `fix-finalize` | 2 | 0 |
| `fix-roles-result` | 4 | 0 |
| `fix-roles-setup` | 2 | 0 |
| `loop-base-conflict` | 1 | 0 |
| `loop-cycle-end` | 4 | 0 |
| `loop-review-recover` | 1 | 0 |
| `loop-review-supplement` | 3 | 3 |
| `none` | 11 | 2 |
| `review-attempt` | 54 | 2 |
| `review-flow` | 9 | 0 |
| `review-format` | 9 | 5 |
| `runner-result` | 1 | 1 |
| `task-flow` | 4 | 0 |
| `task-result` | 3 | 2 |
| `unclassified` | 7 | 2 |
| 合計 | 120 | 17 |

### 起票時の 16 件との突き合わせ

| `comment_id` | `original_format_related` | 今回の原因 |
|---|---|---|
| 6746013230 | `true` | `format` |
| 6746812193 | `true` | `format` |
| 6765824702 | `true` | `format` |
| 6766328763 | `true` | `format` |
| 6798576513 | `true` | `format`, `others_state` |
| 6834266648 | `true` | `format` |
| 6842922552 | `true` | `format` |
| 6860783798 | `true` | `format` |
| 6860977409 | `true` | `format` |
| 6875741562 | `true` | `format` |
| 6889469561 | `false` | `format` |
| 6893603393 | `true` | `format`, `limit` |
| 6988737943 | `true` | `format`, `agent_transient` |
| 7060702185 | `true` | `agent_transient`, `partial_format`, `limit` |
| 7063343035 | `true` | `format` |
| 7068146615 | `true` | `format` |
| 7068954191 | `true` | `format` |

### 予算の出どころ

| `budget.source` | 停止 |
|---|---:|
| `ledger` | 0 |
| `spec_or_plan` | 2 |
| `reason` | 2 |
| `null` | 103 |

`null` は予算の出どころを記録していない件数であり、予算の裏付けなしでも判定できる停止を含む。`undetermined` の件数とは異なる。

## 6. 基準値

親 #1242 の基準値の表の「形式以外を含む、自律復旧可能なのに終了した run の件数」は **下限 15 件、上限 94 件**。下限は `agent` 0 件 + `controller` 15 件。上限は判定できなかった `undetermined` 79 件をすべて下限に足した場合であり、94 件の復旧が可能だったことを意味しない。`none` 13 件は上下限に入れない。

実際の予算の出どころを確認できたのは 4 件（理由の文 2 件、Spec・Plan 2 件）。ローカルの台帳・Spec・Plan がほとんど残っておらず、再依頼や待機を当時の予算内で実行できたか裏付けられないことが、`undetermined` が多い主な理由。予算を追加で使わない手段では、5.2 の条件のもと、予算の記録なしでも判定できる。

## 7. 集計の手順

リポジトリの root で実行する。集計は [baseline.json](baseline.json) から再実行し、5 節の表および 6 節の上下限と一致することを確認した。別の一時ディレクトリを使った 3 節の再取り出し・停止数と SHA-256 の照合、および集計の再実行結果は、司令塔の確認後に PR 本文に記録する。

```bash
F=.agents/skills/issue-to-pr/evals/stop-recovery-1242/baseline.json
# 原因ごと（延べ数）
jq -r '[.stops[].causes[].category]|group_by(.)|map("\(.[0])\t\(length)")[]' "$F"
# 復旧の主体ごと（停止の数）
jq -r '[.stops[].recovery.subject]|group_by(.)|map("\(.[0])\t\(length)")[]' "$F"
# 復旧の主体ごと（Issue の数）
jq -r '[.stops[]|{s:.recovery.subject,i:.issue}]|group_by(.s)|map("\(.[0].s)\t\([.[].i]|unique|length)")[]' "$F"
# none の理由ごと
jq -r '[.stops[]|select(.recovery.subject=="none")|.recovery.reason_code]|group_by(.)|map("\(.[0])\t\(length)")[]' "$F"
# 子のキーごと（延べ数と、そのうち agent・controller）
jq -r '[.stops[]|. as $s|[.causes[].child_keys[]]|unique[]|{k:.,r:$s.recovery.subject}]|group_by(.k)|map("\(.[0].k)\t\(length)\t\([.[]|select(.r=="agent" or .r=="controller")]|length)")[]' "$F"
# run の判定（記録ごとに none > undetermined > agent > controller）
jq -r '[.stops|group_by(.comment_id)[]|[.[].recovery.subject] as $x|(if ($x|index("none")) then "none" elif ($x|index("undetermined")) then "undetermined" elif ($x|index("agent")) then "agent" else "controller" end)]|group_by(.)|map("\(.[0])\t\(length)")[]' "$F"
# 起票時の 16 件との突き合わせ
jq -r '.stops[]|select(.original_format_related or ([.causes[].category]|index("format") or index("partial_format")))|"\(.comment_id)\t\(.original_format_related)\t\([.causes[].category]|join(","))"' "$F"
# 予算の出どころ
jq -r '[.stops[]|.recovery.budget.source // "null"]|group_by(.)|map("\(.[0])\t\(length)")[]' "$F"
```

出力されない分類・主体・予算の出どころは 0 件。全体の Issue 数は `jq '[.stops[].issue]|unique|length' "$F"` で求める。表の合計は各列を足す（Issue 数の列を除く）。下限と上限は停止の数ではなく run の判定の出力から求める。

## 8. 2 週間後の評価の手順

1. **不要な終了の数:** 次の 3 段階で、最後の子（`integration-eval`）の PR のマージ時刻から 14 日間を評価する。
   1. **書き出し:** `STOP_FROM`・`STOP_TO` を評価期間に、`STOP_SINCE` を期間より前に設定する。`agent_tmp.py mkdir` で作った専用ディレクトリを `STOP_EXPORT_DIR` に指定して、3 節を書き出しで実行する。取得が途中で失敗した場合は、その範囲を記録し、完全に取得できるまで分類に進まない。
   2. **分類:** 書き出した `stops` を専用ディレクトリで読み、4 節の基準で停止ごとに分類する。分類済みファイルには `stops` 配列を設け、`comment_id`・`stop_index`・`reason_sha256` は書き出した値を使う。理由の文は分類済みファイル、公開する集計、コメントに写さない。
   3. **照合:** 同じ期間を指定し、`STOP_EXPORT_DIR` を外し、`STOP_BASELINE` にその期間の分類済みファイルを指定して 3 節を再実行する。照合できた run のうち、`subject` が `agent` または `controller` で、原因の子のキーに対応する PR がその run の開始前にマージされていたものを「実装した復旧対象に該当する不要な終了」と数える。`undetermined` は区別して報告する。
2. **対象の原因の発生と結果:** 不要な終了が 0 件でも、それだけで効果があったとは判断しない。`merged`・`pr_created` も含め、各子の対応表（このディレクトリの `<子のキー>.md`）に従って、書き出した `completed_runs` の `tasks`・`stops`、Spec の決定記録、実装の台帳・TASK_RECORD、ループの `run.json`、PR の状況コメントなどを読む。原因ごとに発生と結果を別々に記録する。

| 発生 | 根拠 |
|---|---|
| 発生を確認した | 根拠の URL または場所を示す |
| 未観測 | 原因が起きれば記録される場所を読めたが、発生の証拠がない。読んだ範囲を示す |
| 判定できない | 記録される場所を読めないか、その原因が記録されない |

| 結果（発生を確認した場合のみ） | 根拠 |
|---|---|
| 自律復旧した | 利用者の操作なしに run が先へ進んだ |
| 利用者の介入で復旧した | 担当の切り替え・延長・再起動など、利用者の指示の後に進んだ |
| 復旧しないまま終了した | 発生した原因を解消せずに run が終了した |
| 結果が分からない | 復旧の有無や経路を確認できない |

`merged`・`pr_created` だけでは自律復旧の根拠にならない。`tmp/agents/`・`docs_draft/` のローカル記録は端末の違いや掃除で読めないことがある。読めた範囲と読めなかった範囲を必ず書く。評価後に、理由の文を含む書き出し先が不要になったら `uv run --no-project python .agents/scripts/agent_tmp.py rm "$STOP_EXPORT_DIR"` で削除する（作成時のパスを引数に渡す）。

## 9. 限界

- 原因や権限・安全条件は主に停止の理由の文と Issue の本文から判定した。参照できる場合は同じ Issue の後の記録も用いたが、当時の出力や作業の状態そのものをすべて再確認したわけではない。`undetermined` は、復旧できなかったことの証明ではない。
- 付録の ID は推定。分類担当の環境では親 #1242 の付録のコメントが HTTP 404 で読めなかったため、Spec 4.1 の表と親の ID→子の表を使った。根拠から絞れない ID は付けず、子も特定できない場合は `unclassified` にした。
- 実際の予算の出どころを確認できたのは 4 件（`reason` 2・`spec_or_plan` 2）。ローカルの台帳・Spec・Plan がほとんど残っていない。特に規則 5 の 33 件では、止まった工程を終えるのに 2 回目のレビューが不要とは確認できず、そのレビューを当時の予算内で実行できた裏付けもないため、下限に含めない。
- `merged`・`pr_created` の `stops[]` は停止した run の数に含めない。単独の `/pr-review-fix-loop` は実行記録コメントがないため、この母集団からは評価できない。
