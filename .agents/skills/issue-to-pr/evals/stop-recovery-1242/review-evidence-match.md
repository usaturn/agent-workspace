# review-evidence-match: 受け取りの照合と回収の追加（#1352）

- 対象の版（実装時の PR の head の SHA）: （PR 作成後に記入）
- 行番号を確かめた実装の commit: `f524807db11242316720e06c3660bf6d3768e6cc`（Task 1〜4 の実装がそろった head）
- [照合した #1242 の付録](https://github.com/usaturn/agent-workspace/issues/1242#issuecomment-7074184076)の版: `8d5276e81b1ce3dc39eb9bdb317804bd504a8c77`
- 作業の起点（`origin/main`）: `5ce15e225f653daab85c249fc23b7a3a1553ef44`
- 担当する付録の ID: なし。この子は付録の ID を持たない追補であり、下の行はすべて追加の箇所である。扱う持ち越しは #1256 M-1（完全な応答と実行記録の照合）、C-17b・C-21c（報告だけの出し直し）、C-25b（後片付けだけの失敗の受け取り）、#1251 の helper の commit の記録（未実装・持ち越し）。

## 対応表（追加の箇所）

位置は実装時の版 `f524807d` の `ファイル:行` で、`grep -n` と AST の関数範囲で確かめた。付録の版の行番号は転記していない。`review_identity.py`・`review_run.py`・`review_run_record.py` は pr-review の [`scripts/`](../../../pr-review/scripts/)、`loop.py` は pr-review-fix-loop の [`scripts/loop.py`](../../../pr-review-fix-loop/scripts/loop.py)、`run_roles.py` は review-fix-planning の [`scripts/run_roles.py`](../../../review-fix-planning/scripts/run_roles.py)、`review_source_identity.py`・`review_findings.py` は [`.agents/scripts/`](../../../../scripts/) を指す。終了理由の番号は [最終停止の条件](../../../../recoverable-failures.md#最終停止の条件)を指す。

表で共通する扱い:

- 照合できない成果は受け付けず、理由を `PayloadRejected.problems` に全件返す。指摘・判定・重要度・成否を補って作らない。保存済みの成果・実行記録・セッションは書き換えない・消さない。
- 実行記録が無い担当・経路を、記録が無いという理由だけで拒否しない。`started` だけの記録、`inputs.request` が `null` の記録は、それだけでは拒否しない（確認 2・3・9）。
- 回収（出し直し・旧形式）で受け付けた成果も、agy は `validate_accepted` を必ず通す。呼び出し側の変更はこの子では行わない（下の「共有インターフェース」）。

| ID | 起きた事実 | 原因 | 確定に要る証拠 | 復旧の主体と手順 | 再検証 | 続けられる条件 | 実際に終了する具体的な理由 | 変更した helper・文書 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| review-evidence-match-1（#1256 M-1） | 起点 `5ce15e22` では補う欄の無い完全な応答を実行記録と照合しなかった。実装後は `review_identity.py:541-598`（`_complete_run_check`）を `supplement_payload` の `review_identity.py:1402-1406` が呼び、同じ試行の `success` の記録と成果のパス・両 SHA-256・PR・HEAD・依頼・件数を照合する。別の試行が保存した成果の対を指す完全な応答は `artifacts/run_record` で拒否する（確認 1） | 受け取りが payload と成果の対の検査だけで通り、同じ試行の実行記録が指す成果と一致するかを見ていなかった | `runs/` 直下の形式を満たす記録のうち binding 4 値が一致するもの（`review_identity.py:483-499`）、`outputs` の相対パスと両 SHA-256（`391-405`）、依頼の SHA-256。記録の依頼の SHA-256 が解析済み依頼の `model_dump_json()` の SHA-256 と一致すれば同じ依頼とみなす（`review_identity.py:564-575`。同じ内容の写しの `request.json` を使う既存テストのための Task 1 の contingency）。`success` の記録が複数一致する場合は 1 件に決まらないことを理由にする（`587-598`） | 司令塔は成果・記録を書き換えず、拒否の `problems` 全件を次の依頼に渡して同じ担当で取り直す。記録が無い・`started` だけ・`inputs.request` が `null` の記録は、それだけでは拒否しない | 新しい試行の記録と成果の組を同じ関数で再照合する。既存確認は [`test_review_run.py:1595-1642`](../../../pr-review/tests/test_review_run.py)（Task 1 の 1 件。補う欄の無い完全な応答で別の成果の対を指すものを拒否する） | 記録と一致する完全な応答、または記録が無い・`started` のみの試行の完全な応答を受け付けられれば計画へ | なし。照合の拒否だけでは run を終えない。再実行でも記録と成果が一致せず、未照合の成果を計画の入力から外す正規の経路もなければ 5 | `review_identity.py:483-499,502-538,541-598,1402-1406`、`test_review_run.py:1595-1642` |
| review-evidence-match-2（C-17b・C-21c） | `review_identity.py:890-1007`（`match_reemitted_report`）が、保存の後に最終応答だけを失った試行の成果を、新しい依頼で出し直した報告で受け取る。報告は新しい試行の binding、成果と実行記録は元の試行の依頼で照合する（確認 7）。元の試行と同じ依頼（`run_id`・`request_id` の組が同じ）なら出し直しではないとして拒否する（`941-942`）。`run_id` の一致は必須にしておらず、確認 7 は `run_id` を同じにした入力を使った | 従来の受け取りは最後の試行の payload とその依頼だけを見るため、報告を失った試行の保存済み成果を、元の帰属を保ったまま受け取る経路がなかった（C-17b・C-21c の「第 2 段の正規の出し直しと照合の経路がない」） | 元の試行の `request.json` とその SHA-256・binding 4 値（`916-920`）、元の試行の停止確認（`921-922`）、出し直した試行の成功・停止・payload（`923-929`）、payload の binding・PR・HEAD・件数、元の依頼と一致する実行記録 1 件と成果のパス・両ハッシュ（`955-989`） | 司令塔が同じ担当・同じ run で報告だけを出し直す依頼を出し、helper がこの関数で照合する。成果・記録は元の試行のものを使い、指摘・判定・重要度は補わない。出し直しの起動と予約はこの子の担当外 | `match_reemitted_report` の再照合。agy は `validate_accepted`（`review_identity.py:1670-1711`）→ `_validate_recovered_agy`（`1636-1667`）で元の試行の init の観測と照合する（確認 8） | 出し直しの報告が元の記録・成果と一致し、agy の必須照合も通れば受け付けて計画へ | 5: agy の成果を計画の入力にする後段（[`review_source_identity.py:619,658`](../../../../scripts/review_source_identity.py) が `runner_success_identity`（`52-77`）の停止確認済み成功を必須にする）は担当外で、runner の観測が無い・`unknown` の記録はなお計画の入力にならない。`record()` の根拠を後段が使う変更を持ち越す。出し直しの照合の拒否だけでは終了しない | `review_identity.py:843-877,880-887,890-1007` |
| review-evidence-match-3（C-25b） | `review_identity.py:738-839`（`match_legacy_saved_review`）が、旧 helper の `status: failed`・`failed_at: cleanup` の記録で保存済みの成果を受け付ける。`_legacy_record_problems`（`682-709`）が状態・停止・残ったパスを確かめ、`_retained_paths`（`604-679`）が payload の `retained_paths` か元の起動のセッション（`session_dir`・`temp_root`）で残ったパスを確かめる。空の `retained_paths`・`pr_ref` だけの申告は証拠にしない（`626-627`）。payload の `repository`・`pr_number`・`pr_head`・`reviewed_head` が欠けていても拒否する（確認 6） | 旧形式の記録は通常の受け取りでは `success` でないため拒否され（確認 5）、後片付けだけの失敗で保存済みの成果を使う経路がなかった | 記録の `status`・`failed_at`・`outputs`（`682-709`）、元の試行の停止確認、記録の `runner` 欄の `stop_confirmed`（あれば）、残ったパスの申告か `session.json` がこの記録を指し返すこと（`628-667`）、成果の対と両ハッシュ・依頼の SHA-256（`823` は `require_request=True`） | 司令塔は保存済みの成果・記録を書き換えず、この関数で受け取る。残ったパスはレビューディレクトリの外だけを受け付ける。`retained_paths` が無い旧形式では元の起動の `session_dir`・`temp_root` を渡す | 同じ関数の再照合。agy は `validate_accepted` → `_validate_recovered_agy` で元の試行の init の観測と照合する | 保存の完了・停止・残ったパス・成果の組がすべて確かめられれば受け付けて計画へ | 5: -2 と同じく後段の runner の `success` 必須が担当外。ただし -3 は runner の観測が無い・`unknown` の場合に限る（観測が init と一致していれば後段も通る）。残ったパスを確かめられない・停止を確かめられない記録は受け付けず、成果を残して報告する。停止を確認できない間は 3 | `review_identity.py:604-679,682-709,713-735,738-839` |
| review-evidence-match-4（agy の規則の共有） | `validate_accepted`（`review_identity.py:1670-1711`）が通常の受け取り・出し直し・旧形式の 3 つに同じ agy の必須照合を適用する。runtime が agy 以外なら何もしない（確認 8）。回収は `_validate_recovered_agy`（`1636-1667`）で元の試行の init の観測（先頭の完結した行）と照合し、runner の識別値の `None`・`unknown` は観測なしとして比較から外す（`1632-1633`） | `loop.py` と `run_roles.py` がそれぞれ `checked` を組み立てて `validate_result` を呼んでおり、回収した成果に同じ規則を適用する共通の入口がなかった | 受け付けた成果の種別（`PayloadSupplement`・`ReemittedReport`・`LegacySavedReview`）、元の試行の `request.json` と同じ試行の `stdout.log` の init・`worktree`（[`agy_identity.py:63-85`](../../../../../tools/agent_runner/agy_identity.py)）、保存済み候補一覧の `reviewer.runtime`・`model`・`provenance.session_id`、実行記録の `runner` 欄 | 呼び出し側（`loop.py:2053-2068`・`run_roles.py:1445-1459`）が `checked` の組み立てと `validate_result` を `validate_accepted` に置き換える。この子では呼び出し側を変更しない（下の「共有インターフェース」） | 確認 8 の 4 件（claude-code は何もしない・`unknown` は受け付け・`Attempt.identity.model` の食い違いは `ValueError`・記録の `runner.identity.model` の食い違いは `ValueError`） | agy の必須照合が通れば受け付ける。他 runtime の既存の受け入れは変えない | なし。この関数の拒否だけでは run を終えない。init の観測が読めない・`unknown` のままなら成果を計画の入力にできない（後段の runner 必須は -2・-3 の持ち越し） | `review_identity.py:1632-1633,1636-1667,1670-1711` |
| review-evidence-match-5（#1251、未実装・持ち越し） | Issue の「作るもの」の 4 番目（helper の commit の記録）はこの子では未実装。理由: 形式の検査を定める [`.agents/scripts/review_findings.py`](../../../../scripts/review_findings.py)（`_RUN_KEYS` `1084-1103`・`_check_review_run` `1106-1134`）・[`.agents/review-findings.md`](../../../../review-findings.md)（4.1 節 `262-375`）が禁止の編集に当たる | `runs/*.json` のキーの集合と状態ごとの条件が上記の 2 つで定義され、この Task の編集可能ファイル（`review_identity.py`・`test_review_run.py`・この文書）に含まれない | 現状の記録のキー（`review_findings.py:1084-1103`）に helper の commit・worktree が無いこと。最終応答の `review_tools`（`review_run.py:137-138`）と state の固定値（`248-258`）は記録に写されていない | 持ち越す。Spec 3.4 の案の要約: 実行記録に helper の commit（と worktree）を記録する欄を足し、形式の検査（`review_findings.py`）と形式の文書（`review-findings.md` 4.1 節）を同じ変更で更新する。記録されれば `supplement_payload`・`validate_saved_sources` が固定版の照合の根拠に使える（[`pr-review-complete.md` の持ち越し](pr-review-complete.md)と同じ方向） | 未実施。この子では実装しないため、記録の欄を足す変更の検査は持ち越し先で行う | 既存の固定版の照合（`_pinned_checkout` `review_identity.py:1139-1157`）は payload の `review_tools` と試行の checkout で行うため、記録に commit が無くても現在の受け取りは通る | なし。未実装の持ち越しであり、run を終える条件ではない | なし（未実装・持ち越し） |

## 行動比較・確認の結果

### 隔離した再現（28 ケース）

Task 5 の Step 1 で、worktree の外の `mktemp -d` のディレクトリに再現スクリプトを置いて実行した。スクリプトは commit しない。pytest の fixture は使わず、[`test_review_run.py`](../../../pr-review/tests/test_review_run.py) の `prepared` と同じ手順（`git init` した parent・source、bare の remote と `GIT_CONFIG_*` の insteadOf、`review_target.fetch_pull_request`・`default_parent_root` の差し替え、`review_run.prepare` → `mark_reviewed` と同じ下書き → `review_run.complete`）をスクリプトの中に書いた。`monkeypatch` の代わりに `os.environ` と `setattr` を使い、終了時に戻した。ケースごとに独立した一時 Git リポジトリを作り、記録の写しは `findings.validate_document` を通る形だけを使った。実行は worktree の root で `uv run --project tools/devenv --locked python "$T/repro.py"`。

確認の主体は再現スクリプトで、司令塔の受け取りに相当する呼び出し（`supplement_payload`・`match_legacy_saved_review`・`match_reemitted_report`・`validate_accepted`）を行う。GitHub・実在の PR・外部の担当は使っていない。結果は受け付け／拒否の `field` で示す。`artifacts/run_record` は `PayloadProblem(stage="artifacts", field="run_record")` を指す。

| ケース | 入力 | 誰が何を行うか | 結果 |
| --- | --- | --- | --- |
| 1a | 記録と同じ成果を指す完全な応答（補う欄なし） | スクリプトが `supplement_payload` を呼ぶ | 受け付け（補った欄 0 件） |
| 1b | 同じ binding・形式どおりの名前と内容で別の試行が保存した成果の対を指す完全な応答 | 同上 | 拒否 `artifacts/run_record` 2 件（`outputs.review_file`・`outputs.findings_file` が受け取る成果を指していない） |
| 2 | `runs/` の記録を別名に退避して記録 0 件にした状態の完全な応答 | 同上 | 受け付け（記録が無いことを理由にしない） |
| 3 | 記録の `status` を `started` にし、`outputs`・`timing.finished_at`・`timing.total_seconds` を `null` にした写し | 同上 | 受け付け |
| 4 | 記録の `outputs.review_sha256` だけを別の値にした写し | 同上 | 拒否 `artifacts/run_record`（`review_file` の SHA-256 が保存済みの成果と一致しない） |
| 5 | 旧形式（`status: failed`・`failed_at: cleanup`・`reason` と `timing.total_seconds` は値）の写しと `success` の payload | 同上 | 拒否 `artifacts/run_record`（binding が一致する記録が `success` ではない） |
| 6a | 6 と同じ旧形式の記録、`status: failed`・`cleanup: failed`・`retained_paths`（レビューディレクトリの外の一時パス）の payload、`stop_confirmed=True` の試行 | スクリプトが `match_legacy_saved_review` を呼ぶ | 受け付け。`record()` の `kind` は `legacy_cleanup_failure`、`retained` に `worktree`（`exists: true`） |
| 6b | 6a から `retained_paths` を外し、`temp_root`・`session_dir` も渡さない | 同上 | 拒否 `artifacts/run_record`（残ったパスを確かめる証拠が無い） |
| 6c | 6b に存在しない `session_dir` を渡す | 同上 | 受け付け。`retained` は空 |
| 6d | 6a で `stop_confirmed=False` | 同上 | 拒否 `artifacts/run_record`（元の試行の停止を確かめられない） |
| 6e | 6a の `retained_paths` の 1 つをレビューディレクトリの中のパスにする | 同上 | 拒否 `artifacts/run_record`（残ったパス `draft` がレビューディレクトリの中を指す） |
| 6f | 6a の payload で記録を `success` のままにする | 同上 | 拒否 `artifacts/run_record`（後片付けだけの失敗ではない） |
| 6g | `retained_paths` が `pr_ref` だけで、`session_dir`・`temp_root` を渡さない（司令塔の追加） | 同上 | 拒否 `artifacts/run_record`（残ったパスを確かめる証拠が無い） |
| 6h | 6a の payload から `reviewed_head` を欠落させる（司令塔の追加） | 同上 | 拒否 `head/reviewed_head`（受け取りの対象と一致しない） |
| 6i | `retained_paths` を外し `temp_root` だけを渡す。セッションは後片付けで消えている | 同上 | 受け付け。`retained` は空（記録の名前の接尾辞からセッションの場所を求め、不在を確認する） |
| 7a | 元の試行（最終応答なし・`state="response_failed"`・`stop_confirmed=True`・`request_path` は元の依頼）と、`run_id` は同じで `request_id` を `request-7-reemit` にした新しい依頼の試行。payload は `complete` の結果の binding を新しい依頼の値に差し替えたもの | スクリプトが `match_reemitted_report` を呼ぶ | 受け付け。`kind` は `reemitted`、`reemitted_binding` は新しい依頼の 4 値 |
| 7b | 7a の payload の `reviewed_head` を別の値にする | 同上 | 拒否 `head/reviewed_head` |
| 7c | 7a の新しい試行の `agent_id` を別の値にする | 同上 | 拒否 `binding/agent_id`（元の試行と出し直した試行の担当または役割が同じではない） |
| 7d | 7a に渡す `original_request_sha256` を別の値にする | 同上 | 拒否 `binding/original_request`（元の `request.json` を読めない、または SHA-256 が一致しない） |
| 7e | 7a の payload の成果のパスを 1b の別の対にする | 同上 | 拒否 `artifacts/run_record` 2 件（`outputs` の両パスが受け取る成果を指していない） |
| 7f | 7a の元の試行を `stop_confirmed=False` にする | 同上 | 拒否 `artifacts/original_attempt`（元の試行の停止を確かめられない） |
| 8a | 1a で受け付けた `PayloadSupplement` と `runtime="claude-code"` | スクリプトが `validate_accepted` を呼ぶ | 何もしない（`None` を返す） |
| 8b | agy の出し直し。`write_agy_cli` が stdout に出すのと同じ形の init 行（`{"event": "init", "conversation_id": ..., "init": {"model": ...}}`）と `worktree` を元の試行のディレクトリに置き、その依頼で prepare・complete して保存した成果。`Attempt.identity` は `unknown` | 同上（`runtime="agy"`） | 受け付け（`None`）。この再現の実行記録の `runner` は `null`（`attach-runner` を実行していない） |
| 8c | 8b で `Attempt.identity.model` を別の値にする | 同上 | `ValueError`（runner が観測した model/session_id が元の試行の init と違う） |
| 8d | 8b の記録に `runner` 欄を足し、`runner.identity.model` を init と違う値にする | 同上 | `ValueError`（同上） |
| 9 | `inputs.request` が `null` の `success` 記録と完全な応答 | スクリプトが `supplement_payload` を呼ぶ | 受け付け |
| 10a | 欄の順を反転した完全な応答 | 同上 | 受け付け |
| 10b | 欄の順が違い、`reason` に改行と日本語を含む旧形式の応答（`retained_paths` は外の一時パス） | スクリプトが `match_legacy_saved_review` を呼ぶ | 受け付け。`retained` に `worktree`（`exists: true`） |

28 ケースのうち受け付け 12 件、`PayloadRejected` 14 件、`ValueError` 2 件。受け付けるべきものを拒否した・拒否すべきものを受け付けたケースは無く、`review_identity.py` の修正は行っていない。ケース 9・10 は Task の列挙に無いが、受け入れ基準の「受け付けるべき実入力」（`inputs.request: null`、欄の順が違う応答、改行・日本語を含む `reason`）を確かめるために足した。

### 関連する既存の確認と静的チェック

worktree の root で実行した。いずれも終了コード 0。

| コマンド | 結果 |
| --- | --- |
| `uv run --project tools/devenv --locked pytest -c tools/devenv/pyproject.toml --rootdir . .agents/skills/pr-review/tests/test_review_run.py .agents/skills/pr-review-fix-loop/tests/test_loop_review.py -q` | 144 件成功。Task 1 の 1 件と、編集禁止の `test_loop_review.py` の agy の受け入れを含む |
| `uv run --project tools/devenv --locked ruff check --config tools/devenv/pyproject.toml --force-exclude .agents/skills/pr-review/scripts/review_identity.py .agents/skills/pr-review/tests/test_review_run.py` | All checks passed |
| `uv run --project tools/devenv --locked ruff format --check --config tools/devenv/pyproject.toml --force-exclude .agents/skills/pr-review/scripts/review_identity.py .agents/skills/pr-review/tests/test_review_run.py` | 2 files already formatted |
| `uv run --project tools/devenv --locked pyright --project tools/devenv/pyproject.toml .agents/skills/pr-review/scripts/review_identity.py .agents/skills/pr-review/tests/test_review_run.py` | 0 errors, 0 warnings, 0 informations |

### 未確認・担当外

未確認のケースは理由とともに次に分ける。上の 28 ケースに未確認は無い。

- **`temp_root` とセッションが残っている場合の旧形式の回収**: 再現では後片付けがセッションを消した状態（6i）と、存在しない `session_dir`（6c）だけを確かめた。`session.json` が残って記録を指し返す経路（`review_identity.py:645-667`）は、セッションを手で組み立てる必要があるため今回の再現では実行していない。
- **固定版（`tool_commit`）を渡す回収**: `_pinned_checkout`（`review_identity.py:1139-1157`）は `tool_commit=None` で呼んだ。固定 run の出し直し・旧形式の照合は既存の `validate_result`・`supplement_payload` の検査と同じ関数を使うが、回収での実行確認はしていない。
- **出し直しの起動と予約**: 司令塔が同じ担当・phase・revision・予約 1 件を保って起動する経路は担当外（`fix-roles-setup` の申し送り）。この子は照合だけを実装した。
- **呼び出し側の置き換え**: `loop.py`・`run_roles.py` の `checked` の組み立てと `validate_result` の呼び出しは編集禁止のため変更していない。実際の受け取り経路での行動比較は持ち越し先で行う。
- **後段の計画入力の照合**: `review_source_identity.py` の runner の `success` 必須（`619,658`）は担当外。回収した agy 成果が計画の入力になるかは、この子では確かめていない。
- **fix-check の結果の受け取り・指摘の内容の補正**: 担当外。
- **helper の commit の実行記録への記録**: -5 のとおり未実装・持ち越し。
- **実在の PR・Issue での復旧、GitHub への書き込み、実担当の起動**: 行っていない。

## 共有インターフェース（出す）

Task 1〜4 が足した公開関数。既存の公開関数（`validate_result`・`supplement_payload`・`supplement_target`・`stopped_failed_artifacts`・`failed_agy_artifacts`・`validate_reusable`・`validate_saved_sources`・`attempt_run_evidence`・`self_review_dir`・`record`）の引数と戻り値は変えていない。runner の `Request`・`Result`・`Attempt` も変えていない。

### 関数

- `match_reemitted_report(attempt, *, original_attempt, original_request_sha256, original_binding, actual_agent, review_dir, repository, pr_number, pr_head, reviewed_head, temp_root=None, session_dir=None, tool_commit=None) -> ReemittedReport`（`review_identity.py:890-1007`）。`attempt` は出し直した試行、`original_attempt` は成果を保存した元の試行。`original_binding` は元の依頼の binding 4 値（`run_id`・`request_id`・`agent_id`・`role`）。
- `match_legacy_saved_review(attempt, *, actual_agent, review_dir, repository, pr_number, pr_head, reviewed_head, temp_root=None, session_dir=None, tool_commit=None) -> LegacySavedReview`（`review_identity.py:738-839`）。`attempt` は旧形式の報告を返した試行。`retained_paths` が無い旧形式では `session_dir`・`temp_root` で元の起動のセッションを確かめる。
- `validate_accepted(result, accepted, *, runtime, repository, pr_number, pr_head, reviewed_head, review_dir) -> None`（`review_identity.py:1670-1711`）。`accepted` は `PayloadSupplement`・`ReemittedReport`・`LegacySavedReview` のいずれか。runtime が agy 以外なら何もしない。

### 戻り値

- `ReemittedReport`（`review_identity.py:843-877`）: `payload`・`review`・`candidates`・`document`・`original_attempt`・`original_run_record`・`original_run_record_sha256`・`original_request`・`original_request_sha256`・`retained`。`record()`（`855-877`）の `kind` は `reemitted`。元の試行の識別値と新しい binding、成果のパスと両 SHA-256、`retained`、`recheck: passed` を書く。
- `LegacySavedReview`（`review_identity.py:713-735`）: `review`・`candidates`・`document`・`attempt`・`run_record`・`run_record_sha256`・`request_sha256`・`retained`。`record()`（`723-735`）の `kind` は `legacy_cleanup_failure`。
- `retained` は `{"name", "path", "exists"}` の配列。`pr_ref` は Git の ref 名なので `exists` は `None`。
- 補った欄が無い通常の受け取りでは `PayloadSupplement.record()`（`306-326`）は `None` を返す。

### 拒否の形

- `match_reemitted_report`・`match_legacy_saved_review`・`supplement_payload` は `PayloadRejected`（`review_identity.py:329-344`）を上げる。`problems` は `PayloadProblem(stage, field, message, pinned)`（`267-274`）の全件で、`stage` は `payload`・`binding`・`head`・`artifacts`。ほかに `supplementable`・`preserved`・`run_record_artifacts` を持つ。理由を 1 件に丸めない。
- `validate_accepted` は agy の必須照合に失敗すると `ValueError` を上げる（回収は `_validate_recovered_agy`、通常は `validate_result`）。

### 呼び出し側に要る変更（この子では行わない）

- `loop.py:2053-2068`: `checked` の組み立て（`status` を補った場合の最後の試行の差し替え）と `review_identity.validate_result` の呼び出しを `review_identity.validate_accepted(result, supplemented, ...)` に置き換える。`status` の補いの差し替えは `validate_accepted` が行うため、呼び出し側の `checked` の組み立ては不要になる。
- `run_roles.py:1445-1459`: 同じ置き換え。`runtime == "agy"` の分岐の外で `validate_accepted` を呼べる（agy 以外は何もしない）。
- 出し直し・旧形式の回収では、`accepted` に `ReemittedReport`・`LegacySavedReview` を渡す。`validate_accepted` は元の `Attempt`（`ReemittedReport.original_attempt`・`LegacySavedReview.attempt`）の init の観測で照合するため、呼び出し側は元の試行を渡す必要がある。旧形式で payload に `retained_paths` が無いときは、`match_legacy_saved_review` に `session_dir`・`temp_root` を渡す。
- 拒否の扱いは既存と同じ: `PayloadRejected.problems` の全件を次の依頼・報告に渡し、`preserved`・`run_record_artifacts` の成果は変更・削除しない。
