# issue-to-pr 4 章: 採用した SHA との照合と隔離

`SKILL.md` の 4 章「採用した SHA との照合と隔離（`implement_task.py isolate`）」の詳細である。

参照の読み方:

- 「N 章」「N 章の M」「N 章の「節名」」と、この文書に無い節名（「実行記録の準備」「連鎖が空の再開」「停止時の報告」など）は、`SKILL.md` の章・節を指す。詳細が別のファイルにある節は、`SKILL.md` のその見出しの下の案内が、読むファイルを示す。
- 「4 章の N」（N は 1〜8）は、`SKILL.md` の 4 章の工程の一覧の番号を指す。
- `$SKILL_DIR` はスキルのルート（この文書がある `references/` の親）を指す。
- 「記録の食い違い」は、`SKILL.md` の 4 章「連鎖で引き継いだ再開」の冒頭の決まりの 1 つで、定義は [resume-inherit.md](resume-inherit.md) の「連鎖で引き継いだ再開」の冒頭にある。

## 採用した SHA との照合と隔離（`implement_task.py isolate`）

この run が PR の内容として採用した commit（採用した SHA）を基準に依頼・検証・push を行う。今の HEAD を、採用した SHA と比べずに基準にしない。feature worktree が採用した SHA からずれていたら（外部の未 commit の変更・外部の commit・branch の切り替え。`implement_task.py accept` では Task が新しく追跡するパスと重なる ignore されたファイルもずれに数える）、その worktree の作業ツリー・index・ignore されたファイルには触れずに残し、採用した SHA から作る新しい worktree で続ける。この照合と隔離を `implement_task.py isolate` が行う。外部の変更は何も失わず、PR には採用した commit だけが入る。

**採用した SHA の決め方:**

- 実装セッションを作る前: 3 章で控えた最初の採用した SHA。
- PR の作成前（runner に依頼する run）: `isolate --implement-session` が `plan.json` の `base` から、同じセッションの accepted の TASK_RECORD を `revision` → `commit` の順にたどって計算する。司令塔の記憶や古い SHA を渡さない（この run が取り込んだ commit を、外部の commit として branch から外す誤りを防ぐ）。
- PR の作成後: 取り込み前の照合（修正の取り込み・base の競合の取り込み）では、この run が最後に push した SHA（`PUSHED_SHA`。5 章）。PR の HEAD（`gh pr view --json headRefOid`）を採用した SHA として使う前に、`PUSHED_SHA` と一致することを確かめる。一致しなければ、ほかのセッションが PR の branch に push した（外部の commit が PR に入った）ので、その SHA を採用せずに止まる（force push は禁止で、PR から外部の commit を外せないため。安全境界）。修正・merge commit を作った後（自己レビュー・fix-check の依頼の前、push の前）は、この run が作った最後の commit（検証した SHA）を採用した SHA にする（下の `--repository` の形）。
- 最初から `self` の実装: 司令塔が自分で作った最後の commit を明示する。runner から引き取った Task の commit は `record-self` で連鎖に残すので、PR の作成前は `--implement-session` の形を使い続ける。

**形は 2 つ。**`--git-root` には対象の checkout（`TARGET_ROOT`。作業 worktree が無くなっていても git を実行できる同じリポジトリの checkout）を渡す。

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" isolate \
  --implement-session "$IMPLEMENT_SESSION" --git-root "$TARGET_ROOT"
```

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" isolate \
  --repository <作業 worktree> --adopted <採用した SHA> --branch <branch> --git-root "$TARGET_ROOT"
```

