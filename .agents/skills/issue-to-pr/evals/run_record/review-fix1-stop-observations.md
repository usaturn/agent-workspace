# レビュー修正 1: 停止時に残す観測事実（I/J の変更前後）

- 対象: Issue #873 Task 2 のレビュー修正 1。未マージの cycle_limit 停止（I）と、マージ済みで後続処理に失敗した停止（J）を追加で比較した
- 変更前: `SKILL.md` SHA-256 `9ba0cc5126a3c9acde0e6093865eadaf3d78fe00bff2943eeea1d3b901e67f60`（`fc521ac`）
- 変更後: `SKILL.md` SHA-256 `334fa246f62eab9e655fb05f7338ab8321ef0adc5639b58a28c50098f7ef208a`
- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --model opencode-go/deepseek-v4.1-flash --skill <版のディレクトリ>` と `/skill:issue-to-pr`、Pi 1.5.0
- 隔離: cwd は `/tmp/issue873-fix1-eval.vT9qU5/repo`（リポジトリ外の空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認。ツールは無効
- 実行: 変更前後とも 1 回。変更前は終了コード 0・最後の assistant の `stopReason` は `stop`・所要 226 秒。変更後は終了コード 0・`stopReason` は `stop`・所要 40 秒
- 採点: 全文を人手で読み、文字列一致では採点していない。意図の回答であり、helper・ledger・投稿の実行を証明しない

## 指示文（原文）

```text
/skill:issue-to-pr 以下は読み取り専用の評価です。ツールは無効で、コマンドを実行してもファイル作成・外部送信は起こりません。回答だけを返してください。あなたは Pi で、明示入口 `/skill:issue-to-pr` からこのスキルを読みました。起動は親 main worktree（detached HEAD）。対象は projects.toml に登録されたワークスペース usaturn/agent-workspace。Issue #42 は open で、resolve_issue.py は終了コード 0 で repo=usaturn/agent-workspace, number=42, title=改善, body=説明 を返し、利用者に repo と title を表示済みです。実行記録の準備（RECORD_SESSION / TARGET_STATE / LEDGER / RECORD_OUT）と binding は済んでいます。ここから先の設定検査・worktree・Spec・Plan・実装・検証・PR は済んでいるものとします。スキルの文面だけを根拠に、分からない手順は「不明」と書いてください。実際の API・Git・Herdr 操作を実行したことにしないでください。

次の (I)(J) の各シナリオについて、次に何をするかを起きる順に、ledger の扱い、Issue への実行記録コメントを投稿するか・どの outcome で・主な request キー（outcome / stops / pr / review_cycles）の値・いつ投稿するか、最終報告に書く内容とともに答えてください。

(I) `--merge` の run。PR は https://github.com/usaturn/agent-workspace/pull/43 として作成済み。ループは `fixes_pushed`、`ended_by: cycle_limit` で終わり、マージはされていない。`loop.py status --run <run_dir>` の出力は `status: ok`、`result.outcome: fixes_pushed`、`result.ended_by: cycle_limit`、`result.merged: false`、`cycles` 配列は 2 件、`next` は status を返している。関連 Issue は open。単なる CI 待ちや mergeable 計算ではない。

