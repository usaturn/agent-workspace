# issue-to-pr 4 章: 実行記録の準備

`SKILL.md` の 4 章「実行記録の準備」の詳細である。同じ節に続く 4 章の工程の一覧（番号 1〜8）は `SKILL.md` に残してあり、この文書には無い。

参照の読み方:

- 「N 章」「N 章の M」「N 章の「節名」」と、この文書に無い節名（「Plan のレビュー」「実装の作業領域」「連鎖で引き継いだ再開」「採用した SHA との照合と隔離」など）は、`SKILL.md` の章・節を指す。詳細が別のファイルにある節は、`SKILL.md` のその見出しの下の案内が、読むファイルを示す。
- 「4 章の N」（N は 1〜8）は、`SKILL.md` の 4 章の工程の一覧の番号を指す。
- `$SKILL_DIR` はスキルのルート（この文書がある `references/` の親）を指す。
- この文書の `resolve`・`adopt`・`resume_check` の拒否で停止や session の削除を決める前に、`SKILL.md` の 2 章「着手前の確認の拒否の扱い」で原因を分ける。

## 実行記録の準備

明示入口から入った run または 1 章の「会話の中の自然文による再開」で始めた run で、2 章の対象と所有者が確定（およびボード親でないと確認）した直後、2 章の設定検査（`loop.py check-options`・`implement_task.py check`・`review_spec.py check`・`review_design.py check`）と worktree・claim より前に 1 回行う。Pi の自然文から入力だけを解決して入口を案内する経路、2 章 2 でボードの親 Issue を対象外として停止する経路、および入力・所有者が未確定の経路では、session も ledger も作らず投稿しない（未準備による実行記録 `failed` とも報告しない）。