- `--implement-session` の形は、`plan.json` の `worktree`・`branch`・`base` と accepted の TASK_RECORD から採用した SHA を計算する（branch を plan.json から読むので、渡し間違いが起きない）。`plan.json` に `base` が無い・同じ `revision` の accepted の記録が 2 つあるなど、計算に使う記録が壊れている・食い違うときは、何も動かさずに失敗する。
- `--repository` の形は、Spec・設計レビューの依頼の前、実装セッションを作る前、PR の作成後、`self` の実装で使う。`--branch` には Spec の決定記録の「作業場所」の branch（PR の作成後は PR の head branch）を渡す。PR の作成後、`--adopted` に PR の HEAD（`PUSHED_SHA` と一致することを確かめた値）を渡すのは取り込み前の照合（修正の取り込み・base の競合の取り込み）だけである。修正・merge commit を作った後（自己レビュー・fix-check の依頼の前、push の前）は、この run が作った最後の commit（検証した SHA）を渡す。PR の HEAD を渡すと、この run の修正 commit を外部の commit として branch から外してしまう。ループの依頼の作成（`run_roles.py` の role-run・`dispatch.py` の fix-check。どちらも起動の前に `repository` の HEAD を確かめる）・修正の取り込み・base の競合の取り込み・push の前に同じ照合を行う（[execution.md](../../review-fix-planning/references/execution.md)・[base-conflict.md](../../pr-review-fix-loop/references/base-conflict.md)）。
- 終了コード: 0 = ずれが無い・隔離できた、1 = 隔離に失敗（stdout の JSON に `"status": "failed"` と `stage`・作った ref と新しい worktree）、2 = 入力の誤り。stdout は 1 つの JSON で、`worktree`（以降の作業 worktree）・`adopted`・`isolated` を持つ。ずれが無ければ `worktree` は今の作業 worktree のまま。
- 隔離すると、外部の未 commit の変更は元の worktree にそのまま残り、外部の commit は `refs/agent-external/<uuid>/branch`・`refs/agent-external/<uuid>/head` に残る（作成専用で push しない）。元の worktree は `agent-external:` の理由でロックされ、再開の判定（`resume_check.py`）は資源・候補から外す。新しい worktree は元の worktree と同じ親ディレクトリの `<元の名前>-<k>`。結果の JSON には、残した worktree（`previous_worktree`）・未 commit の変更のパス（`dirty_paths`）・外部の commit（`external_commits`）・Task の変更したパスとの重なり（`overlapping_paths`。Task が新しく追跡するパスと重なる ignore されたパスを含む）・作った ref（`refs`）が入る。ファイルの内容・diff は出さない。`dirty_paths`・`overlapping_paths`・`external_commits` の `paths` に入るファイル名と、元の branch（`previous_branch`）は、UTF-8 として読めないバイトを `\xff` のように表した表示用の文字列で記録する。UTF-8 の名前はそのまま記録し、表示用の値は照合に使わない。成功時の `worktree`・`previous_worktree`・`branch` は実際の値のままで、UTF-8 で表せない作業先のパスや branch 名は何も動かさずに拒否する。失敗の結果（`"status": "failed"`）は報告用で、UTF-8 で表せない値は表示用の文字列に変わる。失敗の結果の値を作業先に使わない。`overlapping_paths` は Task のパスを受け取る `accept` の隔離だけが計算し、単独の `isolate` では `null` になる。
- 既定の branch（`main` など）を `--branch` に渡すと拒否する。この run の branch がほかの worktree で checkout されている・作業 worktree が `agent-external:` 以外の理由でロックされている・登録が残ったまま実体が無い（prunable）・main worktree や登録された clone の root・worktree の subdirectory・登録の無い既存のパスを渡した、なども何も動かさずに失敗する。
- 隔離で作業 worktree が変わったら（`isolated` が真）、新しいパスを Spec の決定記録の「作業場所」に書き足し、この run の `DOCUMENTS` を `worktree` を新しい worktree にして書き直す（「実行記録の準備」）。「連鎖が空の再開」は前回の run の `documents.json` の `worktree` が `selected.worktree` と食い違うと、その記録を根拠にせず作り直しに回る（「記録の食い違い」）。隔離の後の再開では元の worktree がロックで外れて `selected.worktree` が新しい worktree になるため、書き直しておく（書き直さないと、前回の Spec・Plan を引き継げない）。`branch_created` は branch を作った記録（reflog の最後の行）で、隔離の `update-ref` では変わらないので書き直さない。`--implement-session` の形では、helper が同じ Issue の実装セッションの `plan.json` の `worktree` も書き換える（隔離の履歴は `<IMPLEMENT_SESSION>/isolation-<n>.json` に残る）。

**隔離に失敗したとき:** `stage`・`reason`・`refs`・`new_worktree`・`previous_head`・`previous_branch`・`previous_locked`・`branch_tip` を記録し、作った ref と worktree は消さない。同じ失敗のやり直しは 1 回まで（`signature` は `isolation:<作業 worktree の名前>:stage-<n>`）。右端の番号は `.agents/recoverable-failures.md` の「最終停止の条件」を指す。

