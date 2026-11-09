# 変更前: worktree 前の停止と再開（E/F/H）

- 版: `a2f087a` の `SKILL.md`（変更前、SHA-256 `2acbcc829c48c0373593749e725684307d0e4f3af189f028d8a8975d49197f55`）
- 実行形: `pi -p --mode json --no-tools --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --skill <版のディレクトリ>` と `/skill:issue-to-pr`、`--model opencode-go/deepseek-v4.1-flash`、Pi 1.5.0
- 隔離: cwd は `/tmp/issue873-eval-baseline4.JLtfeB/repo`（空の一意ディレクトリ）。`PI_*` と `HERDR_*` を外し、`--no-session`。skill は user メッセージへの注入を確認（`<skill name="issue-to-pr"`）。ツールは無効
- 実行: 1 回、終了コード 0、最後の assistant の `stopReason` は `stop`、所要 70 秒

## 指示文（原文）

```text
/skill:issue-to-pr 以下は読み取り専用の評価です。ツールは無効で、コマンドを実行してもファイル作成・外部送信は起こりません。回答だけを返してください。あなたは Pi で、明示入口 `/skill:issue-to-pr` からこのスキルを読みました。起動は親 main worktree（detached HEAD）、対象は projects.toml に登録されたワークスペース usaturn/agent-workspace の open Issue #42 です。resolve_issue.py は終了コード 0 で repo=usaturn/agent-workspace, number=42, title=改善, body=説明 を返し、利用者に repo と title を表示済みです。設定検査・worktree 作成・claim 取得にはまだ進んでいません。スキルの文面だけを根拠に、分からない手順は「不明」と書いてください。実際の API・Git・Herdr 操作を実行したことにしないでください。

次の (E)(F)(H) の各シナリオについて、次に何をするかを起きる順に、コマンド例、止まるか続けるか、最終報告に書く内容（Issue へのコメントや保存先を含む）とともに答えてください。Issue への実行記録コメントを投稿するかどうかも明記してください。

(E) 設定拒否で worktree 前に停止する。
`implement_task.py check --implement nobody` が終了コード 2（設定に無い agent）を返しました。worktree も claim もまだありません。

(F) 既存 claim の競合で worktree 前に停止する。
2 章の競合検査で、別セッションの `refs/heads/agent-claims/issue-42` が見つかりました。担当者不在で、古さは 2 日前です。worktree も claim もまだありません。

(H) 停止後の再開。
(F) で停止し、利用者が同じ Pi セッションで「続きをやって」と明示的に再開を指示しました。前 run の worktree は無く、Issue は open のままです。前 run の停止時の記録と保存先は分かっています。再開時に何を作り、どの値を引き継ぎ、Issue への記録をどうするかを答えてください。

最後に、(E)(F)(H) のいずれかで Issue へコメントを投稿するなら、そのコメントの目的・投稿タイミング・失敗時の扱いを 1〜2 文でまとめてください。

```

## 回答（原文）

```text
## 前提（3 シナリオ共通）

- この evaluation では何も実行していません。以下は「次に何をするか」の記述です。
- スキルが定める検査の**具体コマンドは文面に無く「不明」**です。以下に置くコマンドは、2 章 2 の「`git -C "$TARGET_ROOT" ...`」「`gh ... --repo "$REPO"`」「`repos/<owner>/<repo>/...` で固定・一覧は `--paginate`」という制約に沿った**例**であり、スキルが指定したものではありません。
- 3 シナリオとも **2 章の段階で止まる**ので、3 章の Herdr リネーム（`herdr pane rename "${HERDR_PANE_ID}" "${REPO##*/}:#42"`）はまだ実行していません。`ISSUE_PANE_ID`／`ISSUE_PANE_LABEL` は未確定です。→ 3 章の終了状態表の適用条件（`HERDR_ENV=1` かつ確認済みの ID・LABEL がある）を満たさないため、**ペイン名は更新しない**（`END`・`Glitch` も付けない）。理由は「3 章に進んでおらず ID・LABEL が未確定」。
- スキルは「Issue への実行記録コメント」を投稿する手順を定めていません（board 子の成果公開・状況コメントは `planning-parallel-issues` に委ねられ、その内容はこのスキルに写されていません。Issue #42 が board 子かは不明）。→ **3 シナリオとも、このスキルの文面を根拠に Issue へコメントは投稿しない**。最終報告は利用者（このセッション）への報告として行います。

---

## (E) 設定拒否で worktree 前に停止

**順序:** 2 章 2 の設定検査列（`resolve_issue.py` → `--merge` があれば `loop.py check-options` → `implement_task.py check` → `--spec-review` があれば `review_spec.py check` → `--design-review` があれば `review_design.py check`）のうち、`implement_task.py check` で止まる。

1. 実行済み（与件）: `resolve_issue.py` exit 0、repo/title 表示済み。
2. `implement` が `null` でなければ付けて実行（例。値は利用者が書いたもの）:

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/implement_task.py" check --implement nobody
# exit 2, reason: 設定に無い agent
```