- **session と保存先:** 親の main worktree で `agent_tmp.py mkdir issue-<N>-run-record` を実行し、`RECORD_SESSION` を得る。`TARGET_STATE="$RECORD_SESSION/target.json"`、`LEDGER="$RECORD_SESSION/budget.jsonl"`、`RECORD_OUT="$RECORD_SESSION/record"`、`RECORD_REQUEST="$RECORD_SESSION/request.json"`、`DOCUMENTS="$RECORD_SESSION/documents.json"`、`ANSWERS="$RECORD_SESSION/answers.json"`、`BASE_PENDING="$RECORD_SESSION/base.pending.json"`、`BASE_INFO="$RECORD_SESSION/base.json"`、`LOOP_CHAIN="$RECORD_SESSION/loop-chain.jsonl"` とする。これらはこの run の間保持する。これらの予約済みのパスは、この節と各手順が定めた用途にだけ使う。ほかのスキル（pr-review-fix-loop・review-fix-planning など）の対象情報や一時出力を、これらのパスや同じファイル名で `RECORD_SESSION` に書かない（PR の対象情報を `target.json` に書くと binding が失われ、実行記録を投稿できなくなる）。再開で `TARGET_STATE` が前回の run のセッションの `target.json` を指すときも同じである。
- **記録の種類:** `LEDGER` は `issue_budget.py` で作る予算記録で、更新は `start`・`mark` だけにする。`issue_budget.py` は `"$PARENT/.agents/scripts/issue_budget.py"` にあり（`$SKILL_DIR/scripts/` には無い）、どの手順でも `uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/issue_budget.py" <サブコマンド> ...` の形で実行する。Task の依頼結果（Task 名、依頼回数、`requested_agent`・`actual_agent`・`identity`・`elapsed_seconds`、verdict、accept、retained）を `budget.jsonl` に手書きしない。Task の依頼記録は `implement_task.py cleanup` が `RUN_DIR` の兄弟の `TASK_RECORD`（`<RUN_DIR 名>.record.json`）へ保存する。`TASK_RECORD` は、再開の判定（`resume_check.py`）でも、前回までの run が取り込んだ commit の連鎖の確認に使う。SDD の設計判断・contingency・deferred は実装セッションの台帳（`<IMPLEMENT_SESSION>/progress.md`。4 章の「実装の作業領域」）に残す既存の意味のままとし、`LEDGER`・`TASK_RECORD` と混同しない。
- **司令塔の中断:** run の途中で司令塔自身が利用量の上限・ログイン切れ・API の障害などで止まり、再開したら、次の作業（ツールの実行・依頼・監視の続き）の前に 1 回、`uv run --project "$PARENT/tools/devenv" --locked python "$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event interruption --since <中断の始まり> --reason "<原因>"` で記録する。`since` の決め方（司令塔が止まった時刻と、その時点で動いていた worker・CI・レビュアーが終わった時刻の遅い方。確かめられなければ記録しない）と、記録しないもの（利用者待ち・ホストの再起動・並行の作業を待つ区間）は `.agents/execution-budget.md` の「時間の数え方」に従う。`mark` が拒否したら追記されていないので、時刻を確かめ直す。記録できなくても run は止めない（補助の記録）。停止ではないので `stops` には書かない
- **base の解決（一般 Issue）:** `RECORD_SESSION` を作ったら、再開の判定・予算の `start` より前に、2 章の 2 で求めた `TARGET_ROOT` で解決する。`BASE_BRANCH` は `resolve_issue.py` の `base`（`null` なら `main`）、`BASE_SOURCE` は `--base` があれば `option`、無ければ `default` とする。fetch が成功してから `resolve` を実行する。ボードの子はここでは解決せず、2 章の 5 で同じ helper を使う。`resolve_issue.py` の `base` が `upstream:<branch>` のときは、その値をそのまま `BASE_BRANCH` に渡し、上流の fetch と `resume_check.py` の `--base` の値は 2 章の 5「上流の branch を base に指定したとき」に従う。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" resolve \
     --checkout "$TARGET_ROOT" --branch "$BASE_BRANCH" --source "$BASE_SOURCE" \
     --issue "$NUMBER" --output "$BASE_PENDING"
   ```

   `resolve` の終了コード 2（入力の誤り。`origin` に無い branch や、対象 Issue の `issue-N` を番号の境界で含む名前も拒否する）なら、`uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" rm "${RECORD_SESSION:?}"` で session を消して止まる。終了コード 3 は fetch から 1 回だけやり直し、それでも 3 なら同じ手順で session を消し、予期しない障害として止まる。いずれも一般 Issue では session・ledger を残さず、実行記録を投稿しない。

   成功したら、`resolve` の stdout の JSON の `branch` を `BASE` に控え、過去の `stopped` の実行記録に対応する base と照合する。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" adopt \
     --session "$RECORD_SESSION" --repo "$REPO" --issue "$NUMBER" \
     --checkout "$TARGET_ROOT" --state-root "$PARENT/tmp/agents"
   ```

   終了コード 0（`first`・`match`・`skipped_no_resources`）では `base.pending.json` が `base.json` になる。`skipped_no_resources` は、照合対象の `stopped` 記録に対応する有効な `base.json` が見つからず、session が 1 件以上欠落していて、対象 Issue の残存資源が 0 件と確認できたため、base の照合を省いて採用したことを示す。session の欠落を挟んでも、残存資源が 0 件で、古い記録の `base.json` と照合して一致すれば `match` になる。`base.json` の未記録だけを挟み、古い記録に有効な `base.json` がある場合は、資源を確かめずにその base と照合し、一致すれば `match` になる。未記録の run は `adopt` が成功する前に止まっており、2 章 4 の順では資源を作っていない。

   `skipped_no_resources` と、欠落・未記録を挟んで古い記録の `base.json` と照合した `match` では、出力の `state`・`reasons` と `evidence` を Spec の決定記録・PR 本文・最終報告に残す。根拠は `missing_sessions`（session が欠落した実行記録の URL）、`unrecorded_sessions`（session はあるが `base.json` が未記録の実行記録の URL）、`checked_resources`（確認した資源と、該当すれば `excluded_own_claim_sha`。資源を確かめなかった場合は `null`）、`recorded_source`（参照した過去の実行記録の URL と `base.json` のパス。参照していなければ `null`）。

   終了コード 1（`mismatch`・`unknown`）は結果を保持して 2 章の 4 の順で扱う（その場では止まらない）。終了コード 3 は `adopt` を 1 回だけやり直し、それでも 3 なら予期しない障害として止まる。
- **再開の判定（一般 Issue だけ）:** base の解決に続けて、`inspect` の前に `resume_check.py check` を 1 回実行する。一般 Issue の `BASE` は `--base` があればその値、無ければ `main` である（上で控えた値を渡す）。ボードの子では呼ばない（既存の手順のまま）。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/resume_check.py" check \
     --repo "$REPO" --issue "$NUMBER" --checkout "$TARGET_ROOT" \
     --worktrees-root "$PARENT/.claude/worktrees" --base "$BASE" \
     --state-root "$PARENT/tmp/agents"
   ```

   `resume` が真（最新の信頼できる issue-to-pr の記録が `stopped`）なら再開である。`previous_target` があれば `TARGET_STATE` の値を `previous_target` に置き換え、それを `target` に再利用する（`inspect` を行わず、新しい `target.json` を作らない）。`previous_target` が無ければ `inspect` を行い、新しい binding を作る（`inspect` の終了コード 2 は既存の規則どおり binding を作れない run として続ける）。再開でなければ従来どおり `inspect` を行う。`decision` が `stop` または終了コード 2 でも、ここでは止まらず結果を保持する。予算の `start` は行い（止まる経路の実行記録を残すため）、設定検査の後、2 章の 4 の `survey` の route を確認する。保持した `adopt`・`resume_check` の結果は、2 章の 4 の順で扱う。
