# Issue #984: agy 応答拒否の調査

この文書は、agy の応答が拒否された原因の調査状況と、今後同じ失敗を切り分ける手順を残す。
原試行の生ログは既存 cleanup で削除済みであり、原原因は未確定である。新しい診断は有限分類だけで、
入力本文・例外文・モデル出力・stdout/stderr の本文を保存しない。

## 結論

- 原試行の拒否理由と後続の終端は未確定。旧記録には collector の拒否分類が無く、生ログも
  残っていないため、どの検査で落ちたか、後続の result が何を宣言したかを後から復元できない。
- 実機の別試行 1 回は成功し、失敗は再現しなかった。これは原原因の証明にはならない。
- #982（ツール ERROR の受理）との同一性は未確定。同一原因と確認できた場合だけ集約する。
- 本変更は診断専用で、state、reported_state、fallback、payload の採否を変えない。
  有限分類は `Attempt.collection_diagnostic` として review.json に残り、runner 出力先を
  既存 cleanup で削除した後も読める。

## 原試行の観測（保存済みの記録から言えること）

- 原試行は #983 の agy 実行で失敗した。原 stdout/stderr と runner 出力先は既存 cleanup で
  削除済みで、生ログから拒否箇所を再確認できない。
- 旧 review.json と attempt には state、reported_state、exit_code、identity などが残るが、
  collector が最初にどの検査で拒否したか、後続の result が何を宣言したかは残っていない。
  本変更で追加する `reason` / `terminal` は、この不足を次回以降の失敗で埋めるためのもの。
- 旧 review.json の reported_state は response_failed だった。これは後続の result が SUCCESS を
  宣言していたことを示さない。result が無かった場合も、非 SUCCESS だった場合も、collector が
  result に到達する前に拒否した場合も同じ値になる。
- 実機の別試行（1 回、成功）で観測した値:
  - CLI 環境実測 1.5.9、観測 model は `gemini-4-hydrogen-high`、`Identity.cli_version` は null。
  - Spec hash は `76ad82baea31fbc9fc401ad9299f8aefc19346bc06c147eb3da620500d663083`、
    revision は `e7db335b9a8e295525d754842e89b164af6edc8d`。
  - helper は completed、exit 0、停止確認済み、295.877990996 秒。
  - イベントは 248 件、step は DONE 35 件 / ACTIVE 211 件 / ERROR 0 件、終端は 1 件で SUCCESS。
- 上記は成功時の観測であり、原試行の step 状態・終端・拒否分類ではない。

## 仮説と不足している証拠

| 仮説 | 必要な証拠 | 現状 |
| --- | --- | --- |
| ツール ERROR の step（state = ERROR）を collector が拒否した（#982 と同型） | 原試行の step 状態の内訳と拒否分類 | 未確定。原ログは無く、旧記録に分類が無い |
| stream の行の不正 JSON・途中切れなど stream の文法違反 | 原 stdout の末尾と壊れた行の位置 | 未確定 |
| 最終 result.response が JSON オブジェクトでない | 原 result.response と要求した result_shape | 未確定。response の本文は残っていない |
| 非 SUCCESS の終端、または終端の欠落 | 原 result.status と件数 | 未確定。成功時の再試行では 1 件 SUCCESS |
| モデル不一致 | 要求 model と init.model | 未確定。成功時の再試行では一致 |
| 会話不一致・重複 result・result 後のイベント | conversation_id の分布と result の件数 | 未確定 |
| receipt の存在 | receipt_path の観測 | 未確定。agy は receipt を書かない前提 |

## 模擬 stream の分岐比較

`tools/agent_runner/evals/issue_984_probe.py` は、実 CLI を使わずに模擬 stream を実プロセスで出し、
実 runner と実 collector を通して、終了コード・state・reported_state・identity・payload の採否・
拒否理由・終端観測を比較する。主な結果は次のとおり。