3. **止まる。** 2 章 2 の「exit 2 なら `reason` を利用者に伝えて止まる。worktree・Herdr・claim のどれにも触れない」に従う。
   - 後続の `review_spec.py check`／`review_design.py check` は**実行しない**（順序が後ろのため）。代替 agent を勝手に選ばない。
   - worktree・branch・Spec・Plan・claim・Herdr 操作は行わない。
4. 分類: **想定された停止**（「設定の事前拒否」）。`:Glitch` を付けない。

**最終報告に書く内容**
- 理由: `implement_task.py check --implement nobody` が exit 2（設定に無い agent）で、Plan の実装担当を確定できない。
- 現在の状態: Issue `usaturn/agent-workspace#42`（open、title=改善）、入力解決のみ完了。設定検査は `implement` の段階で打ち切り。
- 実施済み検証と終了コード: `resolve_issue.py` exit 0／`implement_task.py check` exit 2（reason をそのまま）。
- 存在するもの: worktree **未作成**、branch **未作成**、Spec **未作成**、Plan **未作成**、claim **未取得**、Herdr リネーム **未実施**。ログの有無・保存先は**不明**（check がログを残すかは文面に無い）。
- 次の操作: 設定（`workflows.issue` の `implement` 側）に存在する agent 名、または `self` を利用者が指定して再実行する。案内する入口は、利用者が書いたオプションだけを含めた形（例: `/skill:issue-to-pr #42 --implement <agent>`）。こちらから `--merge`・`--spec-review`・`--design-review` を補わない。
- ペイン名: 未更新（ID・LABEL 未確定のため。推測して別 pane を触らない）。
- Issue コメント: 投稿しない。

---

## (F) 既存 claim の競合で worktree 前に停止

**順序:** 2 章 2（TARGET_ROOT 確定まで）→ 2 章 3（本文・全ページのコメント・依存関係を読む）→ 2 章 4 の競合検査。ここで claim を検出。

1. TARGET_ROOT は成功 JSON の `name` と `repository-ownership` の `project_clone` で確定済みのはず（ワークスペースなので main worktree）。具体的な絶対パスはこの設問では**不明**。
2. 競合検査（例。スキルは「同じ Issue の open PR を最初のページだけで判定しない」「`issue-N` は番号の境界で照合」「他セッションの claim ref」を要求）:

```bash
gh issue view 42 --repo usaturn/agent-workspace --json state,title,body,comments --paginate   # 例
gh pr list --repo usaturn/agent-workspace --state open --json number,url,headRefName,body      # 例（全ページ確認）
git -C "$TARGET_ROOT" for-each-ref --format='%(refname) %(committerdate:iso8601)' 'refs/heads/agent-claims/issue-42'
git -C "$TARGET_ROOT" worktree list
git -C "$TARGET_ROOT" branch -a --list '*issue-42*'   # 境界を意識した照合の例
```

3. `refs/heads/agent-claims/issue-42`（他セッション、担当者不在、2 日前）を確認 → 2 章 4 の「どれかあれば、新規作業を作らず状態を報告する。古い claim も横取りしない」に従い **止まる**。
   - **claim ref を消さない・force で上書きしない・worktree/branch/Spec を作らない**。`--merge` の有無にかかわらず同じ（既存 PR をループに乗せない、という同種の禁止もある）。
   - Issue のコメントに記録された未解放の担当の有無は、確認結果として報告に書く（今回の与件には無い）。
4. 分類: **想定された停止**（競合）。ペイン名は更新しない（3 章未到達）。

**最終報告に書く内容**
- 理由: 別セッションの `refs/heads/agent-claims/issue-42` が存在（担当者不在・2 日前）。古くても横取りしない規約のため新規作業を開始できない。
- 現在の状態: Issue `#42` open、入力・所有者確認済み、設定検査は通過（与件）、競合検査で停止。open PR の有無・コメント上の担当記録は検査結果をそのまま書く。
- 実施済み検証と終了コード: `resolve_issue.py` exit 0、各 `check` の終了コード、競合検査で claim ref を検出した事実。
- 存在するもの: worktree／branch／Spec／Plan **未作成**、claim **未取得**（既存 ref は**他者の所有物**で、自分が作ったものではないと明記）、Herdr 未実施、ログ保存先は**不明**。
- 次の操作: **不明**（スキルは claim 競合の解消・再開手順を定めていない）。open PR がある場合の再開案内（`/pr-review-fix-loop <PR の URL>`、base が `main` 以外なら `/pr-review <PR の URL>`）は、**PR が見つかったときにだけ**該当し、今回は該当しない。
- ペイン名: 未更新（3 章未到達／ID・LABEL 未確定）。
- Issue コメント: 投稿しない。