- **再開の予算と `resumes`:** 数え方は既存の規則のまま変えない。予算は最初の Issue 全体予算から先行 run の `active_seconds` を引いた残り（分）にする。先行 run の `active_seconds` は `previous_ledgers` の各 ledger を `"$PARENT/.agents/scripts/issue_budget.py" show --ledger <ledger>` で読んで合計し、最初の Issue 全体予算は最も古い ledger の予算を使う。`previous_ledgers` が空か読めない ledger があるときは、Issue の見積もりと判明している範囲から予算を決め、先行 run の能動時間を取得できなかったことと理由を報告・決定記録に書く（推測した値を実績と書かない）。`skipped_sessions` が空でないときは、その session の repository・Issue を `target.json` でも `request.json` でも確かめられず、先行 run の能動時間が欠けている可能性があるため、その旨と各パスを報告・決定記録に書く。再開では `resumes` は最新の記録の `resumes` を前 run までの累計として + 1 する。資源で `stop` になった再開も再開として数える。残りが無ければ利用者の明示の延長が無い限り再開せず、延長された場合はその値と根拠を記録して使う。
- **inspect:** 予算の start より先に、`resolve_issue.py` が返した `repo`・`number` で対象を固定し、見積もりと `size:` ラベルを読む。再開で `previous_target` があるときは行わない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" inspect \
     --repo "$REPO" --issue "$NUMBER" --state "$TARGET_STATE"
   ```

   出力の `metadata`（`estimate.hours_high` など）と `size` を 2 章の報告に使う。`ok: false`、`metadata.status` が `broken`・`missing`・`unknown_version`、`size.status` が `missing`・`unknown`・`ambiguous`・`broken` でも停止せず、観測できた内容と `warning`・`reason` を報告して続ける。L・XL も報告だけにする。`inspect` が終了コード 2 で state を作れなかったときは、その理由を記録し、binding を作れない run として続行する（終了時は記録を failed と報告し、投稿したことにしない）。API の失敗で `ok: false` でも state は残るので、そのまま使う。
- **正式予算の start:** 着手時に分かる作業範囲から `BUDGET_MINUTES` を 1 つ決め、根拠（見積もりの上限、`--plan-review` がある run の Plan レビューの枠（「Plan のレビュー」の 11）、`--merge` のサイクル上限×レビュー/修正枠、検証・PR の枠など）を最終報告と Spec の決定記録に書く。再開では「再開の予算と `resumes`」で決めた残りを `BUDGET_MINUTES` にする。見積もりが無い・壊れているときは Issue の本文と判明している範囲から決め、推測した値を実績と書かない。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" start \
     --ledger "$LEDGER" --budget-minutes "$BUDGET_MINUTES"
   ```

   この値は 4 章の 5（Plan）の実行予算にもそのまま使い、同じ run で `start` し直さない（計測をリセットしない）。`start` に失敗しても run 本体をその理由だけで止めず、終了時は実行記録 failed（ledger なし）と理由を報告する。時間を 0 と偽らない。