| ケース | 終了コード | state | reported_state | payload | reason | terminal |
| --- | --- | --- | --- | --- | --- | --- |
| 正常な最終 JSON | 0 | success | success | 採用 | null | success |
| stream の行が不正な JSON（構文不正）の後に SUCCESS | 0 | response_failed | response_failed | 不採用 | malformed_json | success |
| 正常な stream で最終 result.response だけが不正な JSON | 0 | response_failed | success | 不採用 | invalid_response | success |
| 途中切れ（終端なし） | 1 | response_failed | response_failed | 不採用 | malformed_json | unreadable |
| 非 SUCCESS の終端 | 1 | response_failed | response_failed | 不採用 | unsuccessful_result | error |
| モデル不一致 | 0 | response_failed | success | 不採用 | model_mismatch | success |
| 別会話の step | 0 | response_failed | response_failed | 不採用 | conversation_mismatch | success |
| ツール ERROR の後に SUCCESS | 0 | response_failed | response_failed | 不採用 | invalid_step | success |
| ツール ERROR の後に非 SUCCESS | 1 | response_failed | response_failed | 不採用 | invalid_step | error |
| ツール ERROR の後に終端なし | 1 | response_failed | response_failed | 不採用 | invalid_step | absent |
| 2 件の result | 0 | response_failed | success | 不採用 | event_after_result | ambiguous |
| result の後のイベント | 0 | response_failed | success | 不採用 | event_after_result | success |
| 別会話の result | 0 | response_failed | success | 不採用 | conversation_mismatch | success |
| 未知のイベント | 0 | response_failed | response_failed | 不採用 | unsupported_event | success |
| 拒否の後に診断走査だけが読めない深い入れ子の行 | 0 | response_failed | response_failed | 不採用 | unsupported_event | success |
| 検証を通らない診断インスタンス | 0 | success | success | 採用 | null | null |

読み方:

- どの拒否でも state は従来どおりで、診断によって採否は変わらない。reported_state も従来の
  「adapter が後段の検査で置き換える前の観測」のままである。
- `terminal` は拒否後に生出力を独立に走査した result.status の宣言であり、検証済みの成功ではない。
  重複 result は `ambiguous`、判読できない出力は `unreadable`、result が無ければ `absent` とする。
- 「不正な JSON」は 2 種類に分かれる。stream の行が JSON として読めない場合は走査を止めて
  `malformed_json` とする。stream の行と終端の envelope がすべて読めても、最終 result.response が
  JSON オブジェクトでない場合は `_payload` が `invalid_response` とする。両者は拒否の起点が異なり、
  後者では `terminal` が SUCCESS でも payload は採用しない。
- 検証を通らない診断インスタンスを返しても、診断だけが落ちて採否は変わらない
  （`unvalidated_diagnostic_instance`）。合成した不正値が batch に残らないことも probe が確認する。
- ツール ERROR の 3 ケースは同じ `reason`（invalid_step）で `terminal` だけが success / error / absent に
  分かれる。これは模擬 stream で分岐を再現した観測であり、原試行がこの形だったという証拠ではない。
  原試行は stdout が残っておらず、旧 review.json の reported_state は response_failed で、後続の
  終端が SUCCESS だった証拠も無い。原試行の終端は未確定のままである。

## 実機 1 回の成功と未再現

controller が実施した別試行は 1 回だけ成功し、失敗は再現しなかった。CLI 1.5.9 で 248 イベント、
step は DONE 35 / ACTIVE 211 / ERROR 0、終端は 1 件 SUCCESS、helper は completed、exit 0、
停止確認済み、295.877990996 秒だった。これは「今の環境では同じ失敗が起きなかった」ことだけを示し、
原原因の証明にはしない。実機の再実行は行わない。

## #982 との同一性と集約の判断

#982 はツール ERROR を受理条件へ含める提案であり、本変更は受理条件を変えない（診断のみ）。
同一性は未確定である。次のように判断する。

- 同原因と確認できた場合の集約案: 次回の失敗で `reason` が `invalid_step` かつ、拒否の起点が
  step_update の state = ERROR であることを fake で再現できたら、#982 の受理条件の設計に統合する。
  #984 側は有限診断と終端観測だけを残し、受理条件は #982 の裁定に従う。
- 別原因だった場合の対象と次の操作:

| reason / terminal | 対象ファイル | 検査 | 変更内容 |
| --- | --- | --- | --- |
| malformed_json / incomplete_stream / incomplete_steps / terminal = unreadable | `tools/agent_runner/adapters/agy.py`（`_Stream`、`_terminal`）、`tools/test_support/agy.py` | stream 各行の JSON 構文、step の完了、終端の有無 | 終端欠落・途中切れの fake scenario を追加して再現し、必要な場合だけ stream の受理条件を別 Issue で検討する |
| unsuccessful_result / terminal = error | `tools/agent_runner/adapters/agy.py`（`_payload`）、`runtimes/agy.rst` | status / error / finished_reason | 実測した ERROR envelope の形を fake に追加し、成功・失敗の判定根拠を更新する |
| invalid_response（最終 response の JSON 不正。stream 構文は正常） | `tools/agent_runner/adapters/agy.py`（`_payload`）、`runtimes/agy.rst` | 最終 result.response が JSON オブジェクトかどうか | 実測した response の形を fake に追加し、受理条件を別 Issue で検討する |
| model_mismatch | `tools/agent_runner/adapters/agy.py`（`collect`）、`runtimes/agy.rst` | 要求 model と init.model | 要求値の渡し方と観測値の対応を確認する |
| conversation_mismatch / event_after_result / terminal = ambiguous | `tools/agent_runner/adapters/agy.py`（`_Stream.add`） | init・step・result の会話と順序、result の重複 | 重複 result と result 後イベントの fake scenario で再現する |
| receipt_present / receipt_unavailable | `tools/agent_runner/adapters/agy.py`（`collect`）、`runtimes/agy.rst` | receipt_path の有無 | agy が receipt を書かない前提を再確認し、必要なら runtime の記述を直す |