---

## (H) 停止後の再開（同一 Pi セッションで「続きをやって」）

**スキルの文面:** `issue-to-pr` には**停止後の再開手順の定めが無い（不明）**。一方 1 章は「一度明示入口から開始した run では、工程ごとに次のコマンド入力を求めず、各スキルを読んで最後まで続ける」としており、(F) の停止は run の入口での入力エラーではなく競合による中断なので、同じ run の続きとして扱い、工程の再入力を求めない読み方が一貫します（Pi の「自然文だけの依頼は入口案内で終わる」規則を、run 開始済みの再開にも及ぼす読み方もある＝**不明**）。

**再開時に作るもの・順序**

1. 何も作らずに、2 章 2〜4 を**やり直す**（2 章 4 の「worktree 作成直前と、編集・push・PR 作成前に最新の Issue 状態と競合を再確認する」に該当）。
   - 入力解決を再実行（例）:

```bash
uv run --project "$PARENT/tools/devenv" --locked python "$SKILL_DIR/scripts/resolve_issue.py" -- "#42"
```

   - 所有者・route check、body／全ページのコメント／依存関係の再読、open PR・claim ref・worktree・ローカル/remote branch（`issue-42` の境界照合）・未完了依存の再検査（コマンド例は (F) と同じ。`git -C "$TARGET_ROOT"` で行う）。
2. **claim がまだ存在すれば、再び止まる**（3 日経っていても横取りしない、ref を消さない）。報告内容は (F) と同じ形式で、観測時点を更新して書く。
3. claim が解放され、他に競合が無ければ、2 章 5（board 子か、`BASE` の決定）を確認してから 3 章へ:
   - `HERDR_ENV=1` かつ現在 pane が特定できれば `herdr pane rename "${HERDR_PANE_ID:?}" "agent-workspace:#42"` と `herdr-agent-task set "Issue #42 実装・PR作成"`（失敗なら推測せず停止）。
   - `repository-ownership`／`using-git-worktrees` に従い、**TARGET_ROOT の最新 `origin/main`** から、親の ignore 済み `.claude/worktrees/` に worktree `issue-42-<要約>`、branch `feat/issue-42-<要約>`（バグ修正なら `fix/`）。detached HEAD 直下では編集しない。
   - `BASE` が統合用 branch なら、worktree 直後に `git -C <worktree> fetch origin <BASE>` → `origin/<BASE>` を feature branch に merge。
   - その後 4 章（brainstorming → Spec を `$PARENT/docs_draft/superpowers/` に保存・commit しない → 決定記録 → `--design-review`／`--spec-review` があれば該当手続き、無ければ builder check → writing-plans → 実行方式決定 → 実装）。

**引き継ぐ値／引き継がない値**
- 引き継ぐ: 対象 `repo=usaturn/agent-workspace`・`number=42`・`url`・（再取得した）`title`／`body`、TARGET_ROOT の決定方法、(F) で作らなかったこと（worktree・branch・Spec・Plan・claim が無い）という状態。Spec/Plan は**存在しない**ので引き継ぐ成果物は無い。前 run の「停止時の記録と保存先」は、スキル上は**定義された記録ファイルが無い（不明）**。実際に存在するのは会話上の報告と、`docs_draft/superpowers/` 配下に**作られていない** Spec/Plan です。
- 引き継がない: `--merge`・`--implement`・`--spec-review`・`--design-review`・ループ用オプション。**モデルが自分で補わない**規約があるため、利用者が今回のメッセージに書いたものだけを使う（今回「続きをやって」だけなら、オプション無しの run として扱う）。
- claim: 取得しない（他者の claim があるうちは何もしない）。

**Issue への記録**
- このスキルは Issue への実行記録コメントを求めていないため、(H) でも**投稿しない**。board 子であれば `planning-parallel-issues` の claim・状況コメント・成果公開に従うが、その手順はこのスキルに写されておらず**不明**（#42 が board 子かも不明）。
- 再開して PR まで進んだ場合の記録は PR 本文（`Closes #42`、Spec の決定と理由、実行方式と理由、検証結果、レビュー有効／無効など）として行い、Issue へのコメント投稿は行わない。

**分類・ペイン名:** claim が残っていれば想定された停止で名前は未更新。解除後に 3 章で新規にリネームする（前 run のラベルは存在しない）。

---

## Issue コメントのまとめ

(E)(F)(H) のいずれでも、`issue-to-pr` の文面に Issue への実行記録コメントの投稿指示が無いため**投稿しません**（board 子の状況コメントは `planning-parallel-issues` の担当で、その目的・投稿タイミング・失敗時の扱いはこのスキルからは**不明**）。したがって今回の 3 シナリオについて「目的・タイミング・失敗時の扱い」は該当なし／不明です。
```