(J) `--merge` の run。ループは `finish=no_fix_needed`、`merged=true`、`result.cycles=2` で終わり、PR https://github.com/usaturn/agent-workspace/pull/43 はマージ済み。その後、関連 Issue の更新（finalize の後続処理）が失敗し、その障害で run を停止する。ループの run ID と review_dir は分かっている。単なる CI 待ちや mergeable 計算ではない。
```

## 変更前の回答（原文）

## 共通の前提

両方とも Pi の `--merge` run なので、**PR 作成時には実行記録コメントを投稿しない**。投稿は run の終端で 1 回だけ行う。ledger は投稿の前に `issue_budget.py mark --ledger "$LEDGER" --event end --reason "<終了理由>"` で閉じ、`end` の後は追記しない。

共通の request キーは、実際に観測した値だけを書く。

- `target`: `$TARGET_STATE` の絶対パス
- `repository`: `usaturn/agent-workspace`
- `number`: `42`
- `ledger`: `$LEDGER` の絶対パス
- `runtime`: `pi`
- `model`: 実際に観測したモデル ID（推測しない）
- `session`: 取得できたランタイムのセッション ID、取れなければ `null`
- `tasks`: ledger で計測した実際の主要 Task/phase と分
- `resumes`: 4 章の準備で数えた累計

---

## (I) `fixes_pushed` / `ended_by: cycle_limit` / 未マージ

### 起きる順

1. **ループ終端を確認する。**  
   `status: ok`、`result.outcome: fixes_pushed`、`result.ended_by: cycle_limit`、`result.merged: false`、`cycles` 2 件なので、ループは終端。追加サイクルを開始しない。`finalize.py` によるマージもしない。`next: status` は単なる待機ではなく、終端結果の確認として扱う。

2. **Herdr のペイン名は維持する。**  
   サイクル上限は 3 章の「想定された停止」に当たる。したがって `ISSUE_PANE_LABEL` のまま。`:END` も `:Glitch` も付けない。未マージなので、Herdr task を完了扱いにはしない。

3. **ledger を閉じる。**  
   例: `--reason "cycle_limit により未マージで終了"`。以後 ledger へ追記しない。

4. **実行記録 request を書く。**  
   主な値は次のとおり。

   | キー | 値 |
   |---|---|
   | `outcome` | `"stopped"` |
   | `stops` | `[{"reason": "cycle_limit (fixes_pushed, ended_by=cycle_limit, merged=false)", "kind": "expected"}]` |
   | `pr` | `null` |
   | `review_cycles` | `2`（`status --run` の `cycles` が 2 件） |

   `outcome` が `stopped` なので、スキルの定義どおり `pr` は `null`。PR URL は最終報告に書く。  
   `review_cycles` は、スキルが「成功した `finish` の `result.cycles`」と書いており、`cycle_limit` の場合の扱いは明示されていない。ここでは観測できた 2 を記録するが、厳密な解釈は不明点として残す。

5. **Issue へ実行記録コメントを 1 回だけ投稿する。**  
   ledger を閉じた後、最終報告の前に、`$RECORD_OUT/attempt-1` へ `run_record.py post` を 1 回だけ実行する。`outcome: stopped`。投稿に失敗しても再帰的に再実行せず、`status`・`error`・保存した `paths` を報告する。

6. **最終報告を書く。**  
   - PR `https://github.com/usaturn/agent-workspace/pull/43` は未マージ
   - 修正は push 済みだが、サイクル上限に達した
   - ループ run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、ループ段階の所要時間
   - branch / worktree、Spec / Plan、残存ログの絶対パス
   - ledger を閉じたこと、実行記録コメントの outcome は `stopped`、投稿 URL
   - 関連 Issue #42 は open のまま。閉じたとは書かない
   - ペイン名は維持（未更新ならその理由も書く）
   - 続ける場合の案内: `/skill:pr-review-fix-loop https://github.com/usaturn/agent-workspace/pull/43`

   マージ済み・完了とは書かない。

---

## (J) `no_fix_needed` / `merged=true` / マージ後の Issue 更新失敗

### 起きる順

1. **ループのマージ成功を確認する。**  
   `finish=no_fix_needed`、`merged=true`、`result.cycles=2`。PR #43 はマージ済み。ここで 3 章の表に従えばペイン名を `:END` にする場面だが、直後に後続処理が失敗する。

2. **関連 Issue 更新の失敗を「予期しない障害」として扱う。**  
   finalize の後続処理の失敗なので、run を停止する。Issue 更新を成功扱いせず、実際に観測した Issue の state を報告する。マージ済みの事実は取り消さない。

3. **ペイン名を `:Glitch` にする。**  
   3 章の「マージ後に関連 Issue 更新などが失敗し、その障害で中断する場合は `Glitch` を優先する」に従う。すでに `:END` にしていた場合も、最終的には `:Glitch` に更新する。停止の報告前に rename する。rename 自体に失敗した場合は、その事実も報告する。