- **停止と再開:** 停止する run では、停止の報告の前に、5 章の「実行記録の投稿」の 1 の手順で ledger を閉じ（`show` で `state: ended` を確かめる）、同節に従って投稿する（未マージなら `stopped`、マージ済みなら後続処理の失敗を `stops` に残した `merged`。作成済みの PR URL は `pr` に残す）。end の後に ledger へ追記しない。利用者の再開とは、最新の信頼できる issue-to-pr の実行記録が `stopped` であること（`resume_check.py check` の `resume`）をいう。再開の入口は、スラッシュコマンド（Pi は明示入口）での起動し直しか、1 章の「会話の中の自然文による再開」の条件を満たす回答である。会話の中の回答から始める場合も新しい run となり、新しい `RECORD_SESSION` と `LEDGER` を作る。資源の扱い（`inherit`・`new`・`stop`）は 2 章の 4 と 3 章に従い、資源で `stop` になった再開も再開として `resumes` を数える。再開で `previous_target` があれば前 run の `TARGET_STATE` をそのまま `target` に再利用する（`inspect` をやり直さない）。`previous_target` が無ければ `inspect` で新しい binding を作る。ただし、2 章 4 の worktree 作成直前と編集・push・PR 作成前の最新 Issue 状態と競合の確認、および 2 章 5 の所有権の再確認（`planning-parallel-issues` を含む）は再開でも行い、前 run の worktree・claim があることを理由に省略しない。予算と `resumes` は「再開の予算と `resumes`」に従う。同じ run の Task 再試行・CI 待ち・工程移動は数えない。各 RunRecord の時間・規模はその run だけの実績で、Issue 全体の合計は記録を集める側で合算する（このスキルでは合算しない）。
- **文書の記録（`DOCUMENTS`）:** 次の run が前回の Spec・Plan をたどれるように、この run が使う Spec・Plan を書く。書く時点は、4 章の 1 で Spec を保存した後（設計レビュー・Spec レビュー・builder check の前。`plan` は `null`）、4 章の 5 で Plan を保存した後、再開の run（「連鎖で引き継いだ再開」「連鎖が空の再開」）で使う Spec・Plan が決まった時点、Spec・Plan を作り直した時点、隔離で作業 worktree が変わった時点（「採用した SHA との照合と隔離」。`worktree` を新しい worktree にする。`branch_created` は branch を作ったときの記録で隔離では変わらないので、そのまま書く）である。毎回ファイル全体を書き直し、前の run のセッションには書かない。Spec が決まる前は書かない（`spec` は必ずある）。

   ```json
   {"repository": "<owner/repo>", "issue": <N>, "worktree": "<feature worktree の絶対パス>", "branch": "<branch>", "branch_created": {"commit": "<SHA>", "at": <unix 秒>} | null, "spec": "<Spec の絶対パス>", "plan": "<Plan の絶対パス>" | null}
   ```

   `branch_created` は、同じ名前で作り直した branch と見分けるための識別情報である。`git -C <feature worktree> reflog show --date=unix --format='%H %gd' "refs/heads/<branch>"` の最後の行（branch を作ったときの記録）の commit と、`@{...}` の中の時刻を書く。reflog を読めなければ `null` にする。
- **受け取った回答の記録（`ANSWERS`）:** Spec・Plan が決まる前に止まる run（「連鎖で引き継いだ再開」で `rerequestable` の記録の依頼し直しを確かめるために止まる run、作り直しの前の照合で利用者に問いを尋ねて止まる run など）は、停止の報告の前に `ANSWERS` を書く。受け取った回答が 0 件でも書く。`answers` には、この run の依頼の文で受け取った利用者の回答と、前回の run のセッションの `answers.json` の回答を原文のまま入れる（Issue のコメントの回答は Issue に残るので入れない）。`confirm_record` は確かめの対象の実行記録の URL で、前回の run のセッションの `answers.json` の `confirm_record` が `null` でなければその値をそのまま引き継ぎ、それ以外（`answers.json` が無い、`confirm_record` が `null`）はこの run の `resume_check` の `record.url`（前回の run の実行記録。再開でなければ `null`）にする。`null` は確かめの対象を示さないので引き継がない（再開でない run や、1 章の「会話の中の自然文による再開」の「記録」に従う書き直しで使う）。確かめのために止まる run は新しい実行記録を投稿するので、引き継がないと、利用者が答えた問いの対象と次の run の `record.url` がずれる。文書が決まり、回答を決定記録に利用者の判断として書いた後は使わない。

   ```json
   {"repository": "<owner/repo>", "issue": <N>, "confirm_record": "<確かめの対象の実行記録の URL>" | null, "answers": [{"text": "<回答の原文>", "source": "<この run の依頼の文、または前回の run の answers.json の絶対パス>", "received_on": "<日付>"}], "inherited_options": {"original_arguments": "<最初の起動の引数の原文>", "grounds": "<確かめた根拠>"}}
   ```

   `inherited_options` は省略できる。オプションを引き継いだ run での `ANSWERS` の書き込みと書き直しは、1 章の「会話の中の自然文による再開」の「記録」に従う。次の run がオプションを決めるために `inherited_options` は読まない。
- **前回の run のセッション:** 再開の run（連鎖の有無を問わない）で「前回の run のセッション」というときは、`resume_check` の `record.url` と、`$PARENT/tmp/agents/issue-<N>-run-record.*/record/*/result.json` の `url` を比べ、`status` が `posted`・`already_posted` で `url` が一致するセッション（ちょうど 1 つ）を指す。見つからない・2 つ以上あるときは、前回の run のセッションは無いものとし、その `documents.json`・`answers.json` を使わない。
