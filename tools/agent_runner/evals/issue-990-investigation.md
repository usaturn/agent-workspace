# Issue #990: agy の step 拒否診断の細分化

この文書は、#981 の Spec レビューで agy の応答が `invalid_step` で拒否された失敗について、
保存済みの記録から言えることと、拒否の起点を 7 群へ細分化した診断の根拠を残す。
原試行の stdout/stderr と runner 出力先は既存 cleanup で削除済みであり、拒否の起点は
未確定である。診断は有限分類だけで、入力本文・例外文・モデル出力・stdout/stderr の
本文を保存しない。

## 結論

- 元試行の `collection_diagnostic` は `reason = invalid_step`、`terminal = success` であり、
  stream 内のどの step 検査で拒否したかは 1 つの分類に潰れていて判別できない。
- `invalid_step` を 7 群（shape / index / state / error_type / start / order / transition）へ
  細分化し、次回以降の失敗では拒否の起点が有限分類として残る。旧 `invalid_step` を含む
  記録はそのまま読める（下の「旧記録の互換」を参照）。
- 本変更は診断専用で、state・reported_state・payload の採否・受理条件・fallback・期限・
  停止確認・回収の安全条件は変えない。
- #982（復旧済み tool ERROR の受理）との同一性は未確定のままである。元試行の stream が
  残っていないため、拒否の起点が tool の ERROR step だったという証拠は無い。

## 元試行の観測（保存済み review.json から言えること）

記録元: `docs_draft/superpowers/2026-11-14-issue-981-worktree-diagnostics-design.spec-review/review-1/review.json`
（発生時の HEAD は `0cff3ec`、本調査の基準 HEAD は #982 を含む `8b2adc9`）。

- helper の要約: state = failed、理由は `runner: response_failed`、elapsed_seconds =
  356.10 秒、finished_at = 2026-11-14T09:12:34Z。
- attempt: state / reported_state = response_failed、exit_code = 0、elapsed_seconds =
  354.01 秒、stop_confirmed = true、payload = null、denied_tools = []。
- identity: model = `gemini-4-hydrogen-high`、session_id =
  `372669f6-dd9c-40fc-9055-af0198fdb842`、cli_version = null。
- collection_diagnostic: `{"reason": "invalid_step", "terminal": "success"}`。
  terminal = success は生出力のどこかに SUCCESS を宣言した result があったことだけを
  示し、検証済みの成功でも受理の根拠でもない。
- 元 stdout/stderr・request.json・runner 出力先は既存 cleanup で削除済み。step の
  内訳・拒否した行・最終 result の形を後から復元できない。元 payload の内容、要求
  model と init.model の一致、認証・承認の有無は未検証のままで、ここでは断定しない。
- unprotected_changes に他セッションの `/tmp/pr-review-989-*/worktree` が 2 件記録されて
  いるが、採否を変える outside_changes は空である。

## 拒否の起点と分類の対応

発生時 `0cff3ec` の `_step` は `invalid_step` を 8 か所で送出し、state 検査は
`ACTIVE / DONE` 以外（ERROR を含む）をすべて拒否していた。#982 を含む基準 `8b2adc9`
では tool の ERROR を受理する条件が加わり、`invalid_step` の送出は 9 か所になっている。
本変更はその 9 か所を、最初に拒否した検査ごとの 7 群へ置き換える。検査の条件・順序・
状態更新・終端走査・受理・捕捉・モデル照合は変えない。

| 分類 | 拒否する検査 |
| --- | --- |
| invalid_step_shape | step_update が JSON object でない、conversation_id が非空文字列でない、step_type が非空文字列でない |
| invalid_step_index | step_index が非負の int でない（bool は int の部分型だが受理しない） |
| invalid_step_state | state が ACTIVE / DONE / ERROR のいずれでもない |
| invalid_step_error_type | state が ERROR だが step_type が tool でない |
| invalid_step_start | 最初の step が user_input でない |
| invalid_step_order | 新規 index が既出の最大 index 以下 |
| invalid_step_transition | 同じ index で種別が変わった、または DONE / ERROR の後に更新された |

旧 `invalid_step` は CollectionReason に残し、送出はしない。発生時のコードで ERROR
state を拒否していた検査は、現在の state 群（state の有限値外し）と error_type 群
（ERROR で tool 以外）に分かれている。

## 模擬実行（2 群）の確認

`test_agy_diagnostic_survives_cleanup_without_input_text` を拡張し、同じ成功宣言を出す
2 つの fake シナリオ（response_before_input と changed_step_type）を、実 collector →
runner → review helper 保存 → 実 cleanup に通した。正常復旧した tool の ERROR step を
含む stream は既存の成功 fake で確認済みで、今回の 2 シナリオも同じ SUCCESS 宣言を出す。

- 両方とも `state = failed` で終端の宣言は同じだが、保存された `reason` は別の有限
  分類になった。成功宣言だけでは受理されない。
- 改行・非 ASCII・ランダム sentinel を含む `request.context` は両方の生出力へ届き、
  collector が実際に読んだことを確認した。保存された診断には sentinel も本文も無い。
- cleanup で runner の出力先を削除した後も、保存済み review.json から同じ診断を
  欠落なく読めた。

これは模擬 stream での分岐確認であり、元失敗の再現ではない。元試行がどちらの群
（あるいは他の群）だったかは、この実行からは言えない。

## 旧記録の互換

発生時の記録 `{"reason": "invalid_step", "terminal": "success"}` を
`CollectionDiagnostic.model_validate` で再読込し、`reason = invalid_step` /
`terminal = success` のまま検証を通ることを確認した。旧 `invalid_step` を含む記録と
分類無しの古い記録は従来どおり読める。

## 文書差異

`tools/agent_runner/runtimes/agy.rst` の reason 一覧は旧分類（`invalid_step` を 1 値に
含む並び）のままである。本変更後に collector が返し得る 7 群の値はこの一覧に無い。
文書の更新は本タスクの範囲外とし、差異をここに記録する。

## 未確定と対象外・限界

- 未確定: 元試行で拒否した検査（7 群のどれか）、#982 との同一性、元 payload の正当性、
  要求 model と観測 model の一致、認証・承認の有無。
- 対象外: #981 の再開、worktree 終了 128 の修正、#982 の受理条件の再変更、担当・
  fallback・認証・CLI 版の変更、全 runtime の再構成、生ログの恒久保存、他セッション
  の cleanup。
- 限界: `incomplete_steps` など `invalid_step` 以外の既存分類は細分化していない。
  たとえば応答欠落と完了条件の不一致は同じ分類に残る。元 stream が残っていないため、
  今回の細分化で分かるのは次回以降の失敗の拒否起点だけである。
- 実機の agy・実モデル・実 API は調査のために呼んでいない。#981 は再起動していない。