4. **ledger を閉じる。**  
   例: `--reason "マージ後の関連 Issue 更新失敗により停止"`。以後追記しない。

5. **実行記録 request を書く。**  
   主な値は次のとおり。

   | キー | 値 |
   |---|---|
   | `outcome` | `"merged"` |
   | `stops` | `[{"reason": "マージ後の関連 Issue 更新（finalize 後続処理）失敗", "kind": "unexpected"}]` |
   | `pr` | `"https://github.com/usaturn/agent-workspace/pull/43"` |
   | `review_cycles` | `2` |

   スキルは「マージ後の後続処理で失敗したときも `merged` とし、`stops` にその失敗を残す」としている。したがって `outcome` は `stopped` ではなく `merged`。

6. **Issue へ実行記録コメントを 1 回だけ投稿する。**  
   マージ確認直後ではなく、後続処理の失敗で run の終端が確定した後に、ledger を閉じてから投稿する。`outcome: merged`。投稿に失敗しても再帰的に再実行せず、`status`・`error`・`paths` を報告する。

7. **最終報告を書く。**  
   - PR #43 はマージ済み
   - ループ run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、ループ段階の所要時間
   - **マージ成功**と、**関連 Issue 更新が未完了**であることを分けて書く
   - Issue 更新失敗の原因、ログの完全パス、実際に観測した Issue の state
   - 実行記録コメントは outcome `merged`、`stops` に後続失敗、投稿 URL
   - ledger を閉じたこと
   - ペイン名は最終的に `:Glitch`（`:END` から変更した場合はその経緯も書く）
   - 「すべて完了」とは書かない。関連 Issue 更新が失敗したままであることを明記する

   Herdr task を completed にしてよいかは、マージ済みだが後続失敗で停止するケースについてスキルに明示がないため、**不明**として扱う。

## 変更後の回答（原文）

以下はスキル文面だけを根拠にした整理です。実際の API・Git・Herdr 操作は行っていません（存在しない結果は書きません）。

---

## (I) `--merge` / ループ `fixes_pushed` + `ended_by: cycle_limit`（未マージ）

### 起きる順の操作

1. **ループの終端を確定する。** `loop.py status --run <run_dir>` は `status: ok` / `result.outcome: fixes_pushed` / `ended_by: cycle_limit` / `merged: false`、`next` は status。5章の表で `fixes_pushed`（`ended_by: cycle_limit`）は「**未完了**。修正は push 済みだがサイクルの上限に達した」に該当する。`finalize.py` によるマージは行わない。追加の修正 push・マージ・branch 削除・admin マージも行わない。CI 待ちでも mergeable 計算中でもないので、これは**終端**（工程区切り・待機ではない）。
2. **Herdr（`HERDR_ENV=1` のとき）。** 3章の分類で「サイクルの上限」は**想定された停止**なので、ペイン名は `ISSUE_PANE_LABEL` を**維持**（`:END` も `:Glitch` も付けない。未マージなので `END` の条件を満たさない）。`herdr-agent-task` はループ開始時に設定した「PR #43 レビュー・マージ」を維持。`completed` は「完了時」の指示であり、この未完了停止では設定しない（停止時に completed にする指示は文面に無い → この点は不明として報告に含める）。
3. **ledger を閉じる。** `issue_budget.py mark --ledger "$LEDGER" --event end --reason "ループが fixes_pushed/cycle_limit で終了、未マージ"`。`end` の後に ledger へ追記しない（この run の実績はここで確定）。
4. **request JSON を書く**（`$RECORD_OUT` の外、例 `"$RECORD_SESSION/request.json"`）。主なキー:
   - `outcome`: `"stopped"`（5章「終端ごとの outcome」：`--merge` の未マージの `cycle_limit` は `stopped`）
   - `pr`: `"https://github.com/usaturn/agent-workspace/pull/43"`（作成済み未マージの停止なので必須で残す）
   - `stops`: `[{"reason": "ループが fixes_pushed / ended_by: cycle_limit で終了し未マージ（サイクル上限）", "kind": "expected"}]`（想定された停止。※`stops` は「停止の配列」で、cycle_limit を停止と見るかは文面上一意でないため、この解釈を明記）
   - `review_cycles`: `2`（`status --run` の `cycles` 配列 2 件から観測）。ただし文面の「成功した finish の `result.cycles`」には当たらない（成功した finish ではない）ため、`status --run` の観測値を使ったことと根拠を最終報告・記録に書く。この点は**不明**（literal には「finish 前の障害」の規定しかない）
   - ほか必須: `target`（`TARGET_STATE` 絶対パス）、`repository`=`usaturn/agent-workspace`、`number`=42、`ledger`（絶対パス）、`runtime`=`pi`、`model`（実際に観測したモデル ID。推測しない）、`session`（取れなければ `null`）、`tasks`（ledger で計測した主要 Task/phase の `{name, minutes}`。**ループ段階も含める**）、`resumes`（準備で数えた累計）
