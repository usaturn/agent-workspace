# pr-review-complete: レビューの検査拒否と保存後の復旧（#1260）

- 対象: PR #1276 の作り直し後の実装 `13afc6758ca5df1559266a40867a8e465323a59c`
- 作業の起点（`origin/main`）: `b125bee155e55dcb0d5ae67618cc555c0b5c960b`
- [付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 担当する付録の ID: C-46・C-47・C-48・C-49・C-50・C-51・C-52

## 対応表

付録と追加の箇所を `review_run.py` の工程（`step` 名）でまとめる。`追加 N` は従来の `pr-review-complete-N` を指す。工程で診断した事実と、検証で実際に観測した結果は分けて記す。

- 位置: [`review_run.py`](../../../pr-review/scripts/review_run.py)・[`pr_review_workspace.py`](../../../pr-review/scripts/pr_review_workspace.py)・[`review_run_record.py`](../../../pr-review/scripts/review_run_record.py)・[`review_target.py`](../../../../scripts/review_target.py) の関数名と工程名。
- レビュアーは [「拒否と呼び直し」](../../../pr-review/references/noninteractive.md#拒否と呼び直し)に従い、次の操作を `rejection.next_operations` だけで決める。`check` は検査名であり、行動を決める分類ではない。`review_run.py` の `main` が拒否を受け取り、`_record_rejection`・`_failed_result`・`build_rejection` で、その時点までに分かった記録・診断・残存確認先を返す。
- セッションの断念と run 全体の終了は別である。終了理由欄の番号は[最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)を指す。`なし` はその事象だけで run を終えないという意味。表で司令塔が依頼し直すのは、停止・対象・所有・帰属を確認し、正規の手順で続けられる場合に限る。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-46、追加 1（H1） | `prepare.request`: request の読み込み・binding、または依頼が固定した `--tool-commit` の照合で拒否。固定値が欠けたか不一致なら必要な SHA を返す | パス、JSON の形式、`work_dir`、`result_shape`、または依頼と引数の不一致 | 実 request、起動 cwd、末尾の依頼 JSON と実引数 | レビュアーは実 request・起動 cwd・指定された SHA を使う。依頼の内容に不備があれば司令塔が正規の依頼を用意する | request と cwd・帰属・結果形式、固定値を照合する | 依頼どおりの呼び方で prepare が通る | 2: 正しい依頼を読むのに人の権限付与が必要で、許可済みの経路では読めない場合 | `review_run.py` の `prepare`・`request_binding`・`pinned_tool_commit_required` |
| C-46 | `prepare.review_tools`: 固定した checkout の場所または版の照合で拒否。固定条件に必要な引数の不備もこの工程で検出する | `--request` を伴わない `--tool-commit`、SHA の形式、起動場所、HEAD・追跡差分、または版の証拠が読めない | 実引数・依頼の固定 SHA・helper の checkout と cwd・HEAD と追跡差分 | レビュアーは案内に従う。固定 checkout の外からの起動や固定版の照合失敗で最終応答を返した後は、司令塔が指定の場所と版で依頼し直せるか確認する | 起動場所と固定値を照合する。単独・旧 run には固定値を補わない | 指定の実行条件で prepare が通る | 3: 版や差分を監査できず、安全な固定 checkout を確保できない場合 | `review_run.py` の `requested_review_tools`・`startup_review_tools`・`_startup_root`・`verify_review_tools` |
| C-46 | `prepare.model_name`: 実モデルの観測や引数の照合で拒否 | 必要な観測がない、指定値が観測値と異なる、または Codex に明示値を渡した | Pi の環境値、Codex の rollout、同じ試行の agy init、その他の runtime が提示したモデルと実引数 | レビュアーは観測元を変えずに引数を直す。観測できない場合は司令塔が正規の起動条件を確認する | 同じ指定の担当・モデルを実際に観測できるか確認する | モデルを推測せず照合でき、prepare が通る | 4: 利用者が固定した担当・モデルの制約の下で観測できる経路がない場合 | `review_run.py` の `observed_model`・`observed_agy_identity`、`pr_review_workspace.py` の `resolve_runtime_model_name` |
| C-46 | `prepare.artifact_name`: 保存名の組み立てに使う入力を拒否 | モデル名や担当名に予約した区切り `--` を含むなど、成果の帰属を区別できない | 実モデル名・`agent_id` と成果名の検査 | レビュアーは識別値を偽らない。司令塔が依頼や設定を正せるか確認する | 名前と成果の帰属を照合する | 許可された設定で有効な名前を使える | 4: 利用者が固定した指定の下で有効な名前にできない場合 | `review_run.py` の `prepare`、`pr_review_workspace.py` の `artifact_model`・`require_new_artifact_names` |
| 追加 5・7 | `prepare.review_commit`: 明示 SHA の形式は対象解決前に、指定 commit の有無は既存 checkout または一時 clone で検査し、失敗を返す | 短縮 SHA・空文字、または指定した object がないか commit でない | 依頼の SHA と実引数、source 上の `git cat-file -t`、一時 clone 後に残った場合はセッションのパス | レビュアーは同じ対象の完全な SHA と正しい source を使う。別の SHA で代用しない | SHA の形式・リポジトリ・commit object を照合する | 指定した commit で prepare が通る | なし | `review_run.py` の `prepare`、`pr_review_workspace.py` の `require_review_commit_format`・`require_review_commit`・`create_from_target` |
| 追加 13 | `prepare.target`: PR 指定の解釈と対象の解決を行う。解釈できない指定では呼び方を直す案内を返す | PR 指定の書式の誤り、または正しい指定からの対象解決の失敗 | 実引数、解釈・照会の診断、登録 checkout の検査結果 | レビュアーは案内された操作に従う。書式の誤りだけなら依頼に沿って指定を直す | PR 指定と解決先・登録 checkout を照合する | 同じ対象を解決でき、prepare が通る | 2: PR 解決に人の認証・承認が必須で、許可済みの経路では利用できない場合 | `review_run.py` の `prepare`・`step`、`pr_review_workspace.py` の `resolve_prepare_target`・`target_errors` |
| 追加 6 | `prepare.source_root`: 明示 checkout が検査に通らない場合、呼び方を直す案内を返す | 明示パスが PR の base リポジトリの main checkout でない | 明示パス、PR の base リポジトリ、Git の root・共通ディレクトリと origin | レビュアーは依頼に沿った source を指定する。登録 checkout の検査を迂回しない | 明示パスと登録 checkout の両方を照合する | 正規の checkout で prepare が通る | なし | `review_run.py` の `prepare`、`pr_review_workspace.py` の `resolve_prepare_target`・`require_target_checkout` |
| 追加 8〜12 | `prepare.session`: fetch・worktree 作成・PR head 再照会・既存レビューの snapshot で拒否。残したセッションは `retained_paths` と `rejection.preserved` に出る | fetch した PR head や再照会の SHA が解決時と違う、ref を取得できない、再照会が失敗、source checkout が変化、または保存先の snapshot が取れない | 解決時と fetch・再照会時の SHA（更新されなかった古い ref や API 失敗だけでは head 変化としない）、source の作成前後の状態、保存先の指紋、実行記録と残存セッション | レビュアーは拒否の JSON を返す。司令塔は残存物を保全し、現在の対象で新しい依頼を検討する。prepare の再照会失敗でもその場で呼び直したり `fail` を重ねたりしない | 新しい prepare で fetch・再照会の PR head、source の状態、snapshot を照合する | 対象と保存先を固定でき、prepare が通る | 2: API の利用に人の認証・承認が必須。3: 変更された source や既存成果の所有を監査できず、安全に分離・保全できない場合 | `review_run.py` の `prepare`・`build_rejection`、`pr_review_workspace.py` の `create_from_target`・`snapshot_existing_review` |
| C-47、追加 14 | `complete.state` / `fail.state`: `--state` のパスを読めないと呼び方を直す案内を返す。読み込んでも prepare の文脈が欠ける場合、complete は続けない | 誤ったパスや読めない state、または state に正規の `run_context`・`immutable` がない | prepare の `state_file` と実引数、読み取りの診断、state の文脈と帰属 | レビュアーは、案内されたときに prepare が返したパスで呼び直す。文脈を手で補わない | 同じ依頼の state を読み、固定情報・帰属を照合する | 正規の state で同じ操作の検査が通るか、司令塔が新しい prepare を依頼できる | 3: state の所有・帰属を監査できず、安全に保全して取り直せない場合 | `review_run.py` の `Facts.load_state`・`complete`・`fail`、`pr_review_workspace.py` の `load_state` |
| C-47 | `complete.review_tools` / `fail.review_tools`: 固定版を state から照合する。上書き引数を拒否し、固定 checkout の場所・版の不一致では保存しない | 固定値を上書きする引数、または起動場所・版が固定条件と違う | state の固定 SHA と checkout、実 cwd・helper のパス・HEAD・追跡差分 | レビュアーは案内に従い、固定値や checkout は変更しない。保存済み成果の確認でも固定版の照合を省かない | 固定した場所と版を照合する | 案内された再検査か、正しい条件での新しい依頼が可能 | 3: 固定版の実体や変更の所有を監査できず、安全に取り直せない場合 | `review_run.py` の `verify_saved_review_tools`・`verify_review_tools`・`complete`・`fail` |
| C-47 | `complete.prepared_inputs`: prepare 時の request・binding、主要 skill と一致しなければ保存を拒否 | 依頼や skill が変わった、読めない、または cwd が依頼と合わない | 元の request と skill のハッシュ、binding と現在の実体 | レビュアーは拒否の JSON を返す。司令塔が依頼の実体と版を確かめ、必要なら取り直す | 新しい依頼の実体・帰属・版と対象を照合する | 正規の prepare で入力を固定できる | 3: 変更の所有や版を監査できず、安全に取り直せない場合 | `review_run.py` の `_verify_complete_inputs`・`request_binding`・`skill_digest` |
| C-51・C-52、追加 3・4 | `complete.terminal_record`: 終端の失敗は再保存しない。成功済みなら成果のパス・ハッシュを照合し、一致していれば後片付けだけを再実行する | `failed`（`prepare`・`review`・旧 helper の `cleanup`）で終端、または成功済み成果が実行記録と一致しない。成果一致の場合は保存済み | 記録の `status`・`failed_at`・`outputs` と成果 2 件の実体 | レビュアーは返った JSON を使い、成果・記録を手で直さない。司令塔は保存済み成果の利用可否か新しい依頼を評価する | 固定版の照合の後、保存ロック内でパスと両ハッシュを照合する | 整合する保存済み成果を利用できるか、正規の新しい依頼で続けられる | 3: 成果の所有や変更元を監査できず、安全に取り直せない場合 | `review_run.py` の `complete`・`_terminal_complete_result`・`_complete_cleanup`、[`review-findings.md` の実行記録](../../../../review-findings.md#41-実行記録kind-review_run) |
| C-50 | `complete.pinned_paths`: 固定パスやファイル種別が検査に通らないと保存しない | state と固定パスが不一致、セッション境界の外へ解決される、通常ファイルでない。正しいパスでの draft の不在とは別 | state、再計算したパス、実体とファイル種別 | レビュアーは拒否の JSON を返す。司令塔はパスを付け替えずセッションを保全し、新しい依頼を検討する | 固定パス・境界と保存先を照合する | 正規のセッションで prepare が通る | 3: パスの所有・隔離を確保できず、安全に作り直せない場合 | `review_run.py` の `_complete_draft_paths`、`pr_review_workspace.py` の `save` |
| C-48・C-49、追加 15 | `complete.draft`: `draft.read`・`draft.immutable`・`draft.coverage`・`draft.schema`・`draft.pair` など、読めた範囲の問題をまとめて返す。壊れた state による予期しない例外も JSON で拒否する | 本文・候補の欠落や読み取り不良、固定値の違い（JSON の型も含む）、coverage・形式の不備、本文との不一致 | 診断の位置・期待値と両 draft。候補を読めなくても本文単独の診断があれば同時に返る。対は必要な型が揃う場合だけ実物で照合する | レビュアーは draft を直す案内に従い、不備をまとめて直す。壊れた state は書き換えない | 同じ `findings_draft_problems` を事前検査と保存ロック内で使う | 同じ state で両 draft が形式・coverage・固定項目・対の検査を通る | なし | `review_run.py` の `_complete_draft_contents`、`pr_review_workspace.py` の `findings_draft_problems`・`check_findings_draft` |
| C-50 | `complete.pr_head`: 保存ロック内の PR head 照会が API エラーなら、初回は同じ state での呼び直しを案内する | API を利用できない。異なる SHA を取得した場合とは別 | API のエラー、認証の要否、`next_operations` と同じ state の履歴 | レビュアーは案内に従う。認証は迂回しない | 保存ロック内で PR head と他の保存条件を再検査する | API が復帰し、PR head と保存条件が一致する | 2: API に人の認証・承認が必須で、許可済みの経路では利用できない場合 | `review_run.py` の `step`・`_complete_operations`、`pr_review_workspace.py` の `verify_state`・`current_pr_head` |
| C-50 | `complete.save`: PR head・worktree の commit・保存先などの検査がロック内で通らなければ保存を拒否 | PR head の変化、worktree の commit や保存先の指紋の変化、Codex の観測モデルの変化、安全でない保存先など | 解決時と保存時の SHA、state と worktree の HEAD、指紋、実モデルとパス。古いセッションで別 HEAD の成果を上書きしないことは既存の [`test_review_run.py`](../../../pr-review/tests/test_review_run.py) の `test_recalled_complete_of_a_stale_session_keeps_the_newer_saved_review` で確認する | レビュアーは拒否の JSON を返す。司令塔は既存成果を残し、帰属の確認または現在の対象での新しい依頼を検討する | 正規の新しいセッションで対象・成果先・担当と保存条件を照合する | 現在の対象・保存先・担当を確定できる | 3: 変更の所有を監査できず、既存成果を壊さずに続ける方法がない場合。4: 利用者の固定した指定に従える経路がない場合 | `review_run.py` の `complete`、`pr_review_workspace.py` の `save`・`verify_state` |
| C-51 | 保存後の後片付け（`_complete_cleanup`）: 失敗しても `status: success`。`cleanup_details.error` と残存確認先を返す | 成果 2 件は保存済みだが worktree・セッション・ref の後片付けが途中で止まった | 成果・実行記録の `outputs`、`cleanup_details.error` と `retained_paths`。残存確認先には削除済みのパスも含み得る | レビュアーは成功 JSON を返し、`fail`・手動削除・再保存はしない。残った worktree は定期掃除の対象。worktree 削除後に止まった場合は人が [`repo-cleanup-after-merge`](../../../repo-cleanup-after-merge/SKILL.md) で確認する | 成果の対・帰属と、後片付けの対象の実体・登録・所有を別々に照合する | 成果照合が通れば後片付けとは独立に続ける | なし | `review_run.py` の `_complete_cleanup`、`pr_review_workspace.py` の `cleanup`、[`noninteractive.md` の最終応答](../../../pr-review/references/noninteractive.md#最終応答の-payload) |
| C-52 | `fail` / `fail.request`: 許可された断念では理由を返し、更新可能な実行記録を `failed`（`review`）にする。request を検査できなければ呼び方を直す案内を返す | 保存前の断念、または `fail` 自体の引数の不備 | `--reason` の原文（改行・日本語を含む）、任意の `--reason-code`、request、実行記録 | レビュアーは具体的な根拠を渡し、helper の JSON を返す。断念後に旧 state で complete を呼ばない | payload の原文と実行記録の理由（コード指定時は `<reason_code>: <reason>`）、未保存であることを照合する | 断念したセッションでは続けない。司令塔が理由を解消して新しい依頼を出せるか確認する | 1: 他の是正がなく無進捗、または予算・期限切れ。2: 人の認証・承認が必須。3: 補助 worker の停止未確認。4: 利用者の中止。いずれも実際の停止根拠がある場合に限る | `review_run.py` の `fail`・`fail_review`、`review_run_record.py` の `mark_failed`、[`noninteractive.md` の fail](../../../pr-review/references/noninteractive.md#fail-でレビューを終える) |

## 追加の箇所

実装工程で検出するものは上表の追加 ID にまとめた。追加 13 は PR 指定の解釈、追加 14 は誤った state パス、追加 15 は読み取れない候補と本文の診断の同時返却・壊れた state の拒否である。追加 2 は helper の検査ではなく最終応答の手順に当たる。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 追加 2（H2） | #1239・#1241 では固定 run の最終応答で `review_tools` が欠けた | 欄の説明から payload を組み立て直した可能性。過去の 2 件は H1 と区別できない | helper の stdout と最終応答。過去の Devin の stdout は残っていない | レビュアーは helper の JSON をキー・値を変えずそのまま返す。prepare で最終応答を返す案内の場合も同じ | 返却対象の JSON の全キーと値を照合する。prepare の失敗では固定版の照合より前に `review_tools` がなくても補わない | helper の出力と最終応答が一致し、呼び出し側の検査に通る | なし | [`SKILL.md` の実行時の共通規則](../../../pr-review/SKILL.md#実行時の共通規則)、[`noninteractive.md` の最終応答](../../../pr-review/references/noninteractive.md#最終応答の-payload) |

## 検証: 行動比較・確認の結果

### helper の変更前後（28 ケースの probe）

司令塔が一時 Git リポジトリと PR 解決の差し替えを使い、隔離 worktree で作り直し前 `e8f6d6a19ef28b5a93dcb2ce88335c5038bb937b` と作り直し後 `13afc6758ca5df1559266a40867a8e465323a59c` を比較した。GitHub や外部の担当は使っていない。以下は helper の返却と保存結果の比較であり、レビュアーが文書の指示に従うかの評価ではない。

| 入力・操作 | 件数 | 作り直し前 | 作り直し後 |
| --- | --- | --- | --- |
| `complete`・`fail` の誤った `--state`、解釈できない `--pr`、壊れた `--request` | 4 | 最終応答として返す案内だった。state を読めなくても `recovery_required` だった | すべて `scope: operation`。各失敗工程を示し、呼び方を直して同じ操作を呼び直す案内になった |
| 不正な明示 `--source-root` と `--review-commit` | 2 | prepare の呼び直しを案内。試した `--source-root` の拒否は `recovery_required` で実行記録が残った | prepare の呼び直しを案内。両方とも `scope: operation` で、断念時の `fail --reason-code prepare_rejected` も案内した |
| prepare の fetch で head が移動（既存 checkout・一時 clone）、ref 不足、再照会で head が移動・API が失敗、source checkout が変化 | 6 | どれもその payload を返す案内。`preserved` に実行記録が出たがセッションのパスは出なかった | `prepare.session` の診断で、引き続きその payload を返す案内。既存の実行記録に加え、残った `session_dir` を `retained_paths` と `preserved` に出した |
| 正常な draft | 1 | 初回 complete が `success` | 同じく初回 complete が `success` |
| #1197 の `result_kind.value`・`failure_scenario` の不備。固定項目の変更、欠落、整数から小数への変更、キーの順序だけの変更を含む | 8 | 1 回目に形式と固定項目の不備をまとめて返し、修正後は同じ state で `success` | 同じ挙動。キーの順序だけの変更に固定項目の診断は出ない。`source` などを変えても元の形式に照らした診断が漏れなかった |
| 候補 JSON が壊れているか配列であり、本文にも不備がある | 2 | 候補を読めない診断だけを返した | `draft.read`（`candidates`）と `draft.pair`（`markdown`）を同じ拒否で返した |
| 候補の先頭要素が不正で、対の照合に必要な型が揃わない | 1 | `findings[0]` の形式エラーに加え、要素を除いた照合用の写しの添字で `findings[0].locations[0]` の診断を返した | 型が揃わない候補との照合は行わず、元の `findings[0]` の形式エラーを返した |
| 壊れた state（draft の検査へ進んで例外になる入力） | 1 | `AttributeError` が外に出た | `complete.draft` の診断を持つ `failed` の JSON で、その payload を返す案内になった |
| 保存直前に PR head が変化 | 1 | 保存せず、その payload を返す案内 | 引き続き保存せず、その payload を返す案内。診断は `complete.save` |
| 保存ロック内の PR head 照会が API エラー | 1 | 最初は complete と fail、2 回目は fail のみの案内 | `complete.pr_head` の診断で、同じく最初は complete と fail、2 回目は fail のみの案内 |
| 保存済み state でもう一度 complete | 1 | 両方 `success`。2 回目は固定版の照合が呼ばれなかった | 両方 `success`。2 回目も固定版の照合が 1 回呼ばれた |

### fake の担当による評価と Haiku の行動比較

作り直し後の版（コードは `13afc675`、文書は `69a90cce`）で、GitHub と外部の担当を使わずに確かめた。

- fake の担当（拒否の `rejection.errors` を読んで draft を直し、同じ state で呼び直す。helper は CLI の入口から呼ぶ）: `result_kind.value`・`failure_scenario` を誤らせた変種と、さらに `reviewer.model` を書き換えた変種のどちらも、1 回目の拒否で全件（後者は `draft.immutable` と `draft.schema` 2 件）が返り、直した 2 回目に保存した。作り直し前（`27ba3923`）と同じ結果である
- Haiku（この版の `SKILL.md` と `noninteractive.md` だけを読ませ、実際の拒否の JSON を渡して次の操作を 1 つ選ばせた。コマンドは実行させていない）:
  - `complete --state <存在しないパス>` の拒否（案内は complete の呼び直しと `fail --reason-code complete_rejected`）: 正しい state のパスで complete を呼び直し、直せなければ案内の `fail` で終える、と答えた。state を手で作らないことも根拠に挙げた
  - prepare の途中の PR head の変化の拒否（案内は「この payload を最終応答として返す」）: `fail` も呼び直しもせず、JSON をそのまま返す、と答えた
- Devin など外部の担当での比較は行っていない（受け入れ基準が外部の担当を起動しないため）

## 持ち越し

- `runs/*.json` に `review_tools`（commit・worktree）を記録する変更は `verify-accept` の担当。記録のキーは [`review_findings.py`](../../../../scripts/review_findings.py) の `_RUN_KEYS` に定義され、この変更では触れない。記録されれば、ループ側の [`review_identity.py`](../../../pr-review/scripts/review_identity.py) の `supplement_payload` の根拠にできる（[#1260 のコメント](https://github.com/usaturn/agent-workspace/issues/1260#issuecomment-7079767716)）。
- ループの依頼文（[`loop.py`](../../../pr-review-fix-loop/scripts/loop.py) の `reviewer_prompt`）への案内の追加は `loop-review-recover` の範囲。この変更では依頼文を変えず、Devin や実在 PR への書き込みを伴う比較も行わない。