判断手順は、(1) 失敗した review.json の `collection_diagnostic.reason` と `terminal` を読む、
(2) 原 stdout が既存 cleanup で消えていても分類は残るため、その分類に対応する fake scenario を
追加して再現する、(3) 受理条件の変更が必要なら #982 か新しい Issue に分ける、の順とする。
診断だけでは原原因を断定しない。

## 有限分類の秘密保護と既存 cleanup

- 保存するのは `CollectionReason` と `CollectionTerminal` の有限分類だけである。例外メッセージ、
  入力本文、モデル本文、stdout/stderr 本文、result.error 本文、JSON 断片は値にしない。
  `_Rejected` は分類値だけを保持し、一般の例外本文を分類へコピーしない。
- `Attempt.collection_diagnostic` は `BatchResult` と一緒に review.json の `batch` へ保存される。
  既存 cleanup は runner の worktree 登録を外し、所有する runner 出力先（stdout/stderr/receipt を含む）
  だけを削除する。review.json は Spec の隣の ledger にあり削除しない。したがって生ログを消した後も
  有限分類は残る。
- `_collect` は診断の形が不正ならその診断だけを落とし、既存の受理状態を変えない。古い記録は
  `collection_diagnostic` を None として読める。
- 代表テストは、カナリアを含む不正 stream を実 collector → runner → review helper 保存 → 実 cleanup に
  通し、cleanup 後の review.json で診断が欠落せず、カナリアが診断 JSON に無いことを確かめる。

## 未確定と対象外

- 未確定: 原試行の拒否分類、#982 との同一性、原試行の step 状態と終端。
- 対象外: #983 の再開、#982 の受理条件緩和、設定変更、旧失敗の上書き、全 runtime の診断保存の改修、
  PR loop diagnostics の再構成、実機の再実行、他セッションの領域の回収。

## 追記: #982 の復旧済み tool ERROR 受理後（2026-11-14）

上の「模擬 stream の分岐比較」は #984 が診断だけを追加した時点の実測であり、書き換えない。
#982 で tool の ERROR step（初出 ERROR と ACTIVE からの遷移）を受理し、ERROR より後の DONE
agent_response を完了条件に加えた後の分類を、同じ probe で次に示す。

| ケース | 終了コード | state | reported_state | payload | reason | terminal |
| --- | --- | --- | --- | --- | --- | --- |
| ツール ERROR の後に応答が復旧して SUCCESS | 0 | success | success | 採用 | null | success |
| ツール ERROR の後に応答が無いまま SUCCESS | 0 | response_failed | success | 不採用 | incomplete_steps | success |
| ツール ERROR と復旧応答の後に非 SUCCESS | 1 | response_failed | response_failed | 不採用 | unsuccessful_result | error |
| ツール ERROR と復旧応答の後に終端なし | 1 | response_failed | response_failed | 不採用 | incomplete_stream | absent |

- 復旧応答の有無だけが「応答が復旧して SUCCESS」と「応答が無いまま SUCCESS」の差である。
  後続応答の有無は payload の採否を変えるが、diagnostic の terminal はどちらも success になる。
- 上の過去表の「ツール ERROR の後に SUCCESS / 非 SUCCESS / 終端なし」は、いずれも ERROR step の
  時点で `invalid_step` になった測定である。受理後は復旧応答の有無と終端の検査へ進むため、
  reason が `incomplete_steps` / `unsuccessful_result` / `incomplete_stream` に変わる。
- その他のケースの分類は変わらない。

保存済みの実 stream（#971 の local-run、154 イベント、step 2 の `read_file` が ACTIVE から ERROR）を
変更せずに collector へ通した再生では、JSON / text の 2 ケースとも success で、最終 payload と
model / conversation の identity が一致した。6 対照（終端 ERROR、会話不一致、未完了 tool、
不正 response、モデル不一致、result 後イベント）の誤成功は 0 件で、原本の SHA-256
（`79c0e1946d7b14d7801b48c28ebd5a37dab2d845fb506d966f2c9da757066796`）は前後で変わらなかった。
「未確定と対象外」に挙げた #982 の受理条件緩和は、この追記の変更で実施済みになった。