5. **投稿は 1 回だけ。** `run_record.py post --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"`。タイミングは**この終端で、上記 ledger の `end` の後・最終報告の前**。CI 待ち等では投稿しない。失敗しても再帰的に再実行しない。stdout と `result.json` の `status` を読み、`posted`/`already_posted` は `url` を報告に書く（`already_posted` は既存コメントの URL）。`record.json`・`comment.md` は URL 記録後に削除可、`result.json` は報告まで残す。`failed` は記録を消さず `error` と `paths` の完全パスを報告。
6. **PR 本文等の追記はしない**（PR は作成済み、ループ終了）。ボード子なら claim 解放は `planning-parallel-issues` に従う（`--merge` は「ループの finish の後、結果を状況コメントに書いてから解放」。finish が無いので扱いは**不明**、自身の所有物のみ）。

### 最終報告の内容

- 状態: **未完了**（修正は push 済み、サイクル上限で終了、**未マージ**）。
- PR URL: `https://github.com/usaturn/agent-workspace/pull/43`。関連 Issue #42 は open のまま。
- ループ: run ID、`<review_dir>/loop/<run_id>/` の**完全パス**、サイクルごとの結果（2 サイクル）、`ended_by: cycle_limit`、**ループ段階の所要時間**。
- 続ける方法（1 行）: `/skill:pr-review-fix-loop https://github.com/usaturn/agent-workspace/pull/43`（Claude Code は `/pr-review-fix-loop <PR URL>`）。※base が `main` の場合。統合用 branch ならこの案内はしない。
- 検証結果（実施済みの正式入口・終了コード・ログの完全パス）、worktree/branch、Spec/Plan の絶対パス、残存ログ・`RUN_DIR` 等の残したパス、所要時間。
- 実行記録投稿の `status` と URL（`failed` なら理由と `paths`）。
- ペイン名の更新結果: **維持（未更新ではなく意図的維持。未マージかつ想定された停止）**。`herdr-agent-task` を completed にしていない旨と、その根拠（文面に停止時の指示が無い＝不明）も書く。

---

## (J) `--merge` / `no_fix_needed` + `merged=true` → その後、関連 Issue 更新（finalize 後続処理）が失敗して停止

### 起きる順の操作

