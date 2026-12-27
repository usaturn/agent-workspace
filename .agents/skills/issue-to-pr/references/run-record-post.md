# 実行記録の投稿（各終了経路）

`issue-to-pr` の `SKILL.md` の 5 章「実行記録の投稿（各終了経路）」の詳細である。本体の同じ見出しの案内から読む。途中停止を含め、run を終えるか、投稿してよいかを判断する前に読む。

- 下の 1〜5 は、ほかの文書が「`issue-to-pr` 5 章「実行記録の投稿」の N」と指す番号である。
- 本文の「1 章」〜「5 章」は、ほかのスキル・文書の名前が付いていなければ、`issue-to-pr` の `SKILL.md` の章を指す。文書名を付けずに指す「Plan のレビュー」「実行記録の準備」（その中の「前回の run のセッション」）は `SKILL.md` の 4 章の節・項目、「停止時の報告」は `SKILL.md` の同じ名前の節である。
- 5 章のほかの部分は、章の本文（検証・PR の作成・CI・ボード子の claim の解放）が [verify-and-pr.md](verify-and-pr.md)、「`--merge` のとき」が [merge-loop.md](merge-loop.md) にある。
- `$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。

終端は、PR 作成で run を終えるとき、最終停止したとき、`--merge` のループ全体が終わったときだけ。ループの run を作り直す途中、CI 待ち・mergeable 計算中・工程区切り・待機は終端ではなく、投稿しない。run ごとに 1 回だけ、新しいコメントを投稿する（既存コメントを編集しない）。

1. **ledger を閉じる:** ループの run の記録とサイクル数の確認（「`--merge` のとき」の 6。`merge-loop.md`）を先に済ませる（`loop-chain` は失敗を ledger に追記するので、`end` より前に行う）。続けて、ledger の状態を `show` で読む。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" show --ledger "$LEDGER"
   ```

   終了コード 0 で `state` が `ended` なら、既に閉じているので `end` を重ねない。`ended` でなければ、次の `mark` で閉じ、終了コード 0 を確かめてから、もう一度 `show` で `state: ended` を確かめる。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python \
     "$PARENT/.agents/scripts/issue_budget.py" mark --ledger "$LEDGER" --event end --reason "<終了理由>"
   ```

   `state: ended` を確かめてから 2・3 に進む。`mark` と `post` を `;` などでつないで、閉じる操作が失敗した後に無条件で `post` を実行しない。`show`・`mark` が失敗したら、原因（helper のパスや引数の誤りなど）を直して実行し直す。ledger が無い、または壊れていて直せないときは、5 のとおり `post` を実行せず、`failed` とその理由を報告する。`end` の後に ledger へ追記しない。閉じた後の修復・実行し直しの経緯は、各試行の出力と最終報告に残し、閉じた ledger に `failure` などを足さない。ledger を手で書き直さず、作り直さない。
2. **request を書く:** `$RECORD_OUT` の外の存在しない JSON パス `"$RECORD_REQUEST"` に、次のキーだけを持つ 1 つの object を書く。
   - `target`: `TARGET_STATE` の絶対パス（再開で `previous_target` があるときは前 run の state）
   - `repository`・`number`: `resolve_issue.py` の `repo`・`number`
   - `ledger`: `LEDGER` の絶対パス
   - `runtime`: 司令塔のランタイムの小文字の名前（`--controller-runtime` と同じ値。例: `claude-code`・`pi`・`agy`）。`model`: 2 章の 2 で保持した値（`check-options` の出力の `controller.model`、`merge` が `null` の run は `controller_runtimes.py resolve` の `model`）。未観測の値（`<runtime>-unobserved`）もそのまま書き、推測で置き換えない。値を得る前に止まったときは、得られた現在の値か `<runtime>-unobserved` を書く
   - `session`: ランタイムのセッション ID。Claude Code では `CLAUDE_CODE_SESSION_ID` の値を書く。取れなければ `null`。`post` はこの ID でセッション記録を探し、run の期間内の司令塔のトークン数を読み取る。司令塔はトークン数を計算して request に書かない
   - `outcome`: `pr_created`・`merged`・`stopped`
   - `tasks`: 計測した主要 Task/phase の `{"name": ..., "minutes": ...}` の配列。`TASK_RECORD` の依頼回数・担当の所要時間はここへ足さず、能動時間に二重加算しない。会話の中の自然文で再開してオプションを引き継いだときは、1 章の「会話の中の自然文による再開」の「記録」にある文の形と実測時間で 1 件を加える。この run で Plan レビューを見送ったときは、「Plan のレビュー」の 10 の形で 1 件を加える。
   - `stops`: 停止の `{"reason": ..., "kind": "expected" | "unexpected", "stage": ...}` の配列（停止が無ければ空）。最終停止の `reason` には、原因と根拠、試した方法と結果、代替策を妨げる具体的な制約、保全先、続行の条件を秘密を除いて書く。本人にしかできない操作や判断があれば明記する。`stage` は `.agents/issue-format.md` の 6 章「停止の段階」の表から、止まった工程に対応する値を選ぶ。`stage` が欠けているか `null` の停止があると、`post` は GitHub を読み書きする前に `failed`（`rejection.kind: stop_stage`）を返す
   - `resumes`: 4 章の準備で数えた累計。`review_cycles`: `loop-chain` の `cycles_used`（整数。作り直した run を含むサイクルの合計）。ループが無ければ `null`。終端にできず連鎖に記録できない run があるときは、ledger を閉じる前に `loop-chain-status --current-run <run_dir>` で観測した合計を使い、観測値であることを報告する。合計を取得できなければ `null` とし、取得不能の理由を最終報告に書く
   - `pr`: PR が存在するとき（作成済みで未マージの停止を含む）はその URL、存在しない・観測できないときは `null`。`pr_created`・`merged` は URL が必須
3. **post:** 出力先はまだ存在しないパスにする。`post` は原則 1 回だけ実行する。例外は次の 3 つで、それぞれ同じ run で 1 回までとし、別々に数える。実行し直すときは前の出力を残し、次の番号の出力先（`$RECORD_OUT/attempt-<n+1>`）を `--output-dir` に渡す。それ以外の再実行や再帰実行はしない。
   - **`rejection.kind: stop_stage`（`stage: compose`）:** `rejection.errors` の `location` と `rejection.next_operations` を読み、2 の `stops` の規則に従って各停止に `stage` を足す。`RECORD_OUT` の外に新しい request を書き、そのパスを `--request` に渡して 1 回だけ実行し直す。
   - **秘密の検査（`stage: scan`）:** 5 の手順で失敗の原因を修復できたときだけ、1 回実行し直す。
   - **書き込み前の確認（`stage: binding`・`stage: budget`）:** 保存された `result.json` で `status: failed` かつ `stage` が `binding` または `budget` と確かめられた失敗が対象である。この 2 段階は GitHub の読み書きの前なので、書き込みは起きていない。`failed` という値だけ、エラー文の部分一致、`result.json` が無い・読めない（段階が分からない）実行には使わない。
     - **回数:** `binding`・`budget` を合わせて同じ run で 1 回まで。上の 2 つの例外とは別に数える。request・出力先・失敗の段階を変えても、この枠は戻らない。
     - **適用範囲:** issue-to-pr の入口から始め、5 章の手順で司令塔が行う終了時の投稿（通常の run・再開の run・ボード子）だけ。`issue-followup-after-merge` が同スキルの手順で行う投稿には広げない。
     - **`binding`:** 開始時に確定した対象（`resolve_issue.py` の `repo`・`number`）と、残っている元の binding（`TARGET_STATE`。再開で採用した `previous_target` を含む）を確かめる。元の binding が残り、request の `target`・`repository`・`number` の参照や転記の誤りだと確かめられるときだけ、request を直す。壊れた binding に request を合わせて対象を変えない。元の binding が上書き・消失で確かめられないときは、手書きや終了時の `inspect` のやり直しで作り直さず、実行し直さない。
     - **`budget`:** `error` を読んで原因を決める。ledger が閉じていないだけなら、上の 1 の手順で閉じる。それ以外の原因（request の `ledger` のパスの誤りなど）は、その原因を直す。無条件に `end` を足さない。ledger を手で書き直さず、作り直さず、計測値を変えない。
     - **実行し直す前:** 失敗した段階によらず、request と元の binding の対応と、ledger の終了状態（1 の `show` の `state: ended`）の両方を確かめ、分かっている不備をまとめて直す。
     - **request の扱い:** 失敗した試行の出力と、各試行に渡した request の内容は消さず、書き換えない。request を直すときは、直前の試行に渡した request を元に直したものを、`RECORD_OUT` の外の未使用のパス（例: `$RECORD_SESSION/request.attempt-<n+1>.json`）に書き、そのパスを `--request` に渡す。既にあるファイルには書かない。再開の判定・base の照合・Issue 候補の起票は、セッション直下の `request.json`（`RECORD_REQUEST`）で対象と ledger を照合する。その `target`・`repository`・`number`・`ledger` が元の対象・binding・ledger と合っていれば動かさない。合っていないときだけ、そのファイルを未使用の名前（例: `$RECORD_SESSION/request.superseded-<n>.json`）へ `mv` で名前を変えて残し、直した request の写しを `"$RECORD_REQUEST"` に置く。request を直さない復旧（ledger を閉じるだけ）では、同じ request を渡し、request のファイルは動かさない。
     - **実行し直した後:** 同じ run の対象・ledger・実際の outcome は変えない。返った `status`・`stage` に従う。`failed` なら、まだ使っていない上の 2 つの例外か、`.agents/recoverable-failures.md` の (f) の「それ以外の `failed`」に進む。再び `binding`・`budget` なら、5 の「書き込み前の確認で失敗し、実行し直せない場合」に進む。

   ボード子では、どの実行し直しでも直前に自分の `CLAIM_SHA` の所有を確かめる。以下は初回のコマンド。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/run_record.py" post \
     --request "$RECORD_REQUEST" --output-dir "$RECORD_OUT/attempt-1"
   ```

