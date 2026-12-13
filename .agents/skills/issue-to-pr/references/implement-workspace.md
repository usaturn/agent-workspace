# 実装の作業領域

`SKILL.md` の 4 章「実装の作業領域」の詳細である。担当（`self`・runner の担当）・実行方式・引き継ぎの有無を問わず、Plan を書いた後、実装セッションを作る前に読む。`$SKILL_DIR` はスキルのルート（この `references/` の親）を指す。

issue-to-pr のすべての run の実装に適用する（`self`・runner の担当、`superpowers:subagent-driven-development`・`superpowers:executing-plans` のどれでも。引き継ぎかどうかによらない）。

- **実装セッション（`IMPLEMENT_SESSION`）:** Plan を書いた後、実装を始める前（実装スキルの Setup）に、親の main worktree で `agent_tmp.py mkdir issue-<N>-implement` を 1 回実行し、そのセッションディレクトリを `IMPLEMENT_SESSION` とする。1 つの run に 1 つ。runner への依頼の `RUN_DIR`・`TASK_RECORD` も `IMPLEMENT_SESSION` の直下に置く。引き取った Task の `self-<k>/`（専用の worktree・検証のログ・`start.json`）と `self-<k>.record.json` も実装セッションの直下に置く。実装セッションを作る前に、`isolate --repository <作業 worktree> --adopted <最初の採用した SHA> --branch <branch> --git-root "$TARGET_ROOT"` で作業 worktree を照合し（`SKILL.md` の 4 章「採用した SHA との照合と隔離」）、出力の `worktree` を以降の作業 worktree にする
- **作業領域:** 実装スキル（SDD・executing-plans）が `sdd-workspace` で作る作業領域の代わりに、`IMPLEMENT_SESSION` を Plan の作業領域として使い、`sdd-workspace` は実行しない（feature worktree に `.superpowers/sdd/` を作り、AGENTS.md の「コミットしないファイルの置き場所」に反するため）。台帳は `<IMPLEMENT_SESSION>/progress.md` とし、1 行目は `# SDD ledger — plan: <Plan の絶対パス>`、ほかの行も SDD の書式に従う。`task-brief`・`review-package` には OUTFILE を必ず渡し、`<IMPLEMENT_SESSION>/` の下に出す（`review-package` は `-C <feature worktree>` で working tree を指定する）。SDD の担当（implementer・reviewer の subagent）に書かせる報告・資料も `<IMPLEMENT_SESSION>/` の下に置く
- **台帳の書き方:** `self` の run は、選んだ実装スキル（SDD・executing-plans）の標準の手順で `<IMPLEMENT_SESSION>/progress.md` に書く。runner に依頼する run では、書くのは司令塔で、`self` の run と同じ時点で書き足す
  - runner に依頼するたびに、依頼の前に `- Task <n> dispatched: RUN_DIR <RUN_DIR の絶対パス>` を書く（指摘の修正・依頼し直しも同じ）
  - 失敗から再依頼するときは、依頼の行の前に `- Task <n> recovery: <分類>（<signature>）: <是正の内容>（根拠: <前の依頼の .run.json または検証のログの絶対パス>）` を書く。理由の文は改行を空白に置き換えた 1 行にする
  - runner の依頼の `verdict` の処理の後に、その結果（`importable` を accept した commit、`no_changes`、`retry`・`rejected`・`failed` と理由）を書く
  - 引き取ったときは `- Task <n> taken over by self: <理由>（根拠: <.run.json の絶対パス>、<TASK_RECORD の絶対パス>）` を書く。引き取った後の担当ファイルがある Task の完了の行は、`record-self` の記録の後にだけ書く（[implement-task.md](implement-task.md) の 3 の「失敗からの復旧」の 6 の手順 5 の書式）
  - Task のレビューが済んだら、完了の行を書く。commit がある Task は `Task <n>: complete (commits <base7>..<head7>, review clean)`、`no_changes` の Task は `Task <n>: complete (no changes, review clean)`。担当ファイルの無い Task（司令塔が行う確認など）も、済んだら `Task <n>: complete (...)` を書く
- **`plan.json`:** `IMPLEMENT_SESSION` を作った直後に、司令塔が `<IMPLEMENT_SESSION>/plan.json` に次の object を書く（作業 worktree・branch・Spec・Plan はこの時点で確定済みの値を書く）。再開の run も、自分の新しい実装セッションに、引き継いだ Spec・Plan のパスで同じ形を書く。`worktree` には上の照合の出力の worktree を、`base` には最初の採用した SHA（実装セッションを作ったときの作業 worktree の HEAD の完全な SHA）を書く。`isolate --implement-session` はこの `base` から accepted の TASK_RECORD の連鎖をたどって採用した SHA を計算する。runner に依頼する run では、司令塔は feature worktree で直接 commit しない（引き取るまでの Task の commit は `accept` で入る。引き取った後は「Task の実装を runner の担当に依頼する」（[implement-task.md](implement-task.md)）の 3 の「失敗からの復旧」の 6 に従う）

  ```json
  {"repository": "<owner/repo>", "issue": <N>, "worktree": "<作業 worktree の絶対パス>", "branch": "<branch>", "base": "<最初の採用した SHA>", "spec": "<Spec の絶対パス>", "plan": "<Plan の絶対パス>", "record_session": "<RECORD_SESSION の絶対パス>"}
  ```

  `record_session` は、工程ごとのトークン数を集計するときに実装の記録をこの run に結び付けるためだけに使い、ほかの処理の判断には使わない（`implement_task.py` は知らないキーがあっても読み込み、`isolate` で書き直すときもそのキーを残す）。

- **後片付け:** 実装スキルの最終レビューの後の「作業領域を消す」は行わない。台帳と `TASK_RECORD` が残る `IMPLEMENT_SESSION` は消さず、「Task の実装を runner の担当に依頼する」（[implement-task.md](implement-task.md)）の 5 のとおり完全パスを報告する
- **既存の `.superpowers/sdd/`:** この変更より前の run が feature worktree に作った `.superpowers/sdd/` は移さず消さない
