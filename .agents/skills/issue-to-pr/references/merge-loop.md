# `--merge` のとき: PR の作成後のループ

`issue-to-pr` の `SKILL.md` の 5 章「`--merge` のとき: PR の作成後のループ」の詳細である。本体の同じ見出しの案内から読む。`--merge` の run で、PR の作成後、ループを始める前に読む。

- 下の 1〜8 は、ほかの文書が「`issue-to-pr` 5 章「`--merge` のとき」の N」または節名の無い「5 章の 4」「5 章の 6」「5 章の 8」と指す番号である。本文の「この節」は、5 章「`--merge` のとき」（この文書）を指す。
- 本文の「1 章」〜「5 章」は、ほかのスキル・文書の名前が付いていなければ、`issue-to-pr` の `SKILL.md` の章を指す。文書名を付けずに指す「採用した SHA との照合と隔離」は、`SKILL.md` の 4 章の節である。
- 5 章のほかの部分は、章の本文（「PR の作成と公開の照合」など）が [verify-and-pr.md](verify-and-pr.md)、「実行記録の投稿」が [run-record-post.md](run-record-post.md) にある。
- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。

1. **始めない場合:** 2 章の 5 で上流の base を指定した run は、ループを始めない。この節を使わず、`--merge` が無い run と同じく PR の作成で終える。ここで改めて判断しない。
2. `HERDR_ENV=1` のとき Herdr のタスクを変える: `herdr-agent-task set "PR #$PR_NUMBER レビュー・マージ"`。ペイン名は Issue の識別を維持する。`start` に解決済みの `--issue-number "$NUMBER"` を渡し、`PR#<PR番号>` に上書きさせない。これは Issue 起点を示す内部コンテキストで、利用者指定の `loop_args` には追加せず別引数にする。
3. **親の main worktree の** `.agents/skills/pr-review-fix-loop/SKILL.md` をファイルとして読む。このセッションが司令塔である。
4. **親の main worktree の** `loop.py` で `start` を実行する。feature worktree の `loop.py` は使わない（`loop.py` は置き場所から `tool_root` を決め、レビュアーはそこのスキルを読む。PR で変更中のスキルでレビューさせない）。`start` の前に `gh pr view <PR> --repo "$REPO" --json number,url,state,baseRefName,headRefName,headRefOid,isCrossRepository` を読み、委任された PR と同じリポジトリ・PR・base・head branch で open であることを確かめる。初回は 5 章の「PR の作成と公開の照合」に従う。作り直すときは、「採用した SHA との照合と隔離」のとおり、PR の HEAD がこの issue-to-pr の run が最後に push した `PUSHED_SHA` と一致することを確かめる。`PUSHED_SHAS` の古い SHA を指していれば反映の遅れとして (f) の読み直しの範囲で待つが、作り直しでは古い SHA に合わせない。この run の push で説明できない HEAD（別のセッションの push・force push など）は採用しない。読み直しても照合できなければ、URL・PR の作者・観測した値・この run の push の SHA の一覧を記録し、最終停止の条件 3 として止まる。

   作り直しで照合した `PUSHED_SHA` は新しい run の開始時の `ADOPTED_HEAD` として保持する。新しい run の各 `cycle-begin` が返す `head` が、その時点の `PUSHED_SHA`（最初は `ADOPTED_HEAD`、修正の push の後は更新後の値）と一致した場合だけレビュー・計画へ進む。一致しなければ後続の操作をせず `finish --abort` で終え、6 とこの照合をやり直す。ループ内の `head_moved` の判定は変えない。

   `--controller-model` には、初回は 2 章の 2 の `check-options` の出力の `controller.model` を、作り直しでは前の run の `run.json` の `controller.model` を渡す（未観測の値もそのまま渡し、モデルを取り直さない）。`--controller-runtime` も同じ run の値を渡す。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" start "$PR_URL" \
     --controller-runtime "<ランタイム>" --controller-model "<check-options または前の run の controller.model>" \
     --issue-number "$NUMBER" --merge-into "$BASE" \
     <loop_args の各要素>
   ```

   `--merge-into "$BASE"` は、`--issue-number` と同じく issue-to-pr だけが渡す内部の文脈で、`loop_args` には足さない。`start` は PR の base が `BASE` と違えば拒否し、一致すれば run のディレクトリに照合先の記録 `merge-target.json` を書く。finalize はこの記録で、マージの前後に base を照合する。作り直し（6 の「新しい run」）と base の取り込みの `start` にも、同じ `--merge-into "$BASE"` を渡す。

   `start` の出力の `merge_into` が `BASE` と一致することを、`cycle-begin` の前に確かめる（作り直し・base の取り込みの `start` も同じ）。違えば（`null` を含む）、その run を `finish --abort` で閉じ（`loop-chain` に記録しない）、`--merge-into "$BASE"` を付けて始め直す。

5. サイクルは、pr-review-fix-loop の SKILL.md の「サイクル」「終わり方」「止まったとき」「監視」に従う。対応 PR のマージ成功を確認した時点と、障害で中断する時点で、3 章の終了状態も適用する。ループの `run.json.herdr_pane` は start 時点の結果なので、終了時の更新結果は別に報告する。
   - レビュアーが Pi のランチャーの起動前の設定不足で止まると、ループの `next` が `repair` になることがある。利用者に確認せずに実行し、ループの後の工程（計画・修正・再レビュー・マージの判断・Issue の更新）をそのまま続ける（`--merge` の無い run はループを使わないので、自動マージもしない）。`repair` は `setup_pi_superagents.zsh` で全ランチャーの tier 設定を上書きしうる。最終報告には、`run.json` の `repairs` の修復の内容と、tier 設定を置き直したときは既存スクリプトが差分のあった設定を `.bak.<日時>` に退避したこと、修復できなかった担当の `next_action` を書く（pr-review-fix-loop の SKILL.md の「最終報告」）。
6. **ループの終了を受けて続けるか決める:** `stopped`（`finish --abort` を含む）やループのエラーは、issue-to-pr の最終停止と同じではない。司令塔は `.agents/recoverable-failures.md` の「拒否と run の終了の区別」に従い、ループの `stage`・`reason`・`next` と実際の状態を照合して原因を確かめる。ループ内の正規の操作で続けられる間はその手順に戻る。新しい run が必要なときは、`head_moved`、全レビュアーが失敗した形式の原因、runner の設定誤り、`resources` の停止未確認、一時的な API 障害などについて、原因の解消・停止・成果の保全を確かめる。利用者の中止・禁止や、人の認証・承認が必要な場合は作り直さない（最終停止の条件 4・2）。
   - **終端を確認して記録する:** 各ループの run が `finish` で `ended`、または停止を確認した `recover --operator-confirmed-stopped` で `ended`（保存済みの `result` がある）か `abandoned`（`result: null`）になったら、ループの `status --run` の JSON を保存して `loop-chain` をその run ID につき 1 回だけ実行する。状態・ロック・実効の `result` は `status --run` で確認する。自分の run がロックを持ったままか終端でない場合は記録も作り直しもしない。`loop-chain` が終了コード 2 を返したら `rejection` と `next_operations` を読み、原因を確かめる。ループが終端でなければ `finish`・`recover` など正規の手順で停止を確かめる。停止を確かめられなければ保全して最終停止の条件 3 とする。ほかの run のロックは消さない。

     `LOOP_RUN_DIR` は終わった run の完全パス、`LOOP_STATUS_FILE` はその run のために用意した `RECORD_SESSION` 内の新しい保存先とする。`status` の終了コードを確かめ、取得できた JSON を使う。`MIN_REMAINING_MINUTES` は、次のサイクルのレビューの期限（`run.json` の `options.template` が指す agent-runner の設定の `[roles.inspect]` の `deadline_seconds` を分に換算）に、計画・修正の 15 分と、この run の登録に応じた検証時間を足した分数とする。`required_checks` がある場合は、`local_verify` の実測時間（指定なしなら 0）と同じ PR の必須チェックの経過時間を使う。時刻の照合は `base-conflict.md` 3 節に従う。期限や正式な検証の所要時間を読めず見込みを出せない場合だけ、読めなかった項目と理由を記録し、既定の 60 分を使う。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python \
       "$PARENT/.agents/skills/pr-review-fix-loop/scripts/loop.py" status --run "$LOOP_RUN_DIR" > "$LOOP_STATUS_FILE"
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" loop-chain \
       --chain "$LOOP_CHAIN" --ledger "$LEDGER" --run-dir "$LOOP_RUN_DIR" \
       --status-file "$LOOP_STATUS_FILE" --signature "loop:review:head_moved" \
       --min-remaining-minutes "$MIN_REMAINING_MINUTES"
     ```

     `--signature` は `stopped`・エラー・`abandoned` を失敗として数えるとき必須とし、失敗ごとに `.agents/recoverable-failures.md` の「上限」の有限の分類（例 `loop:review:all_reviewers_failed`、`loop:recover:interrupted_review`）を使う。失敗でない `no_fix_needed`・`fixes_pushed` では省略できる。`recover` の出力があれば `--recover-output <保存先>` で渡す。helper は `lock_released: true` と `status` との run ID・`state` の一致を確認し、回収時の `result` は `status` の `original_result`（マージ後の `reconcile` が無ければ `result`）と照合する。連鎖のサイクル数とマージの判定には `status` の実効の `result` を使う。終わった run の開始時に実際に適用した是正は `--applied-means`（最初の run は無し）、次に試す候補は `--next-means` に分けて渡す（改行は helper が空白に置き換える）。次の候補は適用済みの是正に数えない。今の run の結果と是正、同じ失敗の回数、予算、サイクルの合計は、作り直しても同じ `LEDGER`・`LOOP_CHAIN` のまま引き継ぐ。`loop-chain` は `status --run` の `launch`（起動の状態）も連鎖に写し、連鎖の最初の `launch` を持つ記録と起動の ID が違う、または前の記録の run を引き継いでいない run は `launch_mismatch` で拒否する（連鎖は書き換えない）。
   - **拒否した保存済みの成果を同じ HEAD の計画に渡さない:** 実効の `result` でマージ済みならこの確認は不要。未マージなら、終わった run の最後の `cycle-<n>.json` で `verdict: rejected` になったレビュアーを調べる（再実行前の拒否は `review.rerun.replaced` も参照する）。理由・段階や終了コードで絞らず、記録された成果のパスを確認する。パスが無ければ、拒否された payload や候補一覧の ID だけを根拠にせず、runner が記録した実担当・試行と [review-findings.md](../../../review-findings.md) の保存名の規則から探す。作り直す HEAD は直近の `PUSHED_SHA` とし、`findings/*-<HEAD 先頭 12 文字>.json` と対応する本文が残っているか、候補一覧の完全な `reviewed_head` も照合する。`cycle-begin` の `reuse` が保存先の対を拒否した場合も、その対が同じ HEAD のまま残るかを確認する。
     拒否された成果の対が作り直す HEAD のまま残っていれば、`restart` が真でも同じ HEAD では作り直さず、成果を変更・削除せず保全する。下の base の取り込みの条件を満たす場合は取り込みへ進める。同じ HEAD で作り直すしかない場合は、その保存成果を計画の入力から外すか照合し直す正規の経路がないため、最終停止の条件 5 とし、保全した成果・検査の全エラー・閉じた操作・後続で足すべき操作を記録する。この run が新しい commit を push して HEAD が進んでいれば、前の HEAD の成果は再利用の対象外なので、この条件では止めない。成果を避けるためだけの commit は作らない。
   - **作り直しの判定:** `cycles_used`・`max_cycles`・`budget`・`runs` と `restart`・`blockers` を読む。`merged` なら作り直さず 8 のマージ後の処理へ進む。`restart` が偽なら、`cycle_limit` は最終停止の条件 1 として上限と残りを記録する。`budget` は残り時間が上の見込みに満たない場合の条件 1 とし、見込み・残り時間・見込みの根拠を記録する。`lock_held` は `status <PR>` で所有者を確かめて待ち、解消しなければ条件 3 とする。ロック解消を確認した場合も、同じ run を記録し直さず、残り予算・上限と作り直し前の照合を改めて確かめる。
   - `restart` が真でも原因が復旧できたとはみなさない。`same_failure.mechanical_retry_exhausted` が真なら、`same_failure.history` の適用済みの是正と結果を読み、次の是正が原因・変更する入力や手順・再検証の点で前と違うかを `.agents/recoverable-failures.md` の「上限」に従って評価する。文言だけ変えたものは別の是正とせず、起動前の照合で止まって適用されなかった候補は試したものに数えない。同じ是正しか残らなければ最終停止の条件 1 とする。
   - **base と競合した場合:** [base-conflict.md](../../pr-review-fix-loop/references/base-conflict.md) の 1 節の条件に当たる場合だけ、その手順で取り込む。取り込み前に上の作り直しの判定と、同文書の取り込み回数・3 節の予算の確認を行う。上限に達したか予算が見込みに足りなければ取り込まず、根拠を記録して止まる。取り込んだ場合は HEAD が変わるので、前の HEAD で拒否された成果を理由に止めない。検証・push を済ませ、`--base-merge` にその merge commit の完全な SHA を渡して新しい run を始める。`--base-merge` の 1 サイクル目では保存済みの成果を再利用しない。この新しい run の `start` にも、下の「新しい run」と同じく `--launch-from <前の run の run_dir>` と `--merge-into "$BASE"` を渡す（base-conflict.md の「最初の run と同じオプション」より、issue-to-pr ではこの項目を優先する）。`start` の直後、`cycle-begin` の前に `loop-chain-status --current-run <新しい run_dir>` を実行し、`launch_mismatch` で拒否されたら、その run を `finish --abort` で閉じ、連鎖の最後の run の `run_dir` を `--launch-from` に渡して始め直す（下の「新しい run」と同じ。閉じた run は `loop-chain` に記録しない）。
   - **新しい run:** 作り直す前に、終わった run の最後のサイクルの番号 `n`（`status --run` の `cycles` の最後）から `<run_dir>/cycle-<n>.finalize.json` とその隣の `.attempts.json` を読む（終わった run の `status` は `finalize_result_file` を返さない）。結果が `kind: post_unknown` で `cause` が `not_found`・`read_failed` のとき、または試行の記録に `post` があって結果に `comment` が無いときは、PR のコメント一覧で同じ `round`・HEAD の自分の記録を読み取りで探す。見つかれば作り直してよい。見つからない・読めないときは、同じ判断を重ねて投稿しうるので作り直さず、最終停止の条件 3 として根拠（結果と試行の記録のパス、照合した一覧）を残す。`cause: duplicate` は既存の `duplicate_round` の停止のまま。作り直す HEAD に上の拒否された成果の対が残っておらず、原因を直して作り直しの条件を満たしたら、利用者に尋ねず、4 の照合を経て `start` を実行する。最初と同じ `loop_args` と `--issue-number "$NUMBER"`・`--merge-into "$BASE"` を渡す。あわせて `--launch-from <前の run の run_dir>` を渡す（同じ起動の通算のレビュー回数と調査の状態を引き継ぐための内部の文脈で、`loop_args` には足さない）。`start` の直後、`cycle-begin` の前に `loop-chain-status --current-run <新しい run_dir>` を実行し、`launch_mismatch` で拒否されたら、その run を `finish --abort` で閉じ、連鎖の最後の run の `run_dir` を `--launch-from` に渡して始め直す。ここで閉じた run は `loop-chain` に記録しない（「終端を確認して記録する」の対象はループの結果として終わった run であり、引き継ぎの食い違いで閉じた run を記録すると `launch_mismatch` で拒否される）。新たな取り込みを行わない場合、`carry_base_merge` が `null` でなければその値を `--base-merge` に渡す。前の run で済んでいない取り込みのレビューを引き継ぐためであり、このための新しい取り込みは行わない。base-conflict.md 1 節の取り込みの上限は、同じ起動で始めた run のうち `run.json` に `base_merge` がある run の数なので、引き継いだ run も 1 回と数える。
   - **作り直した run のサイクル:** 5 の手順で進め、`cycle-end` の後、次の `cycle-begin` の前に `loop-chain-status` を実行する。計画の時点（修正を push するかを決める前）にも `loop-chain-status --current-run <run_dir>` を実行し、その `max_cycles - cycles_used` を review-fix-planning の「5.」の条件 3 に使う。上限はループが起動全体の消費（延長を含む `cycle_limit.effective`）で自ら判定して `cycle_limit` の終了を決めるので、`cycles_used` が `max_cycles`（延長後の値）に達してループの run がまだ終端でない場合だけ、`finish --run <run_dir> --abort "external: 連鎖したループの run のサイクルの合計が上限 <N> に達した"` で終える保険とし、`cycle_limit` と同じ未完了として扱う。出力に `pending_cycle_end` が出たら、上限を判定する前に、所有を確かめて `loop.py cycle-end --run <run_dir>` で未完了の保存を完了する（完了するまでサイクルの記録は `planning` のまま。`cycles_used` の件数は完了の前後で変わらない）。終わった run に `pending_cycle_end` が残るのは `finish`・`recover` が完了できなかったとき（記録の不備）なので、`start` の拒否時の完了の案内（`finish --run <前の run>`）には従わず、記録を保全して止まる。構造修正の push のサイクルでは、`cycle-end` に [records.md](../../pr-review-fix-loop/references/records.md) の 3.3 節のとおり `--extension-evidence` を渡し、最終停止の条件に当たると確かめたときは `--decline-extension` を渡す。ループの中の上限の判定・延長の記録はループ自身が行い、呼び出し元は `cycle_limit` を写して読む。終わった run は上の手順で記録する。

     ```bash
     uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" loop-chain-status \
       --chain "$LOOP_CHAIN" --ledger "$LEDGER" --current-run "$LOOP_RUN_DIR"
     ```
