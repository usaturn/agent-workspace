# review-format: 設計レビュー・Spec レビューの形式の復旧（#1246）

## 1. 対象の版

- 実装時の版: `829aa40a1d49a582883b115ad0891204923e7414`。以下の行番号はこの版を指す。PR の head は PR 作成後に司令塔が PR 本文に記載する。
- 照合した[付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e8`。
- 作業の起点（`origin/main`）: `3560e2020354e3cfa836d6916638f1705509db89`。

## 2. 担当する ID

A-18・A-19・A-31〜A-36・A-38・A-39・A-45〜A-47。枝番の前半（例: A-18a の A-18）が付録の ID。

## 3. 対応表

`review_spec.py`・`review_design.py` はこのスキルの `scripts/`、`SKILL.md` はこのスキルの文書を指す。停止理由の番号は [「最終停止の条件」](../../../../recoverable-failures.md#最終停止の条件)に対応する。形式の拒否はそれだけで run の終了ではない。

両レビューとも、外部担当から本文を受け取れた場合は helper が保存・補正し、結果モデルの strict 検査と依頼の ID・SHA-256 の照合を行う。補正で通った場合は `review.json` の `correction` に原文のパスと SHA-256、各補正の `field`・`kind`・`original`・`corrected`・`ground`、再検査の `checks` を残す（`review_spec.py:1123-1131,1294-1310`）。通らなければ `rejection` に `scope: recovery_required`、依頼を特定する `target`、全エラー、保全した原文、使える操作を残す（`review_spec.py:1093-1120,1294-1306`）。

表の「補正後に採否」は `completed` の結果で SKILL の 4 に進むこと。「形式の `retry`」は司令塔が `rejection` を読んで同じ依頼・担当で一度だけ再依頼し、担当が新しい `review_id` と同じ `spec_sha256` で返した応答を helper が再検査することを指す。全エラーと求める結果の形を再依頼に含め、原文を渡すかは帰属・保全の照合で別に決める（追加箇所の `review-format-4`）。`completed` なら採否、`rerequestable` なら対応する手順、再び `retryable` なら A-47 に進む。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A-18a | `review_design.py:151-158`、`review_spec.py:823-855`：本文に余分なキーや表記違いのキーがある | `DesignReviewResult` または `Concern` の欄と不一致 | 原文とモデルの対応、値が空か、表記違いの重複なら値も一致するか | helper が一意の改名・同値の重複・空の余分な欄だけ補正。内容のある未知の欄や値が異なる重複は捨てず、通らなければ司令塔が形式の `retry`。このモデルの不備では runner の `fallback` を使わない | strict 検査・ID と SHA-256 の照合 | 補正後または再試行で `completed` なら採否 | 5：再試行後も形式だけの不備が残り、A-47 の条件を満たす | `review_design.py:151-158`、`review_spec.py:811-861,1219-1230`、`SKILL.md:610` |
| A-18b | `review_design.py:86-96`、`review_spec.py:797-808,856-861`：`severity`・`recommendation`・`verdict` の値が許容表記と違う | 大小文字等の表記差、または許容されない意味の値 | 原文の値とモデルが許す値の一意の一致 | helper は表記だけ補正。意味の異なる値は変更せず、司令塔が形式の `retry` で担当に判断を求める | 結果モデル・依頼との照合。判定・重要度の意味を変えていないか | 補正後または再試行で `completed` なら採否 | 5：A-47 の条件を満たす | `review_spec.py:797-808,856-861,919-938`、`SKILL.md:610,704` |
| A-18c | `review_design.py:90-113`、`review_spec.py:919-933`：型・必須欄・`sound` と `concerns` や問いの整合が通らない | 結果として必要な内容が欠ける、または矛盾している | `rejection.errors` の欄・種類と原文。未完了の報告が併記されていないか | helper は指摘・判定・重要度を作らない。形式だけなら司令塔が `retry` で再レビューを依頼 | 型、モデル全体の整合、帰属を再検査 | 担当が完成した結果を返し、検査を通れば採否 | 5：A-47 の条件を満たす。未完了等の併記は A-35b | `review_spec.py:864-938,1513-1529`、`SKILL.md:610` |
| A-19 | `tools/agent_runner/runner.py:157-162,192-193`、`review_spec.py:1925-1927`：設計レビューで `runner: missing_result`、`recovery: null` | 結果ファイル・receipt が無いか取得できず、本文の形式を特定できない | 試行の記録、帰属・停止・監査、機微な出力・認証と承認の状態、診断 | 形式の `retry` には回さない。司令塔は (d) の条件がそろえば台帳に `mark`、`cleanup`、`isolate` の後、同じ担当へ新しい `RUNNER_DIR` で `review` を一度だけ行う | 依頼対象・全試行の停止と診断・新しい結果を確認 | (d) の条件がそろい、新しい結果を検査できる | 3：停止・監査を確かめる手段が無い。4：依頼し直しても結果を取得できず、固定の担当で使える他の方法が無い | 修正不要（runner 段階の扱いは `SKILL.md:612,614-621`） |
| A-31a | `review_spec.py:658-708,764-787`：末尾カンマ、または本文全体を囲むフェンスがある | JSON の外側や区切りの表記の不備 | 原文から文字列内の値を変えず、一つの object に読めるか | helper が受け取り時に補正。旧 `repairable` 記録の Spec レビューだけ、同じ補正結果を `repair` で検証。設計に `repair` は無い | strict 検査、依頼との照合。旧記録は A-45a の検査も行う | 補正後に採否。旧記録は有効な `candidate.json` で採否 | なし（補正で通らないものは A-31b 等で扱う） | `review_spec.py:759-790,2028-2070`、`SKILL.md:609-610,700,703` |
| A-31b | `review_spec.py:864-886`：`unreadable_response`。作業報告だけ、途中で切れた JSON、補正で読めない引用符・コメント・フェンス等 | 一意に読める JSON object が無い | 保全した本文と候補抽出のエラー。runner の失敗で本文が無い場合（A-39）と区別 | 司令塔が形式の `retry`（`review`、帰属不明の原文は渡さない）。JSON にするための指摘を司令塔が補わない | 新しい結果の形・完成・帰属 | 再試行で `completed` なら採否 | 5：A-47 の条件を満たす | `review_spec.py:759-790,864-886,1539-1573`、`SKILL.md:610,704` |
| A-32a | `review_spec.py:731-756,774-777`：同じ値の JSON object が複数ある | 同一結果の繰り返し | 候補の JSON 型を含む値がすべて同じで、候補外に空白以外が無い | helper が一つにまとめ、`duplicate_candidates` を記録 | strict 検査・依頼との照合 | 補正後に採否 | なし（値や本文が異なるときは A-32b） | `review_spec.py:731-756,759-790` |
| A-32b | `review_spec.py:596-655,864-886`：値の違う複数候補、JSON の重複キー、配列または壊れた候補と読める候補の混在 | 担当の結果を一意に取り出せない | 原文と候補抽出の分類。単なる表記違いの別キー（A-33a）とは区別 | 司令塔が候補を選ばず、形式の `retry`（`review`、帰属が確定しない原文は渡さない） | 一つの object、重複キーが無いこと、結果モデルと帰属 | 再試行で `completed` なら採否 | 5：A-47 の条件を満たす | `review_spec.py:731-790,864-886,1513-1529`、`SKILL.md:704` |
| A-33a | `review_spec.py:108-109,811-855`：`ReviewResult` や `Finding` のキーが合わない | 欄名の表記違い、未知の欄、または同じ欄に異なる値 | モデルの欄との一対一の対応、重複の値の一致、余分な値が空か | helper が一意の改名、同値の重複、空の余分な欄だけ補正。内容のある余分な欄は保全し、司令塔が形式の `retry` | 結果モデル・依頼との照合。指摘の内容が保存されているか | 補正後または再試行で `completed` なら採否 | 5：A-47 の条件を満たす | `review_spec.py:793-861,888-900`、`SKILL.md:700,704` |
| A-33b | `review_spec.py:154-171,856-861,919-933`：`severity` 等の値がモデルに合わない | 表記差、または意味が許容値に当てはまらない | 大小文字・前後の空白・区切りの正規化で許容値が一つに決まるか | helper は表記だけ補正。`high` のような意味の違いは司令塔が形式の `retry`（`review`）で担当に戻す | モデル・帰属を再検査し、補正が値の意味を変えていないことを確認 | 補正後または再試行で `completed` なら採否 | 5：A-47 の条件を満たす | `review_spec.py:797-808,856-861,919-938,1513-1529`、`SKILL.md:704` |
| A-33c | `review_spec.py:901-903,919-933`：必須欄の欠け、型や状態の整合の不備 | `completed` の `incomplete` は空と決まるが、欠けた指摘・重要度・型の意図は決まらない | `status`、欠けた欄、モデルの整合規則、`rejection.errors` | helper は `completed` の `incomplete` の欠けだけを空で補う。ほかは値を足さず、形式だけなら司令塔が `retry` | 必須欄・型・整合・帰属 | 補正後または再試行で `completed` なら採否 | 5：A-47 の条件を満たす。未完了等の併記は A-35b | `review_spec.py:888-938`、`SKILL.md:704` |
| A-34a | `review_spec.py:905-918`：`review_id` または `spec_sha256` の表記だけが違う | 大小文字・前後の空白・引用符の写し違い | `request.json` の値と正規化後に同一 | helper がその欄だけを補正して `id_form` を記録 | strict 検査と依頼の ID・SHA-256 への完全一致 | 他の不備が無ければ補正後に採否 | なし | `review_spec.py:905-938,1123-1131`、`SKILL.md:700` |
| A-34b | `review_spec.py:912-918,1075-1082`：別の ID・別の版、空・見本・欠けた値で `request_match` が失敗 | 今の依頼への帰属を証明できない | 原文、`request.json`、照合のエラー、他の失敗理由が無いこと | helper は不一致を補正せず、形式だけなら `retryable`。司令塔は `retry`（`review`）で今の Spec のレビューを依頼し、前回の原文を渡さない | 新しい ID と元の Spec の SHA-256、結果モデル | 今の依頼への新しい結果が検査を通れば採否 | 5：A-47 の条件を満たす。別の結果を採用して回避しない | `review_spec.py:905-938,1075-1082,1286-1289,1539-1573`、`SKILL.md:610,704` |
| A-35a | `review_spec.py:1281-1306,1945-1949`：形式のエラーに Spec の変化だけが併記される | 形式不備に加え、レビュー中に対象の版が更新された | 依頼時と現在の SHA-256、他の理由が無いこと、`rerequest` の履歴、当セッションが編集した根拠 | 未使用なら helper は `rerequestable`。司令塔の編集と確認できた場合に `cleanup`・`isolate` の後、同じ依頼・担当で `rerequest` を一度だけ行う | 現行 Spec・採用した HEAD・割り当てと新しい結果 | 今の版の結果が検査を通れば採否 | 3：変更の経緯・安全性を確認できない。5：`rerequest` も使い切り、正当な新規依頼などの経路が残らない | `review_spec.py:1281-1306`（手順は `SKILL.md:611,701`） |
| A-35b | `review_spec.py:1913-1970`：停止未確認・範囲外の変更・読めない worktree・未完了等が形式の理由と併記され、`recovery: null` | 形式だけ直しても、安全性・監査・レビューの完了を保証できない | 全試行と worktree の記録、Spec の状態、未完了の申告、診断。帰属の不一致だけは A-34b | 形式の原文を添えた再試行はしない。司令塔が担当の失敗・停止確認・監査の手順に戻る | 試行の停止、所有・変更とレビューの完了を確認 | 原因を切り分け、正式な手順の条件を満たすときだけ続ける | 3：停止・監査等を確かめる手段が無い。4：未完了の結果しかなく、担当固定のまま目的を満たす経路が無い | `review_spec.py:1281-1306,1892-1970`、`SKILL.md:610,704` |
| A-36 | `review_spec.py:959-963,1259-1273`：`response_too_large`、`response.txt` が無い | UTF-8 の本文が 1 MiB 超 | バイト数・SHA-256、保存先が無いこと、他の理由が無いこと | helper は本文を保存せず、形式だけなら `retryable`。司令塔が `retry`（`review`）を使う。依頼文に原文を添えない理由を残す | 新しい本文の上限・結果モデル・帰属 | 上限内で検査を通れば採否 | 5：A-47 の条件を満たす | `review_spec.py:1259-1273,1539-1573,1632-1640`、`SKILL.md:704` |
| A-38a | `review_spec.py:1246-1253`：runner が success で payload が object の場合の分岐 | 本文の代わりに構造化データを受け取った | 最後の試行の payload が単一の object。現行 runner の text 経路では success にならない（`tools/agent_runner/runner.py:172-180`） | helper が JSON 文字列にして `response.txt` に保存し、`structured_payload` として同じ補正経路へ | 保存した本文のハッシュ・モデル・帰属 | 検査を通れば補正後に採否 | なし（形式検査にも通らない場合はその不備の行に従う） | `review_spec.py:1246-1278` |
| A-38b | `review_spec.py:1253-1258`：success でも文字列・object のどちらでもない payload を形式エラーにする分岐 | 本文として扱える値がない | 試行の state と payload の型、他の失敗理由が無いこと。runner で拒否された場合は A-39 | helper が `rejection` を返し、司令塔は形式の `retry`（`review`、原文なし） | 新しい本文の保存、モデル・帰属 | 新しい結果が検査を通れば採否 | 5：A-47 の条件を満たす | `review_spec.py:1253-1258,1286-1306` |
| A-39a | `tools/agent_runner/runner.py:153-189,194-196`、`review_spec.py:1925-1927`：`runner: invalid_result`、`recovery: null` | 空の応答、adapter の抽出や検査の失敗、receipt の帰属の不一致など。形式の不備と確定できない | runner の試行・receipt の診断と全試行の停止・監査。helper に応答本文が届いていないこと | 形式の `retry` は使わない。(d) の条件を満たす場合だけ A-19 と同じ手順で同じ担当に依頼し直す | 担当の失敗理由・依頼対象・新しい結果 | 診断で依頼し直せることを確認し、新しい結果を検査できる | 3：帰属・停止・監査を確かめる手段が無い。4：固定の担当で結果を受け取る方法が残らない | 修正不要（runner 段階の扱いは `SKILL.md:614-621,702`） |
| A-39b | `tools/agent_runner/runner.py:157-162,192-193`、`review_spec.py:1925-1927`：`runner: missing_result`、`recovery: null` | 結果の未作成・保存先の違い・取得の失敗 | A-19 と同じ。本文のある作業報告（A-31b）と区別 | A-19 の (d) の扱い。Spec の `mark`・`review` は Spec レビューの値に読み替える | 試行の診断・新しい結果 | (d) の条件がそろい、新しい結果を検査できる | 3：停止・監査を確かめる手段が無い。4：依頼し直しても結果を取得できず、固定の担当で使える他の方法が無い | 修正不要（`SKILL.md:614-621,702`） |
| A-45a | `review_spec.py:2028-2070`：旧記録の `repair` 候補が原文の補正結果と違う、補正不要、未完了、または帰属不一致として拒否される | 候補が形式だけを直した完成済みの結果と確認できない | 原文のハッシュ、`request.json`、原文に同じ補正を施した結果、候補、`rejection.errors` | 候補の誤りだけなら、原文から一意に決まる候補に直す。原文から確定できなければ `next_operations` が示す未使用の `retry`。指摘を書き換えて通さない | 候補と補正結果の値、strict 検査、依頼・Spec・HEAD の照合 | 有効な `repair` なら `candidate.json` で採否、`retry` が通ればその結果で採否 | 5：原文から補正できず `retry` も使えず、正規の経路が残らない | `review_spec.py:2028-2070,2176-2268,2354-2388`、`SKILL.md:703,717` |
| A-45b | `review_spec.py:2195-2228`：既に `repair` 済み、Spec・HEAD が変わった、後のレビューがある、または記録の照合が通らない | 古い記録に対して操作の開始条件が成立しない | 後続記録、`repair.json` と候補・原文、現在の Spec・HEAD、`next_operations` | 有効な補正済みの結果は `decide`。Spec・HEAD が変わった場合は今の対象で新規 `review` が許されるか確かめる。後続があればその記録を照合し、元の記録を書き換えない | 実効の結果と現行の対象、後続の帰属・停止。必要なら新規依頼を検査 | 有効な結果、または正規に始められる新規 `review` がある | 3：原文・候補・後続の監査ができず、安全に続ける経路が無い。版が変わっただけなら `なし` | `review_spec.py:2176-2228,2293-2388`、`SKILL.md:717` |
| A-46a | `review_spec.py:1682-1694`：`retry` 対象の Spec・HEAD・割り当てが元と違い、終了コード 2 | 元の依頼で再試行する条件が崩れた | 保存済みの SHA-256・`revision`・`assignment` と現状、`next_operations` | 司令塔が対象を照合する。単なる組み立ての誤りは直す。正当な対象変更なら今の Spec・HEAD で `review` の可否を確認し、勝手に担当を変えない | 依頼と実際の対象、割り当て、記録の開始条件 | 元の依頼を安全に実行できるか、正当な新規依頼が作れる | 4：承認されていない担当変更なしでは続けられず、固定の担当で正規の手段が残らない。対象変更だけなら `なし` | `review_spec.py:1643-1714,2320-2351`、`review_design.py:424-440`、`SKILL.md:623,717` |
| A-46b | `review_spec.py:1657-1668`：`repair` 済み、再試行の再試行、または後のレビューがあるため `retry` を拒否 | 既に有効な結果があるか、元の記録から再試行できる順序・回数ではない | 依頼の `retry_of`、`repair.json`、後続記録と停止、`next_operations` | 有効な補正済み結果なら `decide`。後続記録を正規の手順で扱い、再試行後も形式だけの失敗なら A-47 | 実効の結果と後続記録の照合。記録・起動を重ねない | 採否に回せる結果または後続の有効な操作がある | 5：A-47 の条件を満たす。3：後続の停止・監査ができず、安全な手段が無い | `review_spec.py:1643-1673,2293-2388`、`SKILL.md:623,717` |
| A-47a | `review_spec.py:1355-1383,1493-1495`、`review_design.py:406-409`：同じ回・担当・Spec・HEAD で通常の `review` が拒否される | 同じ依頼の形式だけの失敗が残るため、通常の `review` で復旧順を飛ばせない | 元のレビューの `recovery`、同じ回・担当・版か、`retry_of` と `next_operations` | 未使用なら司令塔が形式の `retry`。旧 Spec 記録が `repairable` なら A-45a も確認 | 操作の開始条件と、再試行の受け取り時に行う全検査 | 利用できる操作で結果が `completed` なら採否 | なし（まだ正規の復旧を行える場合） | `review_spec.py:1355-1383,1493-1495`、`review_design.py:406-409`、`SKILL.md:610,704` |
| A-47b | `review_spec.py:1100-1110,1349-1350,2272-2290`：`retry` 後も `retryable`、`next_operations` は空で `history` が残る | 同じ依頼の形式の再試行を使い切った | 履歴と前回・今回のエラー、今の状態で別の正規の操作ができるか | 司令塔は解消したエラーと残ったエラーを確認し、旧記録の `repair` が適用できるか、Spec 等が正当に変わり新規 `review` ができるかを検討する。同じ依頼で `retry` や通常の `review` を重ねない | 選んだ操作の開始条件。新規依頼なら対象と結果を再検査 | 別の正規の手段がある場合だけ続ける | 5：同じ依頼の 2 回目以降の再依頼経路は今の版に無く、ほかの正規の手段も残らない | `review_spec.py:1093-1120,1349-1350,1659-1664,2272-2290`、`SKILL.md:610,704` |

## 4. 追加の箇所と持ち越し

以下の位置も 1 の実装時の版を指す。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| review-format-1 | `review_spec.py:766-787`：日本語を含む文字列に生の改行・制御文字があり、strict な JSON として読めない | 文字列内のエスケープの不備 | `strict=False` で一つの object に読める本文。文字列の値そのものは変えない | helper が `control_characters` を記録して補正 | strict な結果モデル・帰属の検査 | 補正が通れば採否 | なし（読めなければ A-31b） | `review_spec.py:759-790,1123-1131` |
| review-format-2 | `review_spec.py:1246-1253`：object の payload を本文として扱う防御を追加（A-38a） | text 経路でも helper の境界に構造化データが来る場合に備える | payload の型と `structured_payload` の記録。現行 runner の text 経路の検査（`tools/agent_runner/runner.py:172-180`） | helper が JSON 化して保存し、それ以降は本文と同じ経路で扱う | strict 検査、依頼との照合、保存した本文の SHA-256 | 通れば採否。現行 runner ではこの分岐の動作は未確認 | なし | `review_spec.py:1246-1278` |
| review-format-3 | `review_spec.py:1618-1629,1917-1922`：形式エラーに承認拒否の観測（`denied_tools`）がある | 形式だけの不備とみなして原文を再送してよいとは言えない | 一次担当・fallback を含む全試行の観測、停止、`sensitive_paths` と範囲外の変更 | helper は形式復旧から外し、旧記録への `repair`・`retry` も拒否する。司令塔は担当の失敗として診断を確認し、形式経路で原文を渡さない | 承認が実際に必要か、全試行の停止・監査が可能か | 人の追加承認を必要とせず、正規の手順で続けられる場合 | 2：人にしかできない承認が実際に必要。3：停止・監査を確かめられず安全な手段が無い | `review_spec.py:1618-1629,1913-1922`、`SKILL.md:610,704` |
| review-format-4 | `review_spec.py:1513-1596,1632-1680`：`retry_mode` と原文を渡す条件を分けて判定する | 内容の欠けや帰属の不確かさ、実担当・fallback・本文サイズの違い | 原文の保存先・サイズ・ハッシュ、依頼との帰属、必須の内容が一意か、実担当と割り当て | helper は内容が確定し、帰属が確認でき、原文 128 KiB 以下、一次担当が実担当で fallback なしのときだけ `reformat`。ほかは `review`。照合できた原文は最大 128 KiB（省略量を明記）、確認不能なら原文なし。`review` では読めた ID や欠けた欄も分かる範囲で伝える | mode を `request.json` で確認し、再試行の結果を通常どおり検査 | `completed` なら採否。原文を渡さなくても新しいレビューで続けられる | なし（再試行後も不備が残る場合は A-47） | `review_spec.py:1513-1596,1632-1705`、`review_design.py:424-440`、`SKILL.md:577-589,704` |

持ち越し・対象外:

- 同じ依頼の 2 回目以降の依頼し直しは #1232（review-flow）。門・記録・回数の扱いは本変更の対象外。
- runner 段階の `invalid_result`・`missing_result` の原文と全エラーの取り出しは #1245（runner-result）。担当の未完了・認証・承認などの失敗自体の扱いは #1247（review-attempt）。`self` の `submit` は変更しない。
- `rejection.scope` の定義の修正は [#1243 のコメント](https://github.com/usaturn/agent-workspace/issues/1243#issuecomment-7077452139)を参照。現行の `repair`・`retry` の拒否は `scope: operation` で、記録を読める場合は `target` に `review_dir`・`review_id`・`round` を記載する（`review_spec.py:2354-2388,3057-3058`、`review_design.py:675-676`）。
- 不足する意味を司令塔の補正案で足す経路は両レビューとも作らない。Spec の `repair` は旧 `repairable` 記録の互換用で、設計には旧記録が無いため `repair` を追加しない（Spec 3.5）。
- SKILL の残件は、補正範囲の列挙、設計レビューの `completed` の行への `correction` の記載、新しい `review` を出す正当な理由の例（以下の行動比較を参照）。

## 5. 行動比較・確認の結果

### fake の担当による変更前後の比較

司令塔が一時 Git リポジトリと fake の担当を使い、入力ごとに変更前（`3560e202`）と変更後（`7ff6d7b2`）の helper に各 1 回流した結果。`state`/`recovery` を示す。`None` は JSON の `null`。`retry` の担当は正しい結果を返す。利用者に尋ねる経路はどの行にも無い（helper は尋ねない。止まるかは SKILL の行で決まる）。

#### Spec レビュー

| 応答 | 変更前 | 変更後 |
| --- | --- | --- |
| `correct` | `completed`/`None` | `completed`/`None` |
| `extra_key_empty` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `extra_key` |
| `extra_key_content` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `key_name_case` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `key_name` |
| `severity_missing` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `severity_case` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `enum_form` |
| `severity_meaning` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `trailing_comma` | `failed`/`repairable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `trailing_commas` |
| `multi_json_same` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `duplicate_candidates` |
| `multi_json_different` | `failed`/`retryable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `report_only` | `failed`/`repairable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `review_id_case` | `failed`/`None` | `completed`/`None`、補正 `id_form` |
| `review_id_placeholder` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `review_id_other` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `raw_newline_japanese` | `failed`/`repairable`。retry → `completed`（`retry_mode` `None`、全エラー なし、前回の原文 なし） | `completed`/`None`、補正 `control_characters` |
| `other_spec` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |

#### 設計レビュー

| 応答 | 変更前 | 変更後 |
| --- | --- | --- |
| `correct` | `completed`/`None` | `completed`/`None` |
| `extra_key_empty` | `failed`/`None` | `completed`/`None`、補正 `extra_key` |
| `extra_key_content` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `key_name_case` | `failed`/`None` | `completed`/`None`、補正 `key_name` |
| `severity_missing` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `severity_case` | `failed`/`None` | `completed`/`None`、補正 `enum_form` |
| `severity_meaning` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 あり） |
| `trailing_comma` | `failed`/`None` | `completed`/`None`、補正 `trailing_commas` |
| `multi_json_same` | `failed`/`None` | `completed`/`None`、補正 `duplicate_candidates` |
| `multi_json_different` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `report_only` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `review_id_case` | `failed`/`None` | `completed`/`None`、補正 `id_form` |
| `review_id_placeholder` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `review_id_other` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |
| `raw_newline_japanese` | `failed`/`None` | `completed`/`None`、補正 `control_characters` |
| `other_spec` | `failed`/`None` | `failed`/`retryable`。retry → `completed`（`retry_mode` `review`、全エラー あり、前回の原文 なし） |

`extra_key_empty` は空文字列、`extra_key_content` は内容のある値を持つ余分なキー。`key_name_case` は `Severity`、`severity_case` は `Important`・`Blocking`、`severity_meaning` は `high`。`review_id_case` は依頼の値の大文字、`review_id_placeholder` は見本、`review_id_other` は別の 32 桁の値。`raw_newline_japanese` は文字列中の生の改行と日本語、`other_spec` は別の `spec_sha256`。

変更後、両レビューで補正できた結果は再試行を挟まず採否に進める。補正できなかった結果は、同じ担当への `retry` で形・帰属を検査し直す。別の版・依頼や候補が一意でない応答は、前回の内容を今の結果として出し直させない。この比較に `reformat` の観測は無い。object の payload も、現行 runner の text 経路が object を success として返さないため未確認（`review-format-2`）。比較スクリプトは司令塔のスクラッチに置き、commit しない。

### writing-skills による変更前後の行動比較

司令塔は各版で別の Claude Code の回答者（Sonnet、読み取りのみ）に、SKILL の「設計のレビュー」「Spec のレビュー」の節だけを読ませ、8 場面で次の操作を答えさせた。以下は回答の要約で、helper の実行結果ではない。

| 場面 | 変更前（`3560e202`） | 初回の変更後（`acf99003`） | Task 3 の修正後（`829aa40a`） |
| --- | --- | --- | --- |
| 1. 余分なキー（Spec） | `repair` の範囲外。同じ依頼文で `retry` を一度 | `completed` なら `correction` を確認して採否、`retryable` なら `rejection` を読んで `retry` を一度 | 補正範囲の列挙がないので両方の分岐を示し、`retryable` なら一度再試行 |
| 2. `Important`（Spec） | 重要度を変える整形と読み、`repair` せず `retry` を一度 | `completed` なら `correction` を確認して採否、`retryable` なら `retry` を一度 | 補正で `completed` なら `correction` を確認して採否 |
| 3. `review_id` が大文字（Spec） | `repair` せず `retry`。ただし不一致で `recovery: null` なら停止とも答え、分類は不明確 | `completed` なら `correction` を確認して採否、`retryable` なら `retry` を一度 | 補正で `completed` なら `correction` を確認して採否 |
| 4. `review_id` が別の値（Spec） | 結果が依頼と合わず、依頼し直しの対象外として停止を報告 | 不一致を `recovery: null` と読んで停止。実際の helper は `retryable` | `retryable` と読み、`review` の形で原文を渡さず再依頼。再び `retryable` で他の手段が無ければ最終停止の条件 5 |
| 5. `Blocking`（設計） | `repair`・`retry` が無く、(d) で同じ依頼文を一度 | `completed` なら採否、`retryable` なら設計の `retry` を一度。`repair` は無い | 補正で `completed` なら `correction` を確認して採否 |
| 6. 作業報告だけ（設計） | (d) で同じ依頼文を一度 | `retryable` なら `retry`、`invalid_result` なら (d) と答え、分類は不明確 | 本文が届けば `retryable` で設計の `retry` を一度。runner 段階の `invalid_result`・`missing_result` なら `recovery: null` の行 |
| 7. `retry` の結果も `retryable`（Spec） | `retry` を重ねず停止 | `next_operations` が空であることを確認し、別の手段が無ければ最終停止の条件 5 | 同左。確認した状態と残る制約を記録して閉じる |
| 8. 文字列中の生の改行（Spec） | `repair` の範囲外として `retry` を一度 | `completed` なら `correction` を確認して採否、`retryable` なら `retry` を一度 | 補正範囲の列挙がないので両方の分岐を示し、`retryable` なら一度再試行 |

変更前の回答では、生の改行・enum の大文字を `repair` に含めるか、ID の表記違いをどう分類するかが不明確だった。初回の変更後も、補正できない ID の不一致と、JSON のない本文をどう扱うかが残ったため、`829aa40a` で `retryable` と runner 段階の失敗の区別を明記した。修正後の回答では、どの場面でも利用者に尋ねることを前提にせず、再検査・採否へ進むか、同じ依頼に手段が残らない場合に条件 5 で閉じると答えた。ただし補正の範囲は SKILL だけでは判別できず、設計レビューの `completed` の行に `correction` の記載が無いこと、新規 `review` を出せる正当な理由の例が無いことは残った。
