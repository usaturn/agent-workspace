# 停止・拒否箇所の対応表の分母に入っていない 83 件の照合記録（#1418）

親 [#1242](https://github.com/usaturn/agent-workspace/issues/1242) の停止・拒否箇所の対応記録（375 件）の分母に入っていない 83 項目（申し送り 8）を、同じ基準で照合した記録である。[#1418](https://github.com/usaturn/agent-workspace/issues/1418) で作った。

**83 件は不具合の件数ではない。** #1242 の 375 件の分母・達成の値は変えない。この記録と集計は親 #1242 の完了確認への申し送りであり、#1242 の完了条件を足すものではない。この記録の作成では、規則・helper・スキルの手順の変更、修正、Issue の起票、親 #1242・#1281 の更新は行っていない。

## 1. 対象と版

| 項目 | 内容 |
|---|---|
| 元の一覧 | [`b911e469` の `rerun-inventory.md`「別のボード・別の変更が足した箇所」](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L228-L338)の箇条書き 83 項目（L234–L338） |
| 調査した版（コード・文書） | main `b911e469beab8cf53c0f0752d6aa3f94b38bda67`。以下の `path:line` は、断りが無ければこの版の位置である |
| 担当 Issue・PR の記録 | 2026-11-28 に `gh` で読み取った本文・コメント・レビュー（読み取りだけ） |
| 分類の基準 | 調査した版の [`.agents/recoverable-failures.md`](../../../recoverable-failures.md) と個別手順。[`recovery-contract.md`](stop-recovery-1242/recovery-contract.md) は手がかりに使った |

### 数え方

- 箇条書き 1 項目を 1 件とする。同じコード行へのリンクでも別の項目なら別件で、1 項目が複数の分岐を含んでも 1 件である。
- `ID` は `G<グループ>-<連番>`（元の一覧の並び順）。「元の項目」は固定した版の行へのリンクと条件の短い要約で、原文は複製していない。
- 元の項目のリンクは当時の SHA（`afa8ae47`・`34588b79` など）を指す。行番号だけでは照合せず、項目の識別子（関数名・エラー名・check 名・文言）で調査した版を探し、一致しない・条件が変わって見える項目は、元の版の分岐と対象ファイルの差分・関連コミットを確かめた。
- 元の一覧の「表にある・表に無い・判断が分かれる」は過去の 22 表との関係であり、この記録の確認結果とは別である（元の一覧を参照）。
- 調査した版より後に増えた停止条件は対象にしていない。

| グループ | 由来 | 件数 | 確認した PR | 確認した Issue |
|---|---|---:|---|---|
| G1 | `loop-convergence-v1` | 29 | #1343・#1362 | #1281（#1284・#1285） |
| G2 | 司令塔の登録と自己レビュー | 21 | #1342・#1351 | #1320・#1344・#1345 |
| G3 | `claude-shell-1322-v1` | 11 | #1335・#1360・#1380 | #1322（#1325・#1326・#1368） |
| G4 | 修復のプロセスグループ | 3 | #1370 | #1074 |
| G5 | base の照合と Issue の終端 | 17 | #1392 | #1191 |
| G6 | 計画記録の照合 | 1 | #1390 | #1002 |
| G7 | ユーザー用スキルの導入 | 1 | #1389 | #921 |

G3 の元の一覧の見出しは PR #1360 だけを挙げるが、`secret_scan.py`・`workspace_ops.py` などは PR #1335、一時 clone に別の worktree が残る場合の削除拒否は PR #1380 に由来するため、確認先に含めた（項目の範囲・件数は変えていない）。

### 確認結果と引き継ぎの状態の定義

| 確認結果 | 条件 |
|---|---|
| 確認済み | 調査した版のコード・文書、または既決の判断で、拒否・継続・停止の根拠と、次に取れる操作（または正当な最終停止の条件）を裏付けられた。根拠を確認した削除済み、既決の「対応しない」「不要」の維持を含む |
| 未解決事項あり | 現行の呼び出し側・正規手順まで見て、具体的な欠けを示せる |
| 判定不能 | 対応する位置を特定できない、または根拠が足りない。理由と不足している資料を書く |

| 引き継ぎの状態 | 条件 |
|---|---|
| 引き継ぎ不要 | 確認結果が「確認済み」で、残る作業が無い |
| 引き継ぎ済み | 残る事項と、引き継ぎ先の受領または対応範囲を結び付ける記録がある（資料の種類は問わない）。追跡先や担当を挙げただけの記載は根拠にしない |
| 引き継ぎ未確定 | 残る事項があるが、上の記録が無い |

- 非 0 終了、`next_operations` の欠落、`rejection` 自体が無いこと（`rejection` は helper の任意の情報である）、元の 22 表に未掲載であることだけでは「未解決事項あり」「判定不能」にしていない。既存の `next`・`recovery`・呼び出し側・文書の正規手順で確かめた。
- 「既存の判断」の「記録なし」は、担当 Issue・PR・評価文書に、その項目の扱いを決めた記録が見つからなかったことを表す。「問題なし」の意味ではない。今回コード・文書から確かめた結果は「種類と根拠」「次に取れる操作」に書いた。
- この記録は静的な照合である。復旧の経路を実行して確かめたものではない。

## 4. 項目ごとの表

### G1: `loop-convergence-v1`（29 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G1-01 | [L234](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L234)　base 競合の取り込み後・作り直しの `start` 直後に `loop-chain-status` が `launch_mismatch` で拒否したら、その run を `finish --abort` で閉じて `--launch-from` を直して始め直す | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-02 | [L235](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L235)　終わった run に `pending_cycle_end` が残るときは、`finish --run` の案内に従わず記録を保全して止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-03 | [L236](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L236)　`cycles_used` が `max_cycles` に達して run が終端でない場合だけ `finish --abort` で終える保険 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-04 | [L237](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L237)　`run_record.py`: launch の `investigations` の形式不正・構造修正の push に SHA が無いとき `loop_json` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-05 | [L238](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L238)　`run_record.py loop-chain`: 記録する `run.json` に `pending_cycle_end` があれば拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-06 | [L239](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L239)　`loop-chain`・`loop-chain-status`: launch の ID・`previous_run_id` が連鎖と合わなければ `launch_mismatch` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-07 | [L240](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L240)　作り直した run の launch の消費サイクル数が連鎖の合計と違えば `launch_mismatch` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-08 | [L241](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L241)　構造修正の確認表が条件を満たさなければ `cycle-end` が終了コード 2 で拒否。直せなければ `--structural-fix` を外さずに止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-09 | [L242](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L242)　`launch_state.py`: 調査の状態遷移の受け付け条件を満たさないとき `LaunchStateError`（終了コード 3 または 2） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-10 | [L243](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L243)　`launch_state.py`: 構造修正の push の記録で、確認表・調査の記録・裁定が条件に合わなければ `LaunchStateError`（check structural） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-11 | [L244](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L244)　`_complete_pending_cycle_end`: 未完了の cycle-end の番号が最後のサイクルと合わないとき `record_unreadable` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-12 | [L245](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L245)　`--continue-from`・`--launch-from` の前の run に `pending_cycle_end` があれば `start` を拒否し、前の run の finish を案内 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-13 | [L246](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L246)　`--continue-from`・`--launch-from` の `--max-cycles` が前の run の元の指定と違えば拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-14 | [L247](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L247)　`--continue-from` の引き継ぎ消費が元の上限に達していれば cause `limit` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-15 | [L248](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L248)　`--launch-from` は `--issue-number` が無ければ拒否。`--continue-from` との併用も拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-16 | [L249](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L249)　`cycle-begin`: `cycle_limit.effective` と起動全体の消費で上限に達していれば cause `limit` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-17 | [L250](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L250)　確認済みの一覧（`verified/<HEAD12>.json`）が読めない・形や HEAD が違うとき check `verified_inputs` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-18 | [L251](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L251)　`tally`・`investigation` が run の終了後や計画の段階のサイクルが無い順序で呼ばれたら state で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-19 | [L252](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L252)　launch の無い旧 run への `tally`・`investigation`・構造修正の push を `launch_missing` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-20 | [L253](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L253)　`tally` の `--decisions` の JSON の形・`reviewed_head`・`pr` が合わなければ check `decisions` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-21 | [L254](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L254)　調査の準備物・`result.json`・`verdict.json` が通常ファイルでない・読めない・形が違うとき拒否（状態は変えない） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-22 | [L255](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L255)　`investigation` の `--mark` の値・`--evidence`・`--reason` の不備を拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-23 | [L256](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L256)　`cycle-end` で、処理すべき調査（pending・launching・running）が残れば `investigation_unresolved` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-24 | [L257](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L257)　`cycle-end`: 必須の Fix を数えられない、または初回調査の判定を通らずに push したとき `launch_skipped`（終了コード 4） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-25 | [L258](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L258)　`--structural-fix`・`--structural-commit` の指定、commit の順序、確認表の不備を check `structural` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-26 | [L259](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L259)　`--extension-evidence` のファイルが通常ファイルでない・形が合わなければ check `extension_evidence` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-27 | [L260](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L260)　`_apply_cycle_extension`: 延長の条件を満たさなければ上限を延ばさず `not_extended_reason` を返す | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-28 | [L261](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L261)　`finish --abort` の形の照合を、どの書き込みよりも前に行い、外れたら check `abort_format` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G1-29 | [L262](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L262)　review-fix-planning: 調査の起動の有無が分からない（`reconcile_launch`）とき、痕跡や停止・保全を確かめられなければ止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G2: 司令塔の登録と自己レビュー（21 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G2-01 | [L266](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L266)　`controller_runtimes.py`: 司令塔の runtime が未登録なら `ControllerError`（`resolve` は終了コード 2） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-02 | [L267](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L267)　司令塔のモデルが空・`unknown` なら `ControllerError` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-03 | [L268](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L268)　司令塔のモデルがほかの runtime の未観測の値（`-unobserved`）なら `ControllerError` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-04 | [L269](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L269)　`review_records.py`: `planner.runtime` が `unknown`・形が不正なら記録の検査で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-05 | [L270](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L270)　`review_source_identity.py`: 司令塔自身の来歴の候補一覧に、対のレビューファイルや一致する実行記録が無いとき `ValueError` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-06 | [L271](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L271)　司令塔自身のレビューファイルに有効な `reviewer.model` や一致する実行記録が無いとき `ValueError` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-07 | [L272](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L272)　司令塔自身の来歴の成果が、runner 欄の無い成功した実行記録と一致しなければ `ValueError` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-08 | [L273](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L273)　`validate_controller_self_pair`: 司令塔の来歴でない候補一覧、model 不明、成果が読めない、一致する記録が無いとき拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-09 | [L274](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L274)　issue-to-pr: 未登録の司令塔、自己レビュー非対応の司令塔への `self` の割り当ては、worktree・claim・PR の前に条件 4 で止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-10 | [L275](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L275)　pr-review-fix-loop: `start` の config・`check-options` の拒否が指定どおりなら、担当を切り替えず条件 4 で止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-11 | [L276](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L276)　司令塔自身の自己レビューの成果が、実行記録との一致を欠くとき reuse の拒否と同じく止める | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-12 | [L277](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L277)　pr-review-fix-loop: 未登録の司令塔は自分で登録せず止まる。自己レビュー非対応は再開のコマンドを案内して止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-13 | [L278](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L278)　`check_controller`: `--controller-runtime` の名前の形が不正なら stage `arguments` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-14 | [L279](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L279)　`controller_runtimes.resolve` の `ControllerError` を終了コード 2・`arguments` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-15 | [L280](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L280)　自己レビュー非対応の司令塔に `self-review` の `self` を割り当てたら stage `config` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-16 | [L281](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L281)　`review_run.py`: `--self-review-planning` の呼び方が不正なら `fix_invocation` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-17 | [L282](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L282)　司令塔自身の自己レビューの `--model-name` が不正・観測元が矛盾するとき `invocation.model_name` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-18 | [L283](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L283)　PR 修正ループのロックが指す run・司令塔の runtime・サイクルの状態・記録の形が合わなければ拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-19 | [L284](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L284)　planning が検査済みの v2 でない、1 回枠の証跡や `roles.json` が条件に合わなければ `prepare` を拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-20 | [L285](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L285)　`--self-review-owner` を `--self-review-planning` なしで渡すと拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G2-21 | [L286](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L286)　自己レビューの保存・後片付けの後に実行記録を success に確定できなければ、公開先を戻して check `complete.run_record` の拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G3: `claude-shell-1322-v1`（11 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G3-01 | [L290](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L290)　`secret_scan.py`: Gitleaks の非 0 終了・起動不能、事前の `git log` の失敗・標準エラーで `ScanFailed` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-02 | [L291](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L291)　`commit-scan`: linked worktree の root でない、`.gitleaksignore` がある、base を 1 行に決められない等で終了コード 2 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-03 | [L292](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L292)　`body-scan`: 本文のパス・所有者の不備で終了コード 2、検査の失敗・検出で `ScanFailed` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-04 | [L293](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L293)　`workspace_ops.py route`: 絶対パスでない、`-` で始まる、`tools.workspace` の失敗、`TOOL_ROOT` 以外からの実行で終了コード 2 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-05 | [L294](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L294)　`assert-working-root`: cwd が登録先の linked worktree の root でなければ終了コード 2 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-06 | [L295](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L295)　担当への依頼文に、シェルのコマンドが拒否・承認待ちになったら別の方法で実行せず報告する規則を足した | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-07 | [L296](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L296)　review-fix-planning: reproduction worktree の後片付けが拒否されたら、`--force` などに切り替えず残して報告 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-08 | [L297](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L297)　review-fix-planning `execution.md`: `LAND_ROOT` はエージェントが消さず、保持して完全パスを報告 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-09 | [L298](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L298)　review-verify: 隔離 worktree の後片付けで、一時 clone に別の worktree が残る・拒否されたときは消さずに残して報告 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-10 | [L299](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L299)　`tools/workspace/git.py`: `GIT_DIR`・`GIT_WORK_TREE`・`GIT_COMMON_DIR` が環境にあれば拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G3-11 | [L300](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L300)　`origin_url`: origin の設定を読めない・解析できない・1 つに決められない・未設定のとき拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G4: 修復のプロセスグループ（3 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G4-01 | [L304](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L304)　`interrupted_repair`・`resources` の停止確認で、修復のプロセスグループの停止を確かめられなければ、ロックと資源を残して止まる | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G4-02 | [L305](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L305)　修復コマンド・probe の期限切れ後にプロセスグループの停止を確かめられないとき `ProcessStopUnconfirmed`（`interrupted_repair`） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G4-03 | [L306](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L306)　`finish`: 停止未確認の資源や結果の無い修復・probe があるとき、ロックを保持して recover へ案内 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G5: base の照合と Issue の終端（17 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G5-01 | [L312](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L312)　作り直しで前の `merge-target.json` が読めない・base が無いと `start` を拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-02 | [L313](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L313)　前の run が照合先を持つのに、`--launch-from` と同じ `--merge-into` を指定しないと拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-03 | [L314](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L314)　空の `--merge-into`、または `--issue-number` なしの指定を拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-04 | [L315](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L315)　PR の base が `--merge-into` と違えば、run の作成前に拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-05 | [L316](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L316)　照合先のローカル記録を書けなければ `start` は成功せず、ロックを解放して `internal` を返す | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-06 | [L317](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L317)　issue-to-pr: `start` の `merge_into` が `BASE` と違えば、その run を中止して始め直す | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-07 | [L318](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L318)　base-conflict: 記録した base と PR が違えば取り込み・push をしない（条件 3） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-08 | [L319](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L319)　base-conflict: push 直前に同じ不一致があれば push せず、未公開と照合して戻す（条件 3） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-09 | [L320](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L320)　`finalize.py`: 照合先が読めない・通常ファイルでない・形式不正・別の PR なら `gh` を呼ばず終了コード 2 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-10 | [L321](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L321)　`finalize.py`: PR の base が照合先と違えば `base_mismatch`（マージ後なら Issue を更新しない） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-11 | [L322](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L322)　照合先があるとき `mergeCommit.oid` を確認できなければ `merge_unconfirmed` の読み取り待ち | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-12 | [L323](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L323)　マージ後の base の先端・compare の読み取りが失敗すれば `record_unconfirmed` | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-13 | [L324](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L324)　compare が `identical`・`ahead` でなければ `merge_not_in_base`（Issue を更新しない） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-14 | [L325](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L325)　issue-to-pr: 照合先があるのに `merge` が無い・`merge.base` が `BASE` と違えば、記録・close を行わない | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-15 | [L326](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L326)　ボードの子の終端で claim を失っていれば、対象 Issue の記録・close を行わない | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-16 | [L327](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L327)　対象 Issue への記録・close に失敗したら、マージと分けて記録し、不明な書き込みは照合してから判断 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
| G5-17 | [L328](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L328)　issue-followup-after-merge: 追加 PR の base が `main` 以外なら `--merge` を適用しない（オプションの不適用） | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G6: 計画記録の照合（1 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G6-01 | [L334](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L334)　`loop.py`: 通常の `planning.json` が読めない・判断の記録と不一致・v2 の `decide` が無ければ `planning_incomplete` で拒否 | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |

### G7: ユーザー用スキルの導入（1 件）

| ID | 元の項目 | 調査した版での位置・状態 | 種類と根拠 | 次に取れる操作 | 既存の判断と引き継ぎ | 確認結果 |
|---|---|---|---|---|---|---|
| G7-01 | [L338](https://github.com/usaturn/agent-workspace/blob/b911e469beab8cf53c0f0752d6aa3f94b38bda67/.agents/skills/issue-to-pr/evals/integration-1261/rerun-inventory.md#L338)　modern-web-guidance の導入の失敗・導入後の検査の不合格で、Dev Container のセットアップを失敗にする | （未記入） | （未記入） | （未記入） | （未記入） | （未記入） |
