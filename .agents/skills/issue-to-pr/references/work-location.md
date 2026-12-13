# 作業場所の手順

`issue-to-pr` の [SKILL.md](../SKILL.md)（以下、本体）の 3 章「Herdr と作業場所」のうち、作業場所の手順（worktree の確認・新規作成・引き継ぎ、base の照合、最初の採用した SHA）の詳細である。Herdr の利用にかかわらず行う。読む時点は、本体の 3 章の案内に従う。

- 本体やほかの文書の「3 章の 1」「3 章の 2」は、この文書の番号付きの手順 1・2 を指す。
- 「N 章」「N 章の M」や節名（「停止時の報告」など）は、断りが無ければ本体の章・節・手順を指す。指した節に分割先の案内があれば、その案内に従って読む。
- `$SKILL_DIR` は、スキルのルート（この `references/` の親）を指す。
- この文書の「`session-workflow.md`」は、`planning-parallel-issues` の [session-workflow.md](../../planning-parallel-issues/references/session-workflow.md) を指す。

**必須:** `superpowers:using-git-worktrees` と `repository-ownership` に従い、status・worktree 一覧・ignore を確認する。新しい worktree の名前は `issue-N-<要約>`、`FEATURE` は `feat/issue-N-<要約>` または `fix/issue-N-<要約>` とする。URL と #番号で作成方法を分けない。プロジェクトの worktree も親の ignored `.claude/worktrees/` に配置し、登録された clone の中に作らない。親の detached HEAD 直下では編集しない（ただしボード子で 2 章 4・5 および `session-workflow.md`「実行側の事前確認と claim」の 6 に従い、状態・`HEAD`・差分を確認し、claim の前に `bind --verify-only` で照合して再利用できると判断した既存 worktree は、新規作成せず引き継ぐ。再利用する場合も `repository-ownership` の route check と、作業開始前の最新状態・claim 所有権の再確認は省略しない）。

`$RECORD_SESSION/base.json` が無い場合、`issue-followup-after-merge` の単独起動の `change` に限り、同スキルの 1 章（このスキルの 2 章の 5 を参照）の規則で決めた追加 PR の向き先 `BASE` を `BASE_BRANCH` に渡す。ボードの子では claim の事前確認・取得に使った branch と一致することを確かめ、食い違えば止まる。`BASE_SOURCE` はボードの指定で決めた場合は `board`、ボードの指定が無く利用者の追加指示で決めた場合は `option`、どちらの指定も無ければ `default` とする。`BASE_PENDING="$RECORD_SESSION/base.pending.json"`、`BASE_INFO="$RECORD_SESSION/base.json"` とし、作成済みの `RECORD_SESSION` で 4 章の「base の解決（一般 Issue）」の fetch → `resolve` → `adopt` を行う。ボードの子で、今回の `survey` 後に新規取得・登録した自分の claim を記録した `STATE` がある場合は、`adopt` に `--followup-state "$STATE"` を追加する。資源の確認では `own.claim_sha` が origin の実測値と一致する場合だけその claim を除外する。`--resume-state` で前回から引き継いだ claim は除外しない。ledger と対象の binding は作り直さない。`adopt` が成功したら `base.json` の `branch` を `BASE` として 1 に進む。`resolve`・`adopt` の拒否は 2 章の「着手前の確認の拒否の扱い」に従い、解消できない場合は session を消さず、理由を報告して worktree を作らずに止まる。ほかの経路で `base.json` が無い場合は、採用した base を照合せずに worktree を作ることになるため止まる（条件 3）。引き継いだ `base.json` と `BASE` はそのまま使い、解決し直さない。