7. **検証記録の再利用:** 1 サイクル目で修正不要となり、HEAD が PR の作成時から変わっていなければ、`finalize.py` の `--checks-file` には登録が必要とするローカル工程の記録を再利用できる。同じ clean HEAD で終了コード 0 とログを確認できた実行だけを使い、不足するローカル工程はその HEAD で実行する。必須チェックのみならその HEAD と `commands: []` を渡す。CI の成否は finalize が PR から再取得する。
8. **終了:** 6 の判定を経た結果を次のように報告する。すべてのループの run ID、`<review_dir>/loop/<run_id>/` の完全パス、サイクルごとの結果、各取り込みの merge commit の SHA、ループの段階の所要時間を報告に加える。サイクルの上限を延長した起動では、延長の根拠・適用の前後の上限・残りの回数を `status` の `cycle_limit`（`extension`・`before`・`after`・`remaining`）から報告に残す。ループ全体の終端は最後の run を受けて継続しないと決めた時点であり、作り直すたびに終了とは扱わない。実行記録の `review_cycles` は `loop-chain` の `cycles_used` を使う。

   | ループの結果 | 報告 | マージ |
   | --- | --- | --- |
   | `no_fix_needed` | 完了。関連 Issue は、finalize の結果に含まれる更新後に観測した state を書く。対象 Issue の記録と close は、表の下の「マージ済みの run の終了」に従う | した |
   | `fixes_pushed`（`ended_by: cycle_limit`）、または連鎖のサイクルの合計が上限に達した未マージの run | 未完了。push 済みの修正とサイクルの合計を書き、作り直さない | していない |
   | 6 で確認した拒否済みの成果の対が、作り直す HEAD のまま保存先に残り、同じ HEAD で作り直すしかない | 同じ HEAD では作り直さず、成果を変更・削除せず保全する。入力から外すか照合し直す正規の経路がないため、最終停止の条件 5 として、保全した成果・検査の全エラー・閉じた操作・後続で足すべき操作を記録する。6 の条件を満たす base の取り込みから新しい HEAD で続ける場合は、この行で終了しない | していない |
   | `stopped` | `stop_reason` を記録し、6 で判定する。作り直せるなら同じ issue-to-pr の run のまま続ける。最終停止なら条件と根拠を書く。実効の `result.merged` が真なら作り直さず、マージ済みと後続の失敗を分けて書く | 実効の結果のとおり |
   | ループのエラー（`lock_held`、全レビュアーの失敗、資源の停止を確認できない など） | `stage`・`reason`・`next` と、残した資源の完全パスを記録し、6 で復旧を評価する。継続できなければ該当する最終停止の条件と根拠を書く | していない |

   表のうちマージしていない行で終えるときは、[pr-review-fix-loop の「最終報告」](../../pr-review-fix-loop/SKILL.md#最終報告)の「未マージで終わる起動」の項目も最終報告に書く。5 章の実行記録の request の `stops` に入れる未マージの停止の `reason` には、停止の理由に続けて同じ箇所の「公開できる要約」を書く。別のコメントは足さない。実行記録を投稿できず短い状況コメントに進む場合も、同じ要約を使う。

   **マージ済みの run の終了:** 実効の `result.merged` が真の run では、`outcome`（`no_fix_needed`・`stopped`）によらず、最後の run の最後のサイクルの finalize の結果 `<run_dir>/cycle-<n>.finalize.json` を読む（`n` は `status --run` の `cycles` の最後。6 の「新しい run」と同じ読み方）。ループの `cycle-end`・`status` の出力は `merge` を含まないので、このファイルから読む。照合先がある run（run のディレクトリに `merge-target.json` がある run）では finalize は関連 Issue を閉じず（結果の `issues` は空）、対象 Issue の記録と close は終端だけが行う。既定の branch では GitHub が閉じる語の Issue をマージで自動で閉じる。

   - 結果に `merge` があり、`merge.base` が `BASE` と一致するときだけ、下の「対象 Issue の記録と close」を行う。`stopped` でも、Issue の更新の段階で止まった（`merge` がある）なら行う。`merge` があっても `merge.base` が `BASE` と一致しないときは行わず、マージ後の後続処理の失敗として `stops` に残す。
   - 結果に `merge` が無いとき:
     - この変更より前に始めたループの run（run のディレクトリに `merge-target.json` が無い）は、従来どおり finalize の `issues` を報告し、記録と close は行わない。`BASE` が `main` 以外なら Issue が閉じていないので、`/issue-followup-after-merge <Issue>` で閉じるよう最終報告に書く。
     - この変更の後に始めた run（`merge-target.json` がある）で `merge` が無いのは、マージ後の照合（base・到達・記録）で止まったときである。記録と close は行わず、マージ後の後続処理の失敗として扱う（実行記録は `merged`、`stops` に残す）。記録の食い違い（`record_changed` など）で Issue を更新しないのは既存の方針である。

   **対象 Issue の記録と close:** 5 章の実行記録の投稿の前に行う。ボードの子では、各書き込みの直前に自分の `CLAIM_SHA` の所有を確かめ、失権していれば書き込まない（`planning-parallel-issues` の `references/session-workflow.md`）。

   1. 対象 Issue のコメントの全ページを読み、本文に `<!-- issue-to-pr:merge-record pr=<PR 番号> commit=<merge commit> -->` を含むコメントがあるかを確かめる。
   2. 無ければ、次の本文のコメントを 1 件投稿する。本文は `RECORD_SESSION` の中の新しいファイルに書き、`gh issue comment "$NUMBER" --repo "$REPO" --body-file <本文のファイル>` で投稿する。

      ```text
      <!-- issue-to-pr:merge-record pr=<PR 番号> commit=<merge commit> -->
      PR <PR の URL> を `<base の branch>` にマージしました（merge commit: `<merge commit>`）。
      ```

   3. Issue が `OPEN` なら `gh issue close "$NUMBER" --repo "$REPO"` で閉じ、`CLOSED` を読み戻す。
   4. どこかで失敗したら、マージ後の後続処理の失敗として扱う（実行記録は `merged`、`stops` に残す）。成否が不明な書き込みは、`.agents/recoverable-failures.md` の (f) で照合してから重ねる（1 を読み直せば、記録の重複を避けられる）。

   `<PR 番号>` は `$PR_NUMBER`、`<merge commit>` は `merge.commit`、`<base の branch>` は `merge.base` を使う。最終報告に `merge.base`・`merge.commit` と、記録のコメントの URL を書く。

   **マージ後の作業:** 実効の `result.merged` が真の run（`no_fix_needed`、またはマージ後の後続処理の失敗による `stopped`）だけ、5 章の実行記録の投稿と、ボードの子では claim の解放を終えた後、最終報告の前に行う。6 で新しい run を始めた場合も、最後の run の実効の結果でマージを確認してから行う。無人実行（`claude -p`・SDK）でも、司令塔が以下の作業を上から順に 1 回ずつ行う。

   - Issue 候補の選別: `.agents/skills/issue-followup-after-merge/SKILL.md` の「Issue 候補の選別」を経路 `merge` で行う（結果の PR への投稿を含む。報告は同節の 6 に従う）。
   - Jev 活用提案書の作成: `.agents/skills/jev-proposal/SKILL.md` の「マージ後に作る PR」の基準に当たるときだけ、同スキルに従い、今回マージした PR の提案書を解決した Issue とまとめて 1 本作る。当たらないときや判定できないときは、提案書を作らず Jev の API も呼ばない。最終報告には、同スキルが定める「対象外」または「判定できず」の報告を 1 行書く。

   どれも補助の作業である。行えない・失敗した・上限に達したときは、その作業を飛ばすか途中で終え、理由を最終報告に書いて次の作業へ進む。元の run の結果（outcome・停止の理由・ペイン名）は変えず、停止条件にも close の条件にも入れない。利用者に尋ねず、実行記録を投稿し直さない。

   ledger を閉じた後に行うので、Issue の能動時間の予算には数えない。作業量の上限は各作業の参照先に従う。最終報告には、各参照先が定める報告（行わなかったときは理由）を作業ごとに 1 行ずつ載せ、マージ後の作業の所要時間も書く。

   - 未マージで終えた run（`fixes_pushed`（`cycle_limit`）、マージしていない `stopped`、ループのエラー）と、ループを始めない上流宛ての PR では行わない。範囲外の不具合は PR 本文の残件に残り、PR のマージ後に利用者が `issue-followup-after-merge` を実行したとき、その run の終わりに選別される。
   - `issue-followup-after-merge` の「`change` がある場合」の差し替えで回したループ（引き継ぎ・単独指定の followup の追加 PR）では、ここで行わない。followup の run では `issue-followup-after-merge` の 6 章の 4 で選別（結果の PR への投稿を含む）だけを 1 回行い、ほかのマージ後の作業は行わない。