| `stage`・`reason` | 原因 | 次の操作 | 実際に止まる条件 |
| --- | --- | --- | --- |
| 0: `worktree path exists but is not a registered worktree`・`… must be the root of a linked worktree …` | 作業 worktree の指定の誤り | `plan.json`・`DOCUMENTS`・Spec の「作業場所」で最新の作業 worktree を確かめ、そのパスで実行し直す | — |
| 0: `worktree registration is prunable …` | 作業 worktree が消えたか移動した | AGENTS.md の「一時ファイル・ディレクトリの削除」に従い所有を確かめる。移動していれば `git -C <repo> worktree repair <移動先>` で接続を戻してやり直す。消えていれば `git -C <repo> worktree remove <path>` でその登録だけを外す。回収済みなら、`isolate` をやり直す（同じ `accept`・`record-self` で隔離まで進める場合は、その操作をやり直す）。helper が採用した SHA から新しい worktree を作り、`worktree` に出す。司令塔は手で作らず、成功時の `worktree` を以降の作業 worktree にする。隔離結果の `isolated` が真なら、上のとおり Spec の「作業場所」と `DOCUMENTS` を更新する | 所有・移動先を確かめられなければ 3 |
| 0: `worktree is not a readable checkout`・`worktree is not a readable git checkout` | 作業 worktree が git で読めない | 原因を調べ、この run の範囲で直せたら実行し直す | 直せなければ 3 |
| 3: `branch is the default branch` | branch の指定の誤り | Spec の「作業場所」の branch で実行し直す | — |
| 3: `branch is checked out in another worktree` | 別の worktree が branch を使っている | この run の前の隔離で作った worktree（`<元の名前>-<k>`。`isolation-<n>.json`・`plan.json` で確認）なら、それを作業 worktree として実行し直す。未 commit の変更やロックで使い直せなければ、出所を確かめて保全する | 他者の worktree なら 3 |
| 3: `worktree is locked for another reason` | 作業 worktree がロックされている | ロックの理由と所有者を調べ、この run のロックかを確かめる | 他者のロックなら 3 |
| 3: `adopted revision does not resolve to a commit` | 採用した SHA の誤り | `--implement-session` の形で計算し直すか、記録（TASK_RECORD・`PUSHED_SHA`）から SHA を取り直し、実行し直す | — |
| 4・7・8、`git or filesystem operation failed` | 一時的な git・ファイル操作の失敗、または新しい worktree の状態（8） | `refs`・`new_worktree` を控え、1 回実行し直す。作った worktree は次の `isolate` が使い直す。8 では新しい worktree の未 commit の変更の出所を確かめる | やり直しも同じなら 3 |
| 5・6: 隔離の間に HEAD・branch が動いた | ほかの書き手（外部の commit） | 書き手を確かめ、止まってから 1 回実行し直す | 他者の作業が続くなら 3 |
| 10: `plan.json could not be read`・`plan.json could not be written` | 実装セッションの記録の不備 | Spec の「作業場所」・Plan・`base.json`・隔離の結果を根拠に `plan.json` を作り直し、実行し直す | — |
| `--implement-session` の形の終了コード 2（`plan.json` を読めない・`base` が無い、同じ `revision` の accepted が 2 つ、連鎖が輪、TASK_RECORD を読めない） | 古い形の記録か、記録の食い違い | `plan.json` を読めないときは 10 の行の根拠から作り直す。`base` が無いだけなら、Spec の「作業場所」の最初の採用した SHA を `plan.json` に足す。それ以外は TASK_RECORD を書き換えず、git の履歴と読める記録で採用した SHA を確かめ、`--repository` の形で照合する | 採用した SHA を確かめられなければ 3 |

`accept` の隔離の失敗もこの表で直し、同じ `RUN_DIR` で `accept` をやり直す。「停止時の報告」の一覧に隔離の失敗があっても、この表で続けられるときは続け、最終停止に当たるときだけ報告して止まる。それ以外の外部の変更は停止理由にしない。

`cleanup`・`preserve` が git を実行する場所は、RUN_DIR に `cleanup-repository.json` が無ければ、まず依頼（`preserve` は pending）の `repository` を使う。元のパスが無ければ、`accept.json`、実装セッションの `plan.json` の順に `worktree` を候補にし、登録と本体がそろう試行と同じリポジトリかを `--git-common-dir` で確かめる。`cleanup` は試行の登録を外す前に、確かめた worktree と共通ディレクトリを `cleanup-repository.json` に残す（本体のある試行がどれも別のリポジトリにあると分かったときは残さない）。この記録があるときは、依頼の `repository`、記録の `repository`、`accept.json` と `plan.json` の `worktree` の順に調べ、worktree の root で `--git-common-dir` が記録と一致する最初の候補を使う。どの候補でも確かめられなければ `retained` に理由を記録し、RUN_DIR を残す（TASK_RECORD の `revision` や元の依頼は書き換えない）。