4. **終端ごとの outcome:**
   - 上流宛ての PR の作成後: 2 章の 5「上流の branch を base に指定したとき」の「終端」に従い、CI を待たずに `pr_created` で 1 回投稿する。
   - `--merge` なし（上流宛てを除く）: PR を作成し、5 章の本文の CI の確認の規則（`verify-and-pr.md`）で `ci_required` と `required_checks` に応じた成功を確認した後に `pr_created` で 1 回投稿する。CI の実行中は投稿しない。
   - `--merge`: PR の作成時には投稿しない。ループを作り直して続ける間は投稿せず、ループ全体の終端で 1 回だけ投稿する。`no_fix_needed` でマージ済みなら `merged`。マージ後の後続処理（Issue の更新など）で失敗したときも `merged` とし、`stops` にその失敗を残す。未マージの `cycle_limit`・ループの停止・エラー・予算上限は `stopped` とし、作成済みの PR URL を `pr` に残す。
   - その他の停止: 未マージなら `stopped`、マージ済みなら `merged` とし、後続処理の失敗を `stops` に残す。停止の分類（3 章）を `kind` に使う。ただし、ボード子で自分の `CLAIM_SHA` を保持していない停止（claim 取得前の停止および取得後の失権）では、GitHub へ書き込まないため `post` を実行せず、短い状況コメントも投稿しない（4 章の `ledger` があれば `end` で閉じてローカルの停止状態のみ報告する）。