1. worktree を作る直前（引き継ぎでは使う直前）に、対象 repository の remote 追跡 ref を更新し、fetch が成功したら記録した base を照合する。fetch の一時的な失敗は「停止時の報告」の「読み取りの一時的な失敗」に従い、間をおいて 1 回だけ実行し直す。`base.json` の `remote` が `upstream` のときは、2 章の 5「上流の branch を base に指定したとき」の fetch も行ってから `check` する。

   ```bash
   git -C "$TARGET_ROOT" fetch origin --prune
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" check \
     --base-info "$RECORD_SESSION/base.json" --checkout "$TARGET_ROOT"
   ```

   `same` なら続ける。`advanced` なら `base.json` の `sha` を書き換えず、その SHA のまま続けて前進を報告する。`missing`（base branch が origin から消えた）・`diverged`（記録した SHA が現在の base の祖先でない）は、記録した base のままでは PR が現在の base と合わず、別の base への変更は指定の読み替えになるため止まる（終了コード 1、条件 4）。終了コード 3 は fetch から 1 回だけやり直し、それでも 3 なら予期しない障害として止まる。
2. 新規の場合は、`base.json` の `sha` から worktree を作り、作った branch に base と作業の起点を結び付ける。

   ```bash
   uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" worktree \
     --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" \
     --path "$PARENT/.claude/worktrees/issue-N-<要約>" --branch "$FEATURE" \
     --attempt-record "$RECORD_SESSION/worktree-attempt.json"
   ```

   指定した base の SHA から作るので、統合用の branch を後から merge しない。

   **`worktree` の作成が拒否された場合（A-17）:** 司令塔は `rejection` を読み、終了コード 3 で一時的な原因を解消できたら、同じ記録・同じ引数で 1 回だけやり直す。helper は branch も作成先も無ければ記録の `attempt_id` で作り直す（成功は `state: created`）。資源が残っていれば、作成の記録のパス・branch・base の ref と SHA が今回と一致し、実体のある worktree が同じパス・branch で登録されていることを確かめる。ロックされている場合は、理由が `issue-to-pr-attempt: <attempt_id>` と一致することを確認する。ロックの有無にかかわらず、管理領域の `issue-to-pr-attempt.json` の識別子が記録と同じで、HEAD が記録した SHA と一致し、作業状態が空で、既存の base と起点の結び付けに食い違いが無いことを照合する。すべて満たす場合だけ、足りない結び付けを書き、試行のロックが残っていれば解除し、`state: reused` を返す。`created` と `reused` のどちらも後続の SHA の照合に進む。

   管理領域の識別子が無い、作成の記録で既存の branch・作成先の帰属を立証できないなど、照合の条件を満たさなければ（終了コード 2）、他者や由来不明の資源を使いうるため条件 3 で止まる。再実行しても終了コード 3 で作成や結び付けの完了を確認できない場合も、未確認の worktree を使わず条件 3 で止まる。記録・資源を削除したり識別子を手で補ったりせず、`errors` と `preserved` を報告する。

`--base` またはボードの指定で決めた run では、規則より具体的な利用者の指示として、AGENTS.md と `.agents/projects/<name>.md` の「`origin/main` から worktree を作る」を `base.json` の SHA に読み替える。読み替えたことを Spec の決定記録と PR 本文に書く。未指定の run は今の規則のままとする。

一般 Issue で `resume_check` の `decision` が `inherit` のときは、新しい worktree を作らず `selected.worktree` を使う。上の fetch と base の照合の後、`resume_check.py check` をもう一度実行する（コマンドは 4 章の「実行記録の準備」と同じで、`--state-root "$PARENT/tmp/agents"` を付ける）。拒否は 2 章の「着手前の確認の拒否の扱い」に従う。`decision` が `inherit` で、`selected` の worktree・branch・head が準備のときと同じであることを確かめる。`inherit` を確認できない、または `selected` が違う場合は、準備の後に資源が動いた可能性があり、ほかの run の操作を否定できないため条件 3 で止まる（W1）。`FEATURE` を `selected.branch` として、使う前に照合する。

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/base_info.py" bind \
  --base-info "$BASE_INFO" --checkout "$TARGET_ROOT" --branch "$FEATURE" --verify-only
