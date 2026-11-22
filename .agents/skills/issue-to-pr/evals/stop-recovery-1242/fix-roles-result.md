# fix-roles-result: レビュー修正の担当の結果の受け取り

- 対象の版: PR の head（PR の作成後に司令塔が本文に書く）
- 作業の起点（`origin/main`）: `44baa3069c96da1224726b934aafdf340cda7632`
- [付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 担当する付録の ID（11 箇所）: C-16・C-17・C-18・C-19・C-20・C-21・C-22・C-23・C-24・C-25・C-26

## 対応表

位置は Task 3 後の版 `9717ca19dec7e3a803914e90d881e63f47fba4d4` を指す。`run_roles.py`・`cleanup_roles.py`・`execution.md`・`SKILL.md`・`test_run_roles.py` は review-fix-planning の [`scripts/run_roles.py`](../../../review-fix-planning/scripts/run_roles.py)・[`scripts/cleanup_roles.py`](../../../review-fix-planning/scripts/cleanup_roles.py)・[`references/execution.md`](../../../review-fix-planning/references/execution.md)・[`SKILL.md`](../../../review-fix-planning/SKILL.md)・[`tests/test_run_roles.py`](../../../review-fix-planning/tests/test_run_roles.py)、`review_identity.py` は pr-review の [`scripts/review_identity.py`](../../../pr-review/scripts/review_identity.py)、`dispatch.py` は review-verify の [`scripts/dispatch.py`](../../../review-verify/scripts/dispatch.py) を指す。枝番の括弧内は元の付録の ID である。

- **受け取りと記録:** 司令塔は `roles.json` の `self_review`・`rejection`、標準出力の `rejection`・`supplemented`・`runner_attachment` を読む。`next_operations` は条件付きの操作であり、停止・保存・帰属・監査・隔離・利用者の指定を確かめてから選ぶ。拒否された検査と影響する前段の検査をやり直して元の工程に戻る。終了コード 0 はレビュー合格ではない（`execution.md:153,175-177`、`SKILL.md:123-129`）。表の番号は[最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)を指す。
- **成果の照合:** 補い・再回収には、同じ試行の実 `request.json`、成功した実行記録、対象 PR・`source_head`・`revision`、レビュー本文と候補一覧の帰属・パス・SHA-256 の一致が必要。照合して補うのは報告の写しだけであり、元の報告、指摘、判定、保存済み成果は書き換えない。照合に通っても batch 全体の停止・監査、未照合の成果、`sensitive_paths` を確認する（`run_roles.py:614-704,715-734,791-805`、`execution.md:171-175`）。
- **出し直しの範囲:** `execution.md:203-210` の第 1 段は現行の補い・再回収・割り当て済み `fallback`・未起動と判定された run の復旧。第 2 段は予約 1 件のまま、同じ実担当・phase 名・`revision` で保存済み成果の報告だけを出し直す場合で、起動と元の試行への照合の経路が未実装。第 3 段はレビュー・確認自体のやり直しで、別モデル・別 HEAD・別 phase 名を含めて認めない。外部担当の失敗を司令塔の `self` で埋めない。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-16 | `run_roles.py:808-850,892-934` が外部 implement の失敗と、停止済みの試行で進んだ HEAD があればその commit を返す | 報告の未回収・形式不備（`response_failed`・`invalid_result`・`missing_result`）。実装の有無とは別 | 実 Request/Result・停止・試行の HEAD と `revision` の差分、`rejection.errors`・`preserved`、同じ `signature` の履歴 | 司令塔: A で使える commit を取り込み、無いか不足なら `rejection.errors` 全件・必要な報告項目・原文の保存先・再利用する commit・残作業を伝えて `run_roles.py --phase implement` を `implement-<n+1>` に再依頼。機械的な再依頼は `signature` ごとに 1 回。その後は方法を変えるか、担当を固定しておらず条件を満たす場合だけ引き取る | 対象差分・採用した Fix・関連検証、再依頼の結果を照合 | 安全に取り込め、採用した Fix と検証がそろえば自己レビュー・修正確認へ | 1: 方法を変えても無進捗で別の是正がない。4: 固定した担当が失敗を繰り返し、固定を守ったまま解消できない | `run_roles.py:808-850,875-974`、`execution.md:80-87` |
| C-17a（C-17） | `run_roles.py:511-537,1101-1105` の役割別検査で runner が `invalid_result` とする | 外部 self-review・fix-check の payload がその役割の形でない | 試行の実 `role`・最終応答・runner の状態・割り当て済み `fallback` | runner が割り当て済み `fallback` を試す（`tools/agent_runner/runner.py:181-190,498-521`）。無い・尽きた外部 self-review は C-17b の再回収を試す | fallback の役割別検査の後、self-review の成果照合または fix-check の `accept` | 回収でき、受け取りの検査が通れば元の工程へ | なし（回収できなければ役割に応じて C-17b・C-17c） | `run_roles.py:511-537,1101-1105`、`execution.md:169,181-183` |
| C-17b（C-17） | `run_roles.py:554-575,614-646,688-693` が報告の失敗を残しつつ `self_review[].recovered` に再回収の根拠を記録できる | 外部 self-review の `response_failed`・`invalid_result`・`missing_result`（JSON の代わりに作業報告を返した場合を含む） | agy 以外、最後の試行と役割の結果が対象の失敗、終了コード 0、全試行停止、`outside_changes` なし、実 `request.json` が読めて `status` の明示なし、成果の照合根拠 | `run_roles.py` が最後の試行の実行記録から再回収する。司令塔は `recovered` を記録する。新しい担当は起動しない | 成功した記録と成果の組を照合し、`status` を補えることと C-24・漏えいの検査を確認 | 受理され、他の回収・停止・監査も通れば元の工程へ | なし（再回収できる場合）。5: agy や証拠を照合できない保存済み成果に第 2 段の経路がない。4: 未保存でやり直しが必要 | `run_roles.py:554-575,614-704,791-805`、`execution.md:173-175,183,205-210`、`SKILL.md:129` |
| C-17d（C-17） | `run_roles.py:556,650-664` では最後の試行だけが再回収候補で、先行試行の未照合成果が検出される | 一次担当がレビューを保存して報告を壊し、`fallback` も成果を残さず失敗した | 試行順と各結果、先行試行の保存先・成果の provenance、最後の試行に成果がないこと | `run_roles.py` は先行試行から再回収せず、C-24 の検査で拒否し成果を保全する | 残った成果の帰属と `preserved` を確認。後続では元の試行の依頼・記録・成果との照合が必要 | 今の版ではこの先行試行の成果を使って続けない | 5: 先行の試行の報告を再回収する経路がない | `run_roles.py:554-575,650-664,712`、`execution.md:173,184` |
| C-17c（C-17） | `run_roles.py:1111-1113,1137-1165` は再回収を外部 self-review に限り、fix-check は実結果の receipt を作る | 外部 fix-check の報告が最終応答に載らず、確認結果の別の保存経路がない | 最終応答・runner の状態・`fix-check-receipt/dispatch.json` の `batch` | 司令塔は失った結果を補わない。payload が渡った場合の形式の不備は既存の `accept` が扱う（`dispatch.py:475-480,533`、補正の経路は verify-accept #1259） | 到着した結果は `accept` の範囲・内容・形式の検査へ。未回収なら元の依頼に結び付く結果の保存と照合が必要 | `accept` で修正確認の成果が受理できる場合だけ取り込みへ | 5: 第 2 段に必要な保存・再回収の経路がない。4: 確認のやり直しは 2 回目になる | `execution.md:185,205-210` |
| C-18a（C-18） | `run_roles.py:787-805,917-926,1137-1146` が停止未確認を診断し、回収成功にしない | self-review phase の試行が止まったと確定できない | 全 `attempt.stop_confirmed`、終了・生存の観測、`cleanup_roles.py:171-212` が返す `retained` と実体 | 司令塔は再依頼・引き取り・登録解除をせず、`retained` の worktree を保全して停止を確かめ直す（後片付けは fix-roles-setup の範囲） | 全試行の停止・所有・監査・保存の状態 | 停止を確かめ、回収済みの成果が検査を通るか、原因に合う別の正規の操作がある場合のみ | 3: 停止を確かめられず二重実行や他者の作業の破壊を防げない | `run_roles.py:917-926`、`execution.md:177,186` |
| C-18b（C-18） | `tools/agent_runner/runner.py:455-462` の `timed_out`・`interrupted` を `run_roles.py:892-916` が診断する | 期限切れまたはホストによる中断 | runner の状態・全試行の停止、利用者の中止指示の有無、成果の保存記録と実体 | 司令塔は停止を確かめ、保存済みなら出し直しの第 2 段、未保存なら第 3 段。利用者の中止なら再開しない | 保存済みなら元の依頼・実行記録・成果の組を照合できるか判定 | 現行の対象となる再回収の失敗状態ではないため、この試行の成果をそのまま採用しない | 5: 保存済みでも第 2 段の経路がない。4: 未保存でやり直しが必要、または利用者が中止 | `run_roles.py:875-926`、`execution.md:187,203-210` |
| C-18c（C-18） | `run_roles.py:852-864` は未実施を確認できる場合に限って `--recover-from` を案内する | `launch_failed`。担当が実際に起動したかは状態名だけで決まらない | 予約の証跡、出力先の試行、起動の観測、既存の `_recover_review` の判定（`run_roles.py:388-418`） | 司令塔は未起動なら `run_roles.py --phase self-review --recover-from <artifact_dir>` を使う。拒否された場合の起動の有無の見分けは fix-roles-setup #1257 | helper による未実施の判定、元の予約・依頼と新しい出力先、復旧後の結果の通常検査 | 担当を起動していないと helper が判定し、1 件の予約のまま復旧できる場合 | 5: 未起動・起動済みを区別して復旧可否を確定できる経路がない | `run_roles.py:852-864`、`execution.md:188,205` |
| C-18d（C-18） | `tools/agent_runner/runner.py:145-156,455-462` が `awaiting_authentication`・`awaiting_approval` を区別し、`run_roles.py:892-916` が状態を返す | 人が認証または承認を行う必要がある可能性 | runner の診断、人の操作が済んだ観測、停止と起動の有無 | 司令塔は人の操作が済んだか再観測する。済んでも再起動は C-18c の条件に従う | 認証・承認と、既存の未起動判定を再確認 | 人の操作が済み、起動済みの試行を重ねずに復旧できる場合 | 2: 人の操作が実際に必要で委任内で解消できない。5: 解消後も起動の有無を判定できず正規の復旧経路がない | `run_roles.py:875-916`、`execution.md:189` |
| C-19 | `run_roles.py:798-805,953-956` が空でない `outside_changes` を診断し、終了コード 1 にする | 保護対象の checkout の変化、または監査できない登録。書き手は診断だけでは不明 | `outside_changes`・`checkout_audit`、対象 checkout の状態・変更元・所有 | 司令塔は成果を採用せず保全し、自分の操作の取り違えと確認できた場合だけ訂正する | 停止・所有・変更元と checkout の監査、訂正が影響する検査 | 他者の変更を壊さず監査を再確立でき、元の検査が通る場合 | 3: 所有・変更元を確かめられず監査できない | `run_roles.py:953-956`、`execution.md:177,190` |
| C-20 | `run_roles.py:1114-1124` が fix-check の staging と起動前の snapshot の差を記録し、`review_staging` を保全対象に載せる | 外部担当が直接書いたか別の書き手が変更した | 起動前 snapshot・現在の staging・`review_changes`、停止と書き手 | 司令塔は消さず保全し、`accept` に渡さず書き手を確かめる | 所有・書き手と保存先監査、起動前 snapshot との照合 | 誤認を訂正してもとの結果が無変更と確認でき、`accept` の検査が通る場合のみ | 3: 書き手・監査を確定できない。4: 自分の担当の変更でも確認の作り直しは 2 回目になる | `run_roles.py:957-959,1122-1124`、`execution.md:191` |
| C-21a（C-21） | `run_roles.py:623-641,685-704` が agy 以外の外部 self-review の補いを照合し、`supplemented` に根拠を残す | binding・PR・HEAD・成果のパス・`active_findings` の写し違い | 元の payload、同じ試行の実行記録・依頼、本文と候補一覧の実体・件数 | `run_roles.py` が実行記録に根拠のある欄だけを補う（A） | 補った欄と成果の組を再検査し、本文・一覧と件数が一致することを確認 | 受理された `payload` と `supplemented` を司令塔が確認し、元の工程へ | なし（写し違いでなく成果が別なら C-21b） | `run_roles.py:623-641,685-704`、`execution.md:171,192` |
| C-21b（C-21） | `run_roles.py:634-637,710-713` が照合の問題と保全対象を返す | 写し違いでなく実際に別の依頼・試行・HEAD の成果 | 実依頼・実行記録・候補一覧の provenance、対象 PR と両 HEAD、対のハッシュ | `run_roles.py` は拒否し、司令塔は `preserved` を保全して付け替えない | 対象の依頼・試行・HEAD と保存成果の帰属を照合 | 別の成果は使わない | 4: 正しい成果を得るには枠を超えてレビューをやり直す必要がある | `run_roles.py:634-637,710-713`、`execution.md:193` |
| C-21c（C-21） | `run_roles.py:666-682` は agy の必須照合に `status` 以外の補いを渡さない | agy の報告の `status` 以外の欄の写し違い | 元の payload、補いの候補、実 `request.json`・init 観測・保存成果と必須照合の診断 | `run_roles.py` は `status` の補いだけで必須照合し、なお一致しなければ保全し記録する（loop と同じ扱い） | 元の試行の必須照合。後続では報告の出し直しと依頼・記録・成果との照合が必要 | 現行の必須照合に反する欄が残る成果は使わない | 5: 第 2 段の正規の出し直しと照合の経路がない | `run_roles.py:666-682,707-713`、`execution.md:171,194,206-207` |
| C-22 | `run_roles.py:666-682,707-713` が agy の必須照合の診断を残す | 同じ試行の成功・停止や init の観測、試行の worktree、`request.json` の帰属を確かめられない | `review_identity.py:77-98,113-149,191-202` が使う実依頼・試行ディレクトリ・init の model/session・保存成果 | `run_roles.py` は観測を補正で作らず拒否し、司令塔は成果と診断を保全する | 同じ試行の必須照合。既存の agy の一致・不一致のテスト（`test_run_roles.py:811,888`） | 必須の観測・帰属がそろって照合を通った場合だけ | 3: 観測や実依頼を照合できず停止・所有・監査を確保できない | `run_roles.py:666-682,707-713`、`execution.md:171,195` |
| C-23 | `run_roles.py:540-551,614-633` が報告または planning から保存先を確定し、できなければ拒否する | `review_file` の欠け、または許可された PR の保存先の外を指す | 報告のパス、対象リポジトリと PR 番号、planning の親の親、実行記録の成果パス | `run_roles.py` がこの PR の `REVIEW_DIR` を決め、実行記録から補える場合だけ補う。決まらなければ拒否して保全する。agy の必須照合にはパスの補いを渡さない | PR の保存先の境界、本文と一覧のパス・ハッシュ、実依頼への帰属 | 正規の保存先と成果の組が確定して照合を通れば受け取る | なし（補えた場合）。5: 正規の保存先や成果を確定できず照合に戻す経路がない | `run_roles.py:540-551,614-637`、`execution.md:171,196` |
| C-24 | `run_roles.py:650-664` が各保存先で未照合の成果を検出し、補い・再回収が通っても拒否する | ランタイムを問わず、失敗した試行が未照合の成果を残した | 全試行の payload・保存済み成果の provenance、照合した試行と成果の対 | `run_roles.py` は照合済みの対だけをその試行の検出分から除き、残りは `preserved` に保全する | 全試行と全保存先で未照合成果がないこと。`test_run_roles.py:1105` は補いが通っても残存成果で拒否することを確認 | 照合済みの対以外に未照合成果がなければ受け取る | 5: 未照合成果の再照合、または全件収集から外す正規の経路がない | `run_roles.py:650-664,712`、`execution.md:173,197` |
| C-25a（C-25） | `run_roles.py:511-514,623-641,685-693` が `status` 欠落を直ちに形の失敗とはせず、根拠のある補いを記録する | 成功した報告の写しに `status` が欠けている | `cleanup: success` かつ `reason` が無い（null を含む）、成功した実行記録と同じ試行・成果の対（`review_identity.py:725-735,780-836`） | `run_roles.py` が条件を満たす場合だけ `status` を補う（A）。agy の場合も必須照合は省かない | 補った `status` と成果の照合、未照合成果・監査の検査 | 成果が受理され、司令塔が `supplemented` を確認して元の工程へ | なし（補える欠落の場合） | `run_roles.py:511-514,623-641,666-682,685-693`、`execution.md:198` |
| C-25b（C-25） | `run_roles.py:511-514,623-637,734-745` は `status: failed` を役割の形として受けるが、受理の照合では拒否する | `complete` の拒否・後片付けの失敗などの明示された失敗 | 原文の `status`・`reason`・`cleanup`、実行記録、保存済み成果と残存パス | `run_roles.py` は成功に補わない。司令塔は後片付けだけの失敗で保存済みなら第 2 段、未保存なら第 3 段として扱う | 保存済みなら後片付け以外が完了した証拠と成果の組、残存パスを確認。報告が欠けても記録が後片付け失敗なら再回収しない（`test_run_roles.py:1050`）。未保存なら成功にする根拠がないことを確認 | 報告を成功に書き換えて続けない | 5: 後片付けだけ失敗した保存済みレビューを照合する経路がない。4: 成果が無く、やり直しが必要 | `run_roles.py:623-637,734-745`、`execution.md:199,209-210` |
| C-26 | `run_roles.py:760-784,1273` は受理後の追記失敗を `runner_attachment` に出し、それだけでは受理を覆さない | 実行記録への runner 観測の追記に失敗した | 標準出力の状態、`roles.json` の理由、同じ `self-review-result.json` と実行記録 | 司令塔が原因を調べ、同じファイルが残っていれば `review_run.py attach-runner` を 1 回だけ再実行。ファイルを作り直さず、同値は `unchanged`、異なる値を上書きしない | `attached`・`unchanged`・失敗の診断と同じ試行への帰属を確認 | 追記できなくても受理は維持し、観測を要する再利用の照合では止まることを記録して元の工程へ | なし | `run_roles.py:760-784,1273`、`execution.md:221-231`、`SKILL.md:129` |

## 追加の箇所

この表の位置も Task 3 後の版 `9717ca19dec7e3a803914e90d881e63f47fba4d4` を指す。起点版の不備と実装後の観測を区別して記す。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fix-roles-result-1 | 起点版では agy 以外の外部 self-review を照合しなかった。実装後は `run_roles.py:715-734` が全外部 self-review を照合する | agy 向けの必須照合だけが入口になっていた | 実担当の runtime、試行と payload、成果の組、S2・S3・S6 | `run_roles.py` が C-21・C-23〜C-25 の照合を行い、司令塔は `self_review` から受け取る | 対象 PR・両 HEAD・binding・成果の組と監査を検査 | `accepted` で他の回収条件も満たせば元の工程へ | なし（照合で拒否された場合は個別の原因で判定） | `run_roles.py:577-750`、`execution.md:107,171-175` |
| fix-roles-result-2 | 起点版では `run_workflow` に `payload_check` を渡さなかった。実装後は `run_roles.py:1101-1105` が self-review phase にだけ渡す | runner はその役割の最小の形を区別できなかった | 実 `role` と最終応答、S4 の並行した 2 試行と RF5 の implement | runner は役割の形を確かめ、合わなければ C-17a の割り当て済み `fallback` へ。implement に役割別検査を追加しない | 並行試行でも実 `role` の形を使い、回収した結果は役割ごとの正式な検査へ | 結果の形と受け取りの検査が通れば元の工程へ | なし（回収不能の場合は C-17b・C-17c） | `run_roles.py:511-537,1101-1105`、`execution.md:169` |
| fix-roles-result-3 | 起点版では拒否の理由が最初の 1 件で標準出力になかった。実装後は `run_roles.py:875-974,1122-1135,1271-1273` が全件を出す | 既存の `review_identity` の要約だけでは、試行・成果・監査の問題をまとめて読めなかった | `roles.json` の試行・照合結果と標準出力の `rejection` の対応、S1・S4・S6・RF3 | helper が `errors` 全件、`preserved`、条件付きの `next_operations` を返す。司令塔は全件を切り分け、該当する取り込み・再依頼・`--recover-from`・安全確認後の `cleanup_roles.py` を選ぶ | 選んだ操作の条件を満たすことと、拒否された検査・影響する前段の検査を確認 | 失敗原因を解消できた操作から元の工程へ | なし（診断を出すこと自体は終了理由ではない） | `run_roles.py:824-974,1122-1135,1271-1273`、`execution.md:175-177`、`SKILL.md:124-129` |
| fix-roles-result-4 | 起点版では外部 self-review の受け取り時に batch 全体の `sensitive_paths` を確認しなかった。実装後は `run_roles.py:722,647-649,949-952` が先行試行を含めて検出・記録する | 最後の試行の結果だけでは先行試行や他の役割が残した漏えいの疑いを排除できない | batch の全試行の `sensitive_paths`、所有・隔離・公開範囲の観測 | helper は受理せずパスを保全する。司令塔は公開せず隔離し、機密情報を除いた診断で再検査する | 隔離・監査と全試行の漏えいの疑い、受け取りの検査 | 正規の隔離と再検査で疑いを解消できた場合だけ、原因に合う操作に戻る | 3: 隔離と再検査でも漏えいの疑いを解消できない | `run_roles.py:647-649,707-731,832-833,949-952`、`execution.md:173,200` |

## 行動比較・確認の結果

以下は司令塔が実施した Task 4 の確認。確認した版は、変更前 `44baa3069c96da1224726b934aafdf340cda7632`、変更後 `cec7474126daf46076df874795dd7806b0fa9e82`（コード。文書は `9717ca19dec7e3a803914e90d881e63f47fba4d4`）。外部の担当・GitHub は起動・書き込みせず、fake の担当（`FakeAdapter` と `sys.executable` の program）・一時 Git リポジトリ・テスト用の親 main worktree で再現した。シナリオの実行に使ったコードはリポジトリに入れていない（AGENTS.md のテストの採用基準）。

### 1. fake の担当での変更前・変更後（各 1 回）

| シナリオ | 変更前 | 変更後 |
| --- | --- | --- |
| S1 外部 implement が commit を作り、JSON の代わりに作業報告を返す | 終了コード 1、`response_failed`。理由・commit の出力なし | 終了コード 1。`rejection.errors` に `runner.state`（結果と試行）、`preserved` に `attempt_commit`（試行の HEAD の完全な SHA）・`attempt_dir`・`roles_json`、`next_operations` に取り込み・`run_roles.py --phase implement` の再依頼・`cleanup_roles.py` |
| S2 外部 self-review（pi）が `status` の無い payload と、試行に結び付いた実行記録・成果の対を返す | 終了コード 0。照合なしの success（司令塔の手作業に任される） | 終了コード 0。`self_review[].verdict: accepted`、`supplemented` に `status`（根拠 `run_record`）、標準出力の `supplemented` |
| S3 外部 self-review が余分なキー（`note`）を持つ payload を返す | 終了コード 0（照合なし） | 終了コード 0、`accepted`、補った欄なし（余分なキーは照合に使わない） |
| S4 両方の役割が外部。fix-check が self-review の形の payload、self-review が作業報告の object を返す | 両方とも runner の `success` | 両方とも runner の `invalid_result`（役割ごとの `payload_check`）。`rejection` に全件（`run()` を直接呼ぶため終了コードは記録していない） |
| S5 外部 self-review（pi）がレビューを保存し実行記録は `success`、最終応答に JSON が無い（`response_failed`） | 終了コード 1。`--recover-from` は試行があるので使えず、続ける経路なし | 終了コード 0。`recovered` で受け付け（補った欄 12 件、新しい担当は起動しない）。runner の観測（`response_failed`）は書き換えない |
| S6 外部 self-review（pi）が `status: failed` を報告する（成果なし） | 終了コード 0・`success`（失敗の報告が成功として返る。表に出ない失敗） | 終了コード 1、`rejected`、`rejection` に全件 |

追加で確認した点（Review Focus）:

1. 役割の取り違え: S4 で、並行の 2 試行がそれぞれ自分の役割の形で検査された（両方 `invalid_result`）。正しい形は S2・S3・S5 と既存のテストで通る。
2. `response_failed` でも `status: success` の payload が残る試行（RF2。実行記録は `failed`）: 変更後は `rejected`（`problems` の欄 `state`・`preserved`）。試行の payload を照合の入力にしない。
3. 保存後に成果が書き換えられた再回収（RF3）: 変更後は `rejected`（binding・HEAD・成果・`run_record` の問題を全件）。
4. `self` の役割（RF4）: 変更前と同じ（`self_prompts` に両方、receipt の `state: self`、`rejection` は null）。
5. implement の phase（RF5）: 変更前は `payload_check` を渡さない、変更後は `None` を渡す（検査しない）。S1 で試行の commit が `preserved` に出る。

実行に使ったファイル: `/workspaces/agent-workspace/tmp/agents/issue-1256-verify.q0aimzzt/scenarios/test_scenarios.py`（21 件、終了コード 0）。結果: `/workspaces/agent-workspace/tmp/agents/issue-1256-verify.q0aimzzt/results/*.json`。

### 2. #1197 の run の候補一覧と確認済み一覧の不備

正式な validator（`.agents/scripts/review_findings.py` の `validate_document`）に、検査を通る文書を 1 か所だけ変えて通した。

| 不備 | validator の結果 |
| --- | --- |
| 候補一覧の `result_kind.value: "docs"` | `findings[0].result_kind.value: must be one of "stop", "wrong_result", "safety", "performance", "maintainability", "documentation", "other"` |
| 候補一覧の文字列の `failure_scenario` | `findings[0].failure_scenario: must be an object` |
| 確認済みの一覧の `verdict: confirmed` と `missing_checks` | `findings[0].missing_checks: allowed only when verdict is unverified` |
| 確認済みの一覧の `safety_path: null` | `findings[0].safety_path: must be an object` |

`execution.md` の「担当の結果の受け取りと形式の不備」の表（`self` と外部の担当）で、4 件とも同じ原則（一意な写しだけ A、判定・確認の内容は書いた担当が正式な検査に通す、外部の失敗を司令塔の `self` で成功にしない）になっていることを照合した。

### 3. 文書の行動比較（`superpowers:writing-skills`）

変更前・変更後の `SKILL.md` の 5・`execution.md`・`.agents/recoverable-failures.md` だけを根拠に、別の担当（subagent、各 1 回）に、それぞれの版の `run_roles.py` の出力（S1・S2・S4・S5・S6）を渡して次の操作を答えさせた。

- 変更前: S1 は再依頼まで導けるが、試行の commit を引き継ぐ手順が無い。S2 は `status` の欠けを補う根拠を決められない。S5 は保存済みのレビューがあっても受け取る手順が無く、条件 4・5 で止まる。S6 は終了コード 0 の `failed` の扱いと経路が無い。全体の欠けとして「1 回の枠の後の結果の出し直しが『2 回目禁止』と『B の再依頼』で食い違う」を挙げた。
- 変更後: S1 は A（試行の commit を照合して取り込み）→ B（`rejection.errors` の全件・求める項目・再利用する commit を書いた `implement-2`）、上限と、固定した担当なので引き取らないことまで導いた。S2・S5 は `self_review` の `accepted`・`supplemented`・`recovered` を根拠に受け取り、補った欄・再回収を記録した。S4・S6 は外部の失敗を `self` でやり直して成功にせず、2 回目の起動もせず、保存の有無で条件 5 か 4 を選んだ。
- 変更後でも決められなかった点（残件）: 終了コードと標準出力が無いとき（S4 は `run()` を直接呼んだため。通常の CLI では出る）、最終停止の条件 4・5 で終えるときの `stop_reason` の接頭辞（`round-records.md`。`fix-finalize` の担当）、レビューが保存済みかの確かめ方（`self_review[].preserved` と `rejection.preserved` の `artifact` を読むことを明記していない）。

### 4. 未確認

- 実在の外部の担当（pi・devin・agy など）での実行。fake の担当だけで確かめた。
- agy の self-review の再回収は対象外（出し直しの第 2 段）なので確かめていない。agy の必須照合は既存のテストが守る。
- Pi を司令塔にした実行。

## 後続の担当への引き継ぎ

- **#1257（fix-roles-setup）:** 第 2 段で予約を増やさず、同じ実担当・phase 名・`revision` で保存済み成果の報告だけを出し直す起動と後片付け。fix-check の結果を最終応答の外に保存する依頼と書き込みの例外。C-18c の起動の有無の見分け。
- **#1252（loop-review-recover）:** 第 2 段で新しい試行の報告を元の依頼・実行記録・成果の対で照合する関数（agy を含む）。agy の必須照合に `status` 以外の補いを渡すかを loop と `run_roles.py` でそろえる判断。現在 `run_roles.py` が `supplement_payload` で行う再回収の `review_identity.py` への共通化の判断。後片付けだけ失敗した保存済みレビューの受け取り。
- **#1259（verify-accept）:** 最終応答の外に保存した fix-check の結果を `accept` で検査する経路。
- **#1260（pr-review-complete）:** 後片付けだけが失敗した `complete` の結果の扱い。