5. **結果の扱い:** stdout と `result.json` の `status` を読む。`posted`・`already_posted` は `url` を最終報告に書く（`already_posted` は既存コメントの URL）。`record.json`・`comment.md` は URL を記録した後に削除してよい。`result.json` は報告の後も消さない（再開の run が、前回の実行記録を投稿したセッションを見つけるのに使う。「実行記録の準備」の「前回の run のセッション」）。`failed` は `stage` と `rejection` を読み、3 の実行し直しの例外を使えなければ、記録を消さず、`error` と `paths` の完全パスを最終報告に書く。実行し直した結果もその `status` で判断し、`failed` ならまだ使っていない例外に当たるかを確認する。投稿に失敗した run は記録自体が無いので、失敗を `stops` に足した記録を作らない。投稿の失敗で PR 作成・マージ・停止の主結果を変えず、成功と偽らない。binding か ledger が無いときは post を実行せず、`failed` とその理由（準備できない対象/計測）を報告する。ボード子で自分の `CLAIM_SHA` を保持している場合は、投稿前に所有を確認したうえで実行記録の投稿確認（または投稿不可時の 1 回限りの短い状況コメントの読み戻し確認）の後に 5 章のとおり自分の SHA を解放し、どちらも公開・確認できない場合は解放せず未解放 ref を報告する。claim 取得前の停止または失権時は `post` も状況コメントも投稿せず、ref に触れずにローカル記録・停止理由を報告する（扱いは「停止時の報告」に従う）。
   - **秘密の検査で失敗した場合（`failed` かつ `stage: scan`）:** POST より前の失敗なので、失敗した実行の記録を保全し、次の是正ができた場合だけ次の番号の出力先で `post` を 1 回実行し直す。投稿前の既存コメントの照合と Gitleaks の検査は helper が再び行う。ボード子はこの実行の直前にも自分の `CLAIM_SHA` の所有を確かめる。
     - `rejection.kind: unavailable`: Gitleaks の起動不能・期限切れなどの原因（PATH、一時領域の容量、一時的な負荷など）を確かめて直す。Dev Container に Gitleaks を再導入しない（AGENTS.md）。
     - `rejection.kind: detected`: `rejection.errors` の `location` で、この run の request の検出箇所（`tasks[i].name`・`stops[i].reason`）を確かめる。helper は同じ設定で欄ごとに隔離して検査し、欄の位置を返す。秘密の値・断片は表示・転記しない。request の文が出所なら、その文から秘密を除いて `RECORD_OUT` の外に新しい request を書き、そのパスを `--request` に渡す。出所を特定できない、request の外（Issue の本文など）にある、再検査でも検出された場合は投稿せずに止まる（最終停止の条件 3）。
     - `.agents/recoverable-failures.md` の「優先の順」に従い、「どの分類でも止まるもの」の秘密情報の疑いの行を適用する。検査を省いたり緩めたりしない。
     - 是正できないか実行し直しが失敗したときは、秘密の検査を理由にそれ以上 `post` を実行しない。秘密の検査の問題が残るか再検査できない場合は、最終停止の条件 3 として状況コメントを投稿しない。この場合、ボード子は claim を解放せず、未解放の ref とローカル記録を報告する。一方、実行し直しが検査を通った後の投稿失敗なら、(f) の読み取りで投稿済みかを照合する。成功を確認できないまま書き込みを重ねない。
   - **書き込み前の確認で失敗し、実行し直せない場合（`failed` かつ `stage: binding`・`budget`）:** 原因を直せない、元の binding を確かめられない、または 3 の枠を使った後に再び `binding`・`budget` で失敗したときも、書き込み前の失敗として扱う。この段階の `result.json` は `paths.record`・`paths.comment` が `null` になり得る。`comment.md` が無く、書き込みも起きていないので、`.agents/recoverable-failures.md` の (f) の「それ以外の `failed`」の本文の照合は行わない。記録を消さず、`error` と残っているパスを最終報告に書き、binding か ledger が無いときと同じ既存の終了処理に進む（ボード子は、自分の `CLAIM_SHA` の所有を確かめたうえで短い状況コメントを 1 回だけ試み、読み戻して確認できたときだけ解放する）。状況コメントを実行記録の復旧とは数えない。前の試行で出た秘密の検査の問題が未解消か、再検査で解消を確かめられていないときは、直近の失敗の段階によらず、上の秘密の検査の規則（状況コメントを投稿しない、claim を解放しない）を優先する。