```

この `bind --verify-only` で照合できない worktree は、2 章の「着手前の確認の拒否の扱い」に従い再利用しない。

`selected.chain` が空なら、`selected.worktree` で `git merge --ff-only <base.json の sha>` を実行する（W2）。事前の fetch の一時的な失敗の扱いは上の 1 と同じ。`merge --ff-only` が失敗したら、`.agents/recoverable-failures.md` の (f) に従い、`git worktree list --porcelain` の登録、`selected.worktree` の checkout 中の branch・HEAD・`git status --porcelain` を読み直す。成功扱いと再実行のどちらも、同じ worktree が登録され、そこが `selected.branch` を checkout し、作業状態が空であることが前提である。

- 前提を満たし、HEAD（`selected.branch` の先端）が既に `base.json` の `sha` なら、マージは重ねず起点の更新へ進む。
- 前提を満たし、HEAD が操作前の `selected.head` のままで `sha` の祖先であり、Git の stderr で index のロックなど一時的な原因を確かめた場合だけ、`resume_check` で同じ `selected` と所有を再確認し、同じ `merge --ff-only` を 1 回だけ実行し直す。失敗したら再び照合し、済んでいる場合だけ先に進む。再実行は重ねない。
- 登録が無いか別の branch なら、登録・所有を確認できないため、自動で切り替えず条件 3 で止まる。HEAD が `sha` の祖先でない、別の由来不明の SHA に動いた、作業状態に差分がある、原因を確認できない、または再実行後も更新を確認できない場合は、他者の変更を取り違えうるため条件 3 で止まる。

マージの終了コードが 0 でも、HEAD が `base.json` の `sha` と一致することを確かめる。違えば、この操作の結果と確認できないため条件 3 で止まる。一致したら、上の `bind` の `--verify-only` を `--start <HEAD の完全な SHA>` に替えて起点を更新する。`bind --start` の拒否は 2 章の「着手前の確認の拒否の扱い」（`entry-base-2`）に従い、成否を照合して終了コード 3 は未実施なら 1 回だけやり直す。終了コード 1 の `mismatch`・`unknown` なら結び付けを確認できず、別の base の作業を混ぜるおそれがあるため条件 3 で止まる。終了コード 2 のうち司令塔の入力の組み立ての誤りは (a) として直す。

`selected.chain` が空でないときは fast-forward も起点の更新もせず、連鎖の起点（`selected.chain` の最初の `revision`）はそのまま、`base.json` の `sha` は今回の観測値として報告する。`origin/$BASE` との差は、PR の作成後の mergeable の確認と、`--merge` のときのループの base の競合の手順（[base-conflict.md](../../pr-review-fix-loop/references/base-conflict.md)）で扱う。このときも `repository-ownership` の route check（`assert_working_root`）を省略しない。`selected.chain` が空でないときの Spec・Plan・Task の扱いは 4 章の「連鎖で引き継いだ再開」に、空のときは 4 章の「連鎖が空の再開」に従う。

**最初の採用した SHA:** worktree を作った直後（引き継ぎでは上の fast-forward の後。連鎖で引き継いで fast-forward をしないときは `selected.head`）の HEAD の完全な SHA を、この run の最初の採用した SHA として控える。新規の場合は `base.json` の `sha` と一致することを確かめる。Spec の決定記録の「作業場所」（4 章の 2）に書き、Spec・設計レビューの依頼の `revision` と `plan.json` の `base`（「実装の作業領域」）には、今の HEAD ではなくこの値を使う。作業 worktree がこの SHA からずれていても（外部の未 commit の変更・外部の commit・branch の切り替え）、`implement_task.py isolate` の照合で採用した SHA にそろえて続ける（「採用した SHA との照合と隔離」）。main worktree の変化と feature worktree の外部の変更は、停止理由にしない。