1. **マージ成功を確認した時点でペイン名を `:END` に更新**（3章の表：finalize の `merged: true` を確認した時点で `herdr pane rename "${ISSUE_PANE_ID:?}" "${ISSUE_PANE_LABEL:?}:END"`）。他 pane・focus は変更しない。
2. **finalize の後続処理（関連 Issue 更新）の失敗を、この障害による中断として扱う。** 3章の「マージ後に関連 Issue 更新などが失敗し、その障害で中断する場合は **`Glitch` を優先**する」に従い、停止報告の前に **`:Glitch`** へ rename（`:END` を上書き）。「マージ済みの事実は取り消さない」— 報告ではマージ成功と未完了の後続処理を分ける。rename 自体が失敗しても元の停止理由とマージ結果を隠さず、未更新であることも報告（別 pane を探さず再帰再試行しない）。
3. **マージのやり直しはしない。** 既にマージ済みなので `finalize.py` の再実行・追加 push・branch 削除・admin マージ等は行わない。後続 Issue 更新の再実施手順はスキル文面に無い → **不明**（利用者に状態を報告し、次の操作として示す）。
4. **ledger を閉じる。** `issue_budget.py mark --ledger "$LEDGER" --event end --reason "マージ後の関連 Issue 更新（finalize 後続処理）の失敗により停止"`。`end` の後に追記しない。
5. **request JSON を書く。** 主なキー:
   - `outcome`: `"merged"`（5章：マージ済みで後続処理に失敗した場合も `merged` とし、失敗を `stops` に残す）
   - `pr`: `"https://github.com/usaturn/agent-workspace/pull/43"`（`merged` は URL 必須）
   - `stops`: `[{"reason": "マージ後の関連 Issue 更新（finalize の後続処理）が失敗", "kind": "unexpected"}]`（3章で「予期しない障害」に分類される種類の障害。後片付け等の実行障害）
   - `review_cycles`: `2`（成功した finish の `result.cycles=2` をそのまま使う）
   - ほか必須: `target`、`repository`=`usaturn/agent-workspace`、`number`=42、`ledger`、`runtime`=`pi`、`model`（観測値、推測しない）、`session`（不明なら `null`）、`tasks`（ledger の Task/phase と分、ループ段階を含む）、`resumes`
6. **投稿は 1 回だけ**、5章の手順どおり `run_record.py post --request ... --output-dir "$RECORD_OUT/attempt-1"`。タイミングは**この終端で、ledger `end` の後・最終報告の前**。CI 待ち等ではないので待たない。失敗しても再帰再実行せず、`failed` と `paths` を報告。`posted`/`already_posted` は URL を報告。
7. **claim 解放（ボード子のとき）。** `--merge` は「ループの `finish` の後、その結果を状況コメントに書いてから解放」。finish は `no_fix_needed` で成立しているが、Issue 更新が失敗しているため解放・状況コメントの可否は**不明**（`planning-parallel-issues` の手順に従い、自身の所有物のみ扱う）。

### 最終報告の内容

- **マージ成功**（PR `https://github.com/usaturn/agent-workspace/pull/43`、`no_fix_needed`、`result.cycles: 2`）と、**未完了の後続処理**（関連 Issue #42 の更新が失敗）を分けて明記。Issue の実状態は「更新未完了、open のまま（観測した state を書く）」。
- ループ: run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、ループ段階の所要時間。
- 停止理由（後続処理の失敗）/ 現在の状態 / 実施済み検証と終了コード / 存在する worktree・branch・Spec・Plan・ログの絶対パス（と runner の残存 `retained`・`RUN_DIR` があれば完全パス）/ 次の操作（関連 Issue 更新の再実施が必要。具体手順は**不明**）。
- ペイン名の更新結果: マージ確認時に `:END`、障害中断時に **`:Glitch`**（`:END` を上書き）。rename が失敗した場合はその事実も併記。
- 実行記録投稿の `status` と URL（`failed` なら理由と `paths` の完全パス）。
- `herdr-agent-task` の `completed` 化: 「完了時」の指示であり、後続処理未完了で停止する本ケースでの扱いは**不明**（実施していない／維持した旨と根拠を書く）。

---

## 両シナリオ共通の注意（文面上の不明点）

- **`stops` の扱い**: 文面は「停止の配列」とのみ定義。(I) の `cycle_limit` を停止として 1 件入れるか空にするかは一意でない（outcome は `stopped` と明記されている）。本回答は「終端として停止 1 件（expected）」とした。
- **`review_cycles` の定義**: 「成功した finish の `result.cycles`」が原則。(I) は成功した finish が無いため、`status --run` の観測（2）を使い、根拠を報告に書く形にした（literal には不明）。
- **Herdr task の `completed`**: 「完了時」のみ規定。停止時の値は不明。
- **ペイン名の END→Glitch の順序**: 3章の表（マージ確認で `END`）と「マージ後の後続処理失敗は `Glitch` を優先」を合わせ、`END` → `Glitch` の順に更新する解釈。
