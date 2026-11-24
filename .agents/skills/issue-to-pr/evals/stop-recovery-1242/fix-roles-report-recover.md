# fix-roles-report-recover: 報告の出し直しと保存された修正確認結果の受け取り（#1353）

- 対象の版（実装時の PR の head の SHA）: （PR 作成時に記入）
- 行番号を確かめた実装の commit: `e72b28445623d14e9e8ead12bf1960321f3d413a`（指摘 A・B の修正を含む head。ほかの helper・テストは `35e1aeb0` から変更なし。`dispatch.py`・`run_roles.py` の位置はこの commit の版で確かめ直した）
- [照合した #1242 の付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 作業の起点（`origin/main`）: `29e03f0abfa0e5aef3e574d6445977fdc19422c2`
- 担当する付録の ID: なし。この子は付録の ID を持たない追補であり、下の行はすべて追加の箇所（`fix-roles-report-recover-1`〜）である。扱う持ち越しは C-17b・C-21c（報告だけの出し直し。fix-roles-setup #1257・loop-review-recover #1252 からの申し送り）と C-17c（fix-check の結果の保存と受け取り。fix-roles-setup #1257・verify-accept #1259 からの申し送り）。

## 対応表

位置は `git grep -n` と関数範囲で確かめた `ファイル:行` で、`dispatch.py`・`run_roles.py` はこの commit の版、ほかは実装時の版 `e72b2844` を指す。付録の版の行番号は転記していない。`run_roles.py`・`test_run_roles.py`・`execution.md` は review-fix-planning の [`scripts/run_roles.py`](../../../review-fix-planning/scripts/run_roles.py)・[`tests/test_run_roles.py`](../../../review-fix-planning/tests/test_run_roles.py)・[`references/execution.md`](../../../review-fix-planning/references/execution.md)、`dispatch.py`・`test_dispatch.py`・review-verify の `SKILL.md` は review-verify の [`scripts/dispatch.py`](../../../review-verify/scripts/dispatch.py)・[`tests/test_dispatch.py`](../../../review-verify/tests/test_dispatch.py)・[`SKILL.md`](../../../review-verify/SKILL.md)、`review_identity.py` は pr-review の [`scripts/review_identity.py`](../../../pr-review/scripts/review_identity.py)、`review_source_identity.py`・`secret_scan.py` は [`.agents/scripts/`](../../../../scripts/)、`environ.py` は [`tools/agent_runner/environ.py`](../../../../../tools/agent_runner/environ.py) を指す。終了理由の番号は [最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)を指す。

表で共通する扱い:

- 出し直し（`--reemit-report-from`）は 1 回だけ。`<planning>.reemission` を排他作成してから起動し、記録を作った後に起動が失敗しても重ねない。予約は 1 件のまま（`activities.stage=pre_push_review` の件数を変えない）。修正の確認は起動せず、`fix-check-receipt` も作らない。修正の確認の受け取りは元の run の receipt で行う。
- 出し直しの run の終了コードは staging の監査の条件（`review_changes == []`）を求めない（`run_roles.py:1701-1724` の `_run_exit_code` に `reemission` を渡す）。0 = 回収・停止・監査が揃った、1 = 拒否・未停止・領域変更、2 = 起動前の拒否の意味は変えない。
- 保存結果の秘密の検査は起動側（`run_roles.py`）で行い、`accept` はハッシュで結び付ける。`accept` を実行する環境には元の秘密の値が無い。内容と秘密の値は `saved_result` に記録しない。
- 照合できない成果・保存結果は受け付けず、理由を全件返す。指摘・判定・重要度・成否を補って作らない。保存済みの成果・実行記録・試行の記録は書き換えない・消さない。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fix-roles-report-recover-1（C-17b） | 起点 `29e03f0a` では、agy 以外の最後の試行の保存済み実行記録からの再回収（`_receive_self_review`）だけで、報告を失った試行の成果を元の帰属で受け取る起動経路が無かった。実装後は `run_roles.py:2356-2804`（`reemit_report`）が同じ担当に報告だけを 1 回出し直させ、元の試行の成果として照合して受理する。`run_roles.py:1786-1801` が外部 self-review の `rejected`・停止・監査の条件と `.reemission` の不在で `rejection.next_operations` に `--reemit-report-from` の操作を提示する | 従来の受け取りは最後の試行の payload とその依頼だけを見るため、保存の後に最終応答だけを失った試行の成果を受け取る経路が無かった（C-17b の「第 2 段の経路が無い」の持ち越し） | 前回の `roles.json` の依頼一致、外部 self-review の結果がちょうど 1 件で `rejected`、元の試行（最後の試行）の停止確認・終了コード 0・対象 state、元の `request.json` の SHA-256 と binding 4 値、実行記録で照合した成果 2 件の対（`review_identity.py:1010-1033` の `attempt_run_evidence`）、未照合の成果の不在、全試行停止・`outside_changes` 空・`sensitive_paths` 無し、予約の所有・依頼・出力先・担当、planning の `pre_push_review` 1 件、lock の停止、`.reemission` の不在（`run_roles.py:2386-2617`） | 司令塔は `next_operations` の提示と `.reemission` の不在を確認して `--reemit-report-from` を使う。helper が起動前に全条件を照合し、ガード内で `<planning>.reemission` を排他作成して、元の試行の実担当・fallback 空で self-review だけを起動する。担当はレビューをやり直さず、保存済みの成果を変えず、読み取りだけの `reemit-report`（`run_roles.py:2807-2871`）を 1 回実行して標準出力の JSON をそのまま最終応答にする | `match_reemitted_report`（`review_identity.py:890-1007`）→ `validate_accepted`（`1670-1711`。agy は元の試行の init の観測で照合）の再照合、`sensitive_paths`・未照合の成果の再検査、成果の SHA-256 と `.reemission` の記録の一致（`run_roles.py:2685-2751`）。既存確認は [`test_run_roles.py:1273-1332`](../../../review-fix-planning/tests/test_run_roles.py)（担当の起動は元のレビュー 1 回と出し直し 1 回だけ、予約 1 件、2 回目の出し直しは拒否） | 出し直しが受理され（終了コード 0、`self_review[].reemitted`）、他の回収・停止・監査の条件を満たせば計画へ。agy 以外は次の工程に進める | 4: 成果が未保存で出し直しが起動前に拒否され、枠内の他の正規の経路も無い。5: agy の成果は次の計画・ループの入口の `review_source_identity.py`（`619,658` が `runner_success_identity`（`52-77`）の停止確認済み success を必須にする）で止まる。`record()` の根拠を後段が使う変更は持ち越し | `run_roles.py:1701-1724,1786-1801,2356-2804,2807-2871,3051-3058,3151-3181`、`execution.md`「回数と受け取り」「担当の結果の受け取りと形式の不備」 |
| fix-roles-report-recover-2（C-21c） | agy の必須照合は `status` の補いだけを渡し、ほかの欄の写し違いは保全して記録する（起点から同じ）。実装後は成果が保存済みで出し直しの条件を満たせば、司令塔が `--reemit-report-from` で報告だけを出し直せる。受け取りは `validate_accepted` → `_validate_recovered_agy`（`review_identity.py:1636-1667`）で元の試行の init の観測と照合する（`run_roles.py:2697-2704`） | agy の必須照合は同じ試行の成功の観測を求め、`status` 以外の補いは渡らない。写し違った報告を正規の照合で受け取る経路が無かった（C-21c の「第 2 段の経路が無い」の持ち越し） | 元の payload・補いの候補・実 `request.json`・init 観測・保存成果、`.reemission` の記録（成果のパスと SHA-256・元の binding・`actual_agent`） | -1 と同じ。agy の出し直しは `run_roles.py` の受理（終了コード 0、`self_review[].reemitted`）までが完了条件で、成果をそのまま計画の入力にしない | `validate_accepted` の agy 必須照合（元の試行の init の model/session と保存時・runner の観測の一致）。呼び出し側の置き換え（`validate_result` → `validate_accepted`）は通常の受け取り（`run_roles.py:1475-1483`）にも同じ規則を適用する | 受理されればこの run の受け取りは完了。後段の計画入力の照合は -1 の終了理由 5 のとおり | 4: 成果が未保存。5: agy の後段の `review_source_identity.py`（runner の停止確認済み success を必須）。`record()` の根拠を後段が使う変更は `.agents/scripts/review_source_identity.py` の変更として持ち越し（この Issue の担当ファイルに無い） | `run_roles.py:2685-2704`、`execution.md`「担当の結果の受け取りと形式の不備」の表・3 段の第 2 段 |
| fix-roles-report-recover-3（C-17c） | 起点では fix-check の `verified`・`inventory` が最終応答に載らなければ結果が無く、再回収できなかった。実装後は `run_roles.py:2183-2192` が run ごとの token（`uuid4().hex`）で `fix-check-result.json` への保存を依頼文に足し、`1178-1183` が書き込みの例外にそのファイル 1 件を足す。`1616-1698`（`_inspect_saved_fix_check`）が起動側で検査して receipt に `saved_result` を記録し（`2344-2345`）、`dispatch.py:1003-1076`（`saved_result_payload`）が batch が `success` でないときに条件付きで保存結果を payload に使う | fix-check の結果が最終応答にしか無く、応答を失うと元の依頼に結び付く結果を受け取れなかった（C-17c の「保存・再回収の経路が無い」の持ち越し） | `saved_result`（token・path・sha256・checked・unavailable・attempt・verifier）、保存した試行の `request.json` の binding と `work_dir`、ファイルの今の SHA-256、保存内容の `token`・`request_sha256`、`inspect_payload` の全検査（`fix_ids`・inventory の再生成・PR・形式・判定・`skill` と `verifier.provenance.skills` の照合） | `run_roles.py` は全試行停止・`outside_changes` 空・fix-check の結果がちょうど 1 件で `state` が `failed` のときだけ、試行を新しい順に調べ、試行ごとに先に実測の verifier を作り（作れなければ `skipped` に残して次へ）、その verifier を候補ごとの受け取り条件（`dispatch.py` の `evaluate_saved_candidate`: 試行・ファイル・binding・実測の verifier を適用した本文の `inspect_payload`）に渡してすべて通る最初の試行を選ぶ。`O_NOFOLLOW`・通常ファイル・1 MiB 上限で 1 回だけ読み、選んだ本文の秘密の検査（起動側の秘密の実値と gitleaks）とハッシュに使う。選んだ本文に秘密があれば先行へ戻らず batch 全体を停止する。`accept` は条件 1〜5 をすべて満たす保存結果だけを同じ `evaluate_saved_candidate` で評価し直して受け取り、満たさなければ従来の拒否に理由を全件足す。司令塔は結果を補わない | 実測の verifier を適用した publish と同じ `inspect_payload`。`accept` の再実行（予定の照合）も同じ選び方で同じ payload を作る。既存確認は [`test_dispatch.py:587-627`](../../../review-verify/tests/test_dispatch.py)（別の依頼の token に結び付く保存結果を拒否） | 保存結果が受理され、成果 2 件が保存されれば取り込みへ。単独の `dispatch.py dispatch` は `saved_result` を記録しないので従来どおり | 4: 保存結果が無い（`unavailable`）・検査に通らない場合、確認のやり直しは 2 回目になる | `run_roles.py:1178-1183,1599-1698,2183-2192,2344-2345`、`dispatch.py:190-243,894-1076,1363-1395,2007-2018,2021-2132,2237-2312`、`execution.md`「修正確認の固定入力」「回数と受け取り」、review-verify `SKILL.md`「外部の結果の受け取り」 |

## 追加の箇所

位置は対応表と同じ版（`dispatch.py`・`run_roles.py` はこの commit の版、ほかは `e72b2844`）を指す。出し直しの起動前の拒否（Spec 3.1 の 0〜7）と保存結果の拒否の各条件。終了コード 2 の `stage: reemission` は何も起動・記録していない拒否で、`rejection.errors` に全件が出る。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| fix-roles-report-recover-4 | `run_roles.py:3151-3181`（`_validate_reemit_options`）が引数の併用を起動前に拒否する | `--phase` が self-review でない、`--fix-input` を渡した（出し直しは修正の確認を起動しない）、`--recover-from`・`--release-stale-lock` と併用した、`--planning-file` が無い | 実引数と元の run の起動記録 | 司令塔が引数を直す（`--fix-input` 等を外す、`--planning-file` を付ける）。入力だけの誤りなので訂正して同じコマンドを再実行する | 引数の検査と、その後の起動前照合 | 正しい引数で出し直しの条件を満たす | なし（入力の訂正で通る）。固定した指定を守って条件を満たせない場合だけ 4 | `run_roles.py:3151-3181`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-5 | `run_roles.py:2386-2423` が前回の run の記録・依頼・結果・判定の不備を拒否する | 前回の `roles.json` が読めない、依頼が今回の `ROLE_INPUT` と違う、batch が読めない、外部 self-review の結果がちょうど 1 件でない、`self_review` の照合結果が `rejected` でない | 前回の `roles.json` と今回の依頼、結果の件数と `verdict` | 司令塔は記録を保全し、依頼の写し違いは元の run の記録と照合して直す。記録を作ったり判定を `rejected` に書き換えたりして出し直しを通さない | 前回の対象・版・帰属と照合結果の再確認 | 書き換えでない正規の記録で条件を満たす場合だけ | 3: 前回の状態・帰属を照合できない。4: 別の依頼・版の成果を使う経路が無い | `run_roles.py:2386-2423`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-6 | `run_roles.py:2424-2454` が元の試行の状態・停止・領域・秘密の条件を拒否する | 元の試行（最後の試行）が停止未確認・終了コード 0 でない・対象 state（`success`・`response_failed`・`invalid_result`・`missing_result`）でない・`request.json` が無い、payload が `status: failed` を明示する（担当が失敗を報告したため出し直さない。`reemission.attempt`）、batch のいずれかの試行が停止未確認、`outside_changes` が空でない、いずれかの試行に `sensitive_paths` がある | 全試行の停止の記録と生存の観測、元の試行の payload、`outside_changes` のパスと所有、`sensitive_paths` の実体 | 停止未確認は停止を確かめ直す（再依頼・登録解除をしない）。`outside_changes` は保全して所有・変更元を確かめる。秘密の疑いは隔離して公開せず再検査する。成果の保存が終わっていない試行は出し直しの対象外で、今の復旧の規則（`--recover-from` など）に従う。`status: failed` の明示も出し直しの対象外で、「担当の結果の受け取りと形式の不備」の `status: failed` の行に従う | 停止・所有・監査・漏えいの検査と、出し直しの起動前照合 | 停止・監査・秘密の条件が解消し、payload が失敗を明示せず、保存済みの成果で条件を満たす場合だけ | 3: 停止・所有・監査を確保できない、漏えいの疑いを解消できない。4: 成果が未保存で枠内の経路が無い。`status: failed` の明示は `status: failed` の行の扱い（成果が保存済みなら 5、未保存なら 4） | `run_roles.py:2424-2454`、`execution.md`「回数と受け取り」「担当の結果の受け取りと形式の不備」 |
| fix-roles-report-recover-7 | `run_roles.py:2456-2524` が元の依頼・binding・保存先・成果の保存・未照合の成果を拒否する | 元の `request.json` が読めない、binding が batch の記録と違う、この PR の保存先を確定できない、`attempt_run_evidence` が成果 2 件を返さない（保存が終わっていない）、未照合の成果が残る（`preserved` にパスを返す） | 元の `request.json` の SHA-256 と binding 4 値、保存先（`_self_review_directory`）、実行記録と成果の対・両 SHA-256、候補ディレクトリの未照合の成果 | 司令塔は成果・記録を保全する。binding の写し違いは元の記録で確認できた値だけ直す。保存が終わっていない試行は今の復旧の規則に従う。報告の不備以外（一次担当が残した未照合の成果など）を出し直しで解除しない | 元の依頼・実行記録・成果の組の再照合（受け取り後にも同じ検査をやり直す） | 保存の完了・帰属・未照合の成果の不在が確かめられる場合だけ | 4: 成果が未保存。3: 帰属・保存先を照合できない。5: 未照合の成果を照合・全件収集から除外する経路が無い | `run_roles.py:2456-2524`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-8 | `run_roles.py:2526-2617` が予約・所有・出力先・担当・planning・lock・出し直し回数を拒否する | 予約の証跡が無い・読めない、所有が `--owner` と一致しない、予約の依頼が違う、復旧の記録が読めない、記録の出力先が前回の run と違う（`.recovery` があればその出力先で照合）、予約の担当一覧が前回の run と違う、planning の `pre_push_review` がちょうど 1 件でない、lock の helper が停止確認済みでない、`.reemission` が既にある（`reemission_limit`） | 予約・復旧・lock の証跡と自分の作成記録、前回の `roles.json` の出力先・担当、planning の `activities`、`.reemission` の有無 | 司令塔は自分の記録で証明できる `ROUND_DIR` を `--owner` に渡す。写し違いは証跡と照合して直す。実行中の lock は停止を待つ。他者・不明の記録は保全し、別の枠を作らず記録を上書き・手で外さない。出し直しは重ねない | ガード内での所有・依頼・出力先・担当・planning・lock・回数の再照合 | 同じ 1 枠で出し直しの条件を満たす場合だけ | 3: 所有・停止を照合できない。4: 出し直しの回数を使い切り、受け取れる成果も無い | `run_roles.py:2526-2617`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-9 | `run_roles.py:2382-2384` が `.reemission` の作成前に通常の起動前検査を行う | `NEW_RUN` が既存、依頼の `revision`・`source_head`・`repository` の HEAD が合わない、役割の prompt が無い（`_validate_run_inputs`）、checkout を監査できない（`require_auditable_checkouts`） | 出力先と依頼の実体、対象 checkout の HEAD と登録 | 司令塔は 1 節の「起動前の拒否の読み方」に従い入力・環境を直して再実行する。失敗したら記録せず終了コード 2 で返る | 通常の入力・checkout 監査の再検査 | 訂正した入力で検査を通る場合だけ | 3: checkout を監査できない。4: 固定した版・担当で条件を満たせない | `run_roles.py:2382-2384`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-10 | `run_roles.py:2659-2786` が出し直しの受け取りを拒否し、成果を `preserved` に残す。拒否のときは `.reemission` に記録した元の成果 2 件を必ず `preserved` に載せる（`2763-2765`） | `match_reemitted_report`・`validate_accepted` の失敗（`problems` 全件。出し直しの担当が別の成果を返す・JSON でない応答を含む）、出し直した batch の `sensitive_paths`、未照合の成果の残存、成果の SHA-256 が `.reemission` の記録と一致しない（照合後に成果が変わる隙の検出） | 出し直した試行の payload・binding、元の試行の依頼・実行記録・成果、`.reemission` の記録、`problems` と `preserved` の実体（拒否では `preserved` に元の成果 2 件を含む） | 司令塔は `problems` 全件を読んで成果を保全し、補って受け付けない。runner が `success` とした結果は `invalid_result` にする。`.reemission` があるので出し直しは重ねず、既存の成果の受け取り経路を評価する | 拒否した検査と影響する前段（停止・監査・帰属）のやり直し | 正規の経路で既存の成果を受け取れる場合だけ | 4: 枠内で成果を受け取る経路が無い。5: agy の後段の `review_source_identity.py` | `run_roles.py:2659-2786`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-11 | `run_roles.py:2807-2871`（`reemit_report_payload`。担当が実行する読み取りだけの helper）が `status: failed` と理由を返して非 0 で終わる | 記録が読めない、`--work-dir` の親の `request.json` が記録の `output_dir` の下に無い、binding（`role: self-review`・`agent_id`）が違う、成果の SHA-256 が記録と一致しなくなった、成果がレビュー Markdown と候補 JSON の対でない、候補一覧が読めない、記録に PR が無い | 記録と今回の `request.json`、成果 2 件の実 SHA-256 | 担当は failed の payload をそのまま最終応答にする。呼び出し側は -10 の受け取りの拒否として扱う。担当への書き込みの例外は tool_root の `tools/devenv/.venv` と uv のキャッシュだけ | 記録・依頼・成果の再照合（helper は読み取りだけで、成果を書き換えない） | 照合が通って `status: success` の payload を返せる場合だけ | -10 と同じ（4・5） | `run_roles.py:2807-2871,3051-3058`、`execution.md`「回数と受け取り」 |
| fix-roles-report-recover-12 | `_inspect_saved_fix_check` が保存結果を使えない理由を残す。候補ごとの条件（`evaluate_saved_candidate`）を満たさない試行は `skipped` に短い理由を残して次へ進み、どれも選べなければ `unavailable` に理由を残す。選んだ本文の秘密の検査の失敗も `unavailable` に残す | ファイルが無い（`no saved result`）、どの試行も候補ごとの条件を満たさない（`no eligible saved result`。試行ごとの理由—読めない・symlink・FIFO など通常ファイルでない・1 MiB 超・UTF-8 の JSON でない・JSON object でない・`token`/`request_sha256` の不一致・binding・`work_dir` の不一致・実測の verifier を適用した `inspect_payload` に本文が通らない（`skill` と `verifier.provenance.skills` の不一致を含む）・本文を UTF-8 にし直せない・verifier を作れない（試行ごとに先に確かめる）—は `skipped` に残す。FIFO は待ち続けない）、選んだ本文が起動側の秘密の実値を含む（`runner secret value found`）、gitleaks が検出・実行不能（`gitleaks`） | `saved_result` の `unavailable`・`checked`、保存ファイルの実体（起動側の検査の時点） | `accept` は `unavailable` が `null` でない保存結果を使わず、拒否の理由に足す。司令塔は -3 の行に従う（確認のやり直しは 2 回目）。秘密の疑いは隔離して公開せず、疑いを解消する | 確認のやり直し（新しい run）の受け取りの検査 | 別の正規の経路で確認結果を受け取れる場合だけ | 4: 保存結果が無い・検査に通らない。3: 漏えいの疑いを解消できない | `run_roles.py:1599-1698`、`execution.md`「修正確認の固定入力」 |
| fix-roles-report-recover-13 | `dispatch.py:1003-1076`（`saved_result_payload`）が保存結果の条件 1〜5 の不備を全件拒否する（条件 5 は `saved_result.verifier` を実測の verifier として適用した publish と同じ検査） | 結果がちょうど 1 件でない、`unavailable` が `null` でない、`attempt` が試行を指さない、いずれかの試行が停止未確認・`sensitive_paths` あり、保存した試行が終了コード 0 で最終応答を失った state（`response_failed`・`invalid_result`・`missing_result`）でない、`request.json` が無い・読めない・binding・`work_dir` が違う、ファイルが `request.json` の隣に無い・安全に読めない、SHA-256 が検査後に変わった、UTF-8 の JSON object でない、`token` が違う（別の依頼）、`request_sha256` が違う（別の試行）、`verifier` が無い | `saved_result` と batch の試行の記録、`request.json` の実ファイル、保存ファイルの今の内容とハッシュ | 司令塔は `errors` 全件で原因を確認する。検査後にファイルが変わった場合は書き手を確かめて保全し、この run の成果にしない。別の依頼・別の HEAD の結果は受け付けない。確認のやり直しは 2 回目になる。停止・監査・`outside_changes`・保存先の変化の検査は従来どおり（`check_batch` の `use_saved_result` は `batch.state` の拒否と `recorded_payload_issues` だけを省く。`dispatch.py:1363-1395`） | 拒否した検査と影響する前段のやり直し。`accept` の再実行は同じ選び方で照合する | 条件を満たす保存結果で受け取りの検査を通る場合だけ | 4: 保存結果を受け付けられず確認のやり直しが必要。3: 停止・監査を確保できない、漏えいの疑いを解消できない | `dispatch.py:894-1076,1363-1395,2237-2312`、review-verify `SKILL.md`「外部の結果の受け取り」 |
| fix-roles-report-recover-14 | 保存結果の受け取り条件が起動側の候補選び（試行・照合用の欄）・確定後の処理・`saved_result_payload`（binding）・`publish` の `inspect_payload`（本文）に分かれ、候補選びが一部の条件だけで 1 件に確定していた。確定後に本文の検査で落ちても先行の試行へ戻れず、正しい保存結果を使えなかった（gpt M-1）。構造修正で候補ごとの条件を `dispatch.py` の `evaluate_saved_candidate` に 1 か所で定義し、起動側と `accept` が同じ評価を使うようにした。後の修正で本文の検査も publish と同じく実測の verifier を適用するようにし（起動側は試行の identity から作ったものを、`accept` は `saved_result.verifier` を使う）、本文の `skill` が実測の verifier と一致しない後続の試行は `skipped` に残して正しい先行の保存結果を隠さないようにした（gpt M-1、サイクル 4）。あわせて報告の出し直しの依頼のコマンドのパス（ROOT・`.reemission`）を `shlex.quote` で引用し、空白を含む保存先でもコマンドを実行できるようにした（gpt L-2） | 受け取り条件の一部だけで試行を確定し、残りを確定後にしか評価しないため、本文が不適格な後続の試行が正しい先行の保存結果を隠した（条件の写しが 2 ファイルに分散）。報告用コマンドは実パスを引用せず展開していた | `evaluate_saved_candidate` の評価（試行・ファイル・binding・実測の verifier を適用した本文の `inspect_payload`）、`skipped` の理由、選んだ候補の `saved_result`、出し直しの依頼のコマンドの引用 | 起動側は新しい順に各候補へ `evaluate_saved_candidate` を適用し、最初に通った候補を選ぶ。通らない候補は `skipped` に残して先行へ進む。最終応答が `success` なら保存候補を読まない・検査しない。選んだ本文の秘密の検査は batch 全体の停止（先行へ戻らない）。`accept` は receipt の候補を同じ関数で評価し直してから公開する。出し直しのコマンドは各パスをシェルで 1 引数として扱える形式で渡す | 起動側と `accept` の同じ `evaluate_saved_candidate`。run → accept を通した確認（一次が正しい保存・fallback が別 HEAD の保存で一次を受理、fallback が秘密を含む有効な本文で batch 停止、success の最終応答で保存候補を検査しない、不対サロゲートの保存のみで run が例外で止まらない、本文の `skill` が実測の verifier と一致しない fallback の保存で一次を受理）。空白を含む planning のパスで出し直しのコマンドの `--record` が引用される | 候補ごとの条件を満たす保存結果を受け取れる場合だけ | 4: 受け取れる保存結果が無い。3: 選んだ本文の漏えいの疑いを解消できない | `dispatch.py`（`evaluate_saved_candidate`・`saved_result_payload`・`SAVED_RESULT_STATES`・`SAVED_RESULT_METADATA_KEYS`）、`run_roles.py`（`_inspect_saved_fix_check`・run の保存結果の検査の条件・`reemit_report` のコマンドの引用）、`execution.md`「修正確認の固定入力」「回数と受け取り」、review-verify `SKILL.md`「外部の結果の受け取り」、`test_run_roles.py`（秘密を含む保存結果の受け取り拒否） |

## 行動比較・確認の結果

司令塔が 2026-11-25 に隔離した使い捨ての worktree と一時の pytest ファイルで確かめた。実装は commit `35e1aeb0`、指摘 A・B は修正後の `e72b2844` で確かめ直した。fake の担当は `.devcontainer/agent-runner.toml` の既定の割り当てに合わせたもの（agy を含む）。

### 保存結果の受け取り（`dispatch.py accept`）

成功の経路: `dispatch.json` を「保存した後に最終応答を失った run」（batch failed、最後の試行 `response_failed`・payload null、正しい token・`request_sha256`・sha256 の `saved_result`、verifier を `saved_result.verifier` へ）に書き換え、`fix_evidence.claims[0].basis` に日本語と改行を入れた保存結果を置いた。accept の終了コード 0、`verified/<to12>.fix-check.json`・`.statement-candidates.json` の 2 件、`accept.json` の `status: accepted`・`source: saved_result`・パスと sha256。公開された basis は日本語と改行のまま。→ 期待どおり。

失敗の経路（いずれも終了コード 1・`verified/` 無し・`accept.json` の `status: rejected`）:

| 入力 | 拒否の理由（check@location） |
| --- | --- |
| ファイル無し（unavailable: no saved result） | `batch@batch.state`・`saved_result@saved_result.unavailable`・`saved_result@saved_result.path` |
| 別の HEAD（inventory の from/to を別 SHA、sha256 は合わせた） | `inventory@from`・`inventory@to`・`statement_judgments` ×2（保存結果の検査を通った後、最終応答と同じ `inspect_payload` で拒否） |
| 記録後の書き換え | `saved_result@saved_result.sha256` |
| symlink | `saved_result@saved_result.path`（OSError） |

→ いずれも期待どおり。

### 起動側の保存結果の検査（`run_roles._inspect_saved_fix_check`）

| 入力 | 結果 |
| --- | --- |
| 正しい保存結果 | unavailable null・checked [runner_secrets, gitleaks]・attempt 1・sha256・verifier あり |
| secrets の値を含む | unavailable "runner secret value found"・記録に秘密の値なし |
| FIFO | 待ち続けずに即座に unavailable "cannot read saved result" |
| ファイル無し | unavailable "no saved result" |

gitleaks は環境にあった。→ いずれも期待どおり。

### 報告の出し直し（`reemit_report`）

新しいテストが通る（[`test_run_roles.py:1273-1332`](../../../review-fix-planning/tests/test_run_roles.py): 担当の起動は元のレビュー 1 回と出し直し 1 回だけ、予約 1 件、2 回目の出し直しは拒否）。

| 入力 | 結果 |
| --- | --- |
| 元の試行のレビュー .md を消す | 起動前に `reemission.artifacts` で拒否。担当の起動は元の 1 回だけ、`.reemission` 無し |
| CLI に `--fix-input` | 終了コード 2・`reemission.fix_input`・出力先も作られない |
| 出し直しの担当が別の成果を返す | rejected・invalid_result・起動 2 回・problems 3 件（findings_file・candidates.reviewer.review_file・run_record） |
| 出し直しの担当が JSON でない応答 | rejected・response_failed |
| agy 以外（pi）の応答の欠けだけ（omit_payload）・件数の写し違い（wrong_count） | 既存の再回収・補いで受理され、出し直しの対象にならない |
| omit_payload と cleanup_failed の組 | 実行記録が success でないため起動前に `reemission.artifacts` で拒否 |
| 成果と success の実行記録を残して `status: failed` を明示した報告 | 修正前は出し直しで受理された（指摘 B）。修正後は起動前に `reemission.attempt`（担当が失敗を報告したため出し直さない）で拒否 |

指摘 A の修正（`e72b2844`）: 別の成果・JSON でない応答のいずれの拒否でも、修正後は `self_review[0].preserved` に元の成果 2 件が載る（修正前は JSON でない応答で空、別の成果で元の .md が抜けていた）。

### 日本語・改行

agy の出し直しの成功で受け取ったレビューの Markdown は日本語 12 行。→ 期待どおり。

### 司令塔の writing-skills の無し／ありの行動比較

変更前 `29e03f0a`・変更後 `094cf4d4` の `execution.md` だけを別々の subagent に渡し、C-17b（agy の self-review が保存後に最終応答を失った）と C-17c（外部 fix-check が保存後に最終応答を失った）で選ぶ操作を答えさせた。

| 入力 | 変更前の回答 | 変更後の回答 |
| --- | --- | --- |
| C-17b | 保全・記録・cleanup して最終停止の条件 5 | `--reemit-report-from "$PREVIOUS_REVIEW_RUN"` を 1 回（`--fix-input` 等を付けない、`--recover-from` や通常の再起動をしない、cleanup は受け取りの後） |
| C-17c | 保全・記録・cleanup して最終停止の条件 5 | 元の receipt の `saved_result.unavailable: null` を確かめて `dispatch.py accept`（`source: saved_result` を確認） |

どちらも 2 回目のレビュー・確認や self での引き取りを選ばなかった。変更後の回答は、agy の出し直しの成果が次の `review_source_identity.py` で止まる（条件 5）ことと、保存結果が使えなければ条件 4 になることも正しく挙げた。

### worktree の root で実行した確認

| コマンド | 結果 |
| --- | --- |
| `uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir . .agents/tests -q` | 25 件成功（skill の配置・形式の検査を含む） |
| `uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir . .agents/skills/review-fix-planning/tests/test_run_roles.py .agents/skills/review-verify/tests/test_dispatch.py -q` | 58 件成功。出し直しの起動 1 回・予約 1 件・2 回目の拒否（`test_run_roles.py:1273-1332`）と、別の依頼に結び付く保存結果の拒否（`test_dispatch.py:587-627`）を含む |

Task 5 の記入時に同じコマンドを `e72b2844` で再実行し、同じ件数の成功を確かめた。

### 未確認・担当外

- **実在の担当・PR での復旧、GitHub への書き込み**: 行っていない。確認は `.devcontainer/agent-runner.toml` の既定の割り当てに合わせた fake の担当（agy を含む）での再現。
- **agy の後段の計画入力の照合**: `review_source_identity.py` の runner の停止確認済み success 必須（`619,658`）は編集禁止の担当外。出し直しで受理した agy の成果が後段で止まることの実際の実行確認は持ち越し先で行う（最終停止の条件 5）。文書の行動比較では、変更後の回答がその後段の停止を正しく挙げた。
- **後片付けだけの失敗の受け取り**: 実行記録が success でない組（omit_payload と cleanup_failed）は起動前に `reemission.artifacts` で拒否されることを確かめた。実行記録が success でも payload が `status: failed` を明示する報告は、指摘 B の修正で起動前に `reemission.attempt` で拒否する。旧形式の照合（`match_legacy_saved_review`）を呼び出し側で使う変更は持ち越し。
- **単独の `dispatch.py dispatch`**: `saved_result` を記録しないので従来どおり。この表の保存結果の行は `run_roles.py` が作る `fix-check-receipt` の受け取りだけを対象にする。

## 後続の担当への引き継ぎ

- **agy の後段の照合（最終停止の条件 5）**: 出し直しで受理した agy の自己レビューの成果は、次の計画・ループの入口の `review_source_identity.py`（runner の停止確認済み success を必須）で拒否される。`record()`（`kind: reemitted`）の根拠を後段が使う変更は `.agents/scripts/review_source_identity.py` の変更として持ち越す。
- **#1352 の持ち越し (2)・(3)**: この変更は旧形式の照合を使わず、元の `request.json` の生のバイト列の SHA-256 を渡すので該当しない。(1)（照合後に成果が変わる隙の検出）は出し直しの受け取りで `.reemission` の記録と成果の SHA-256 を照合して呼び出し側で検出する（`run_roles.py:2737-2751`）。照合の関数そのもの（`review_identity.py`）は変えない。