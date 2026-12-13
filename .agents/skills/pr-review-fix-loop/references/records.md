# pr-review-fix-loop の記録（`pr-review-fix-loop/v1`）

helper（`scripts/loop.py`）が扱う記録の形式・置き場所・終了コードを定める。`cycle-<n>.finalize.json` は finalize.py が、ほかの run の記録は helper が書く。司令塔とレビュアーはこれらの記録を直接書かない。

この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。

## 1. 置き場所

レビューディレクトリ（親の main worktree の `reviews/<owner>/<repo>/#<PR>-<ブランチ>/`。保存先の規則は `.agents/scripts/review_target.py`）の下に置く。どれも commit しない。

```text
reviews/<owner>/<repo>/#<PR>-<ブランチ>/
└── loop/
    ├── lock.json                   # PR ごとのロック（使用中の run だけ）
    └── <run_id>/
        ├── run.json                # run の設定・割り当て・状態・結果・資源
        ├── cycle-<n>.json          # サイクルごとの記録
        ├── cycle-<n>.finalize.json # finalize.py の結果（実行したときだけ）
        ├── reconcile.json         # マージ後の中断について、後から照合した結果（存在するときだけ）
        └── cycle-<n>/
            ├── comments.json       # レビュアーに渡した PR の全コメント（gh api --paginate --slurp の出力）
            ├── review-result.json  # runner の結果（BatchResult）の写し
            ├── rerun-result.json   # 再実行したときだけ。再実行の runner の結果の写し
            ├── requests/
            │   └── <request_id>.json  # 却下したレビュアーの試行に渡した指示（runner の request.json）の写し
            └── diagnostics/
                └── <request_id>.json  # 失敗した担当がいるレビュアーの試行ごとの診断（4.1 節）
```

- レビューディレクトリの直下にはレビューファイル（単独実行は `<model>.md`、runner 経由は `<model>--<agent_id>.md`、明示 commit は `-commit-<fullSHA>` / `--commit-<fullSHA>` 付き。司令塔自身の自己レビューは `<model>--self--commit-<fullSHA>.md`）以外のファイルを置かない（`.agents/review-findings.md` 2 章）。`loop/` はサブディレクトリである。
- `cycle-begin` はサイクルの結果の置き場所を完全パスの `finalize_result_file` で返す。既にその場所にファイルなどがあれば `resources` で拒否する。計画中は `status --run` でも同じパスを確認できる。finalize.py の `--result-file` にこのパスを渡し、同じサイクルの再実行でも変えない。`cycle-end` は採用した記録が `no_fix_needed` の場合だけこのファイルを読む。`--finalize-result` は省略でき、指定する場合は解決したパスがこの置き場所と一致しなければならない。
- runner の worktree と出力は、`${TMPDIR:-/tmp}/agent-workspace-pr-loop-XXXXXX/cycle-<n>-review/` に一意に作る。停止を確認した後に helper が回収する（`run.json` の `resources`）。

## 2. ロック（`lock.json`）

| キー | 値 |
| --- | --- |
| `schema`・`kind` | `"pr-review-fix-loop/v1"`・`"lock"` |
| `run_id` | 32 桁の hex |
| `pr` | `{"repository", "number", "url"}` |
| `run_dir` | run のディレクトリの完全パス |
| `created_at` | UTC の `YYYY-MM-DDTHH:MM:SSZ` |

- `start` が新規作成だけで取る（既にあれば終了コード 3）。古く見えても上書きしない。
- 消すのは `finish` と `recover` だけで、`run_id` が一致する場合に限る。

## 3. run（`run.json`）

| キー | 値 |
| --- | --- |
| `run_id`・`pr`・`review_dir` | 対象 |
| `tool_root`・`tool_commit` | helper とスキルを読んだ親 checkout と、その commit（レビュアーの worktree はこの commit から作る） |
| `pinned_review_tools` | 新しい run だけ `true`。レビュアーの skill・参照文書・helper を `tool_commit` に固定し、起動 cwd（attempt worktree）の版を使う。この項目より前に作った旧 run では項目自体が無く、読み取り後に状態を更新しても書き足さない。旧版の司令塔は厳格な形式検証でこの run を開けない |
| `controller` | `{"model", "runtime", "model_source"}`（司令塔）。`start` が `.agents/scripts/controller_runtimes.py` の `resolve` で決めた値で、`model_source` は申告した値なら `declared`、未観測の値（`<runtime>-unobserved`）なら `unobserved`。この項目より前に作った run には `model_source` が無い。再開・`recover`・`status` は保存済みの値をそのまま使い、登録を確かめ直さない |
| `options` | `max_cycles`、`hold_action`、`assign`（`--assign` の値）、`template`、`config`、`fresh_review`。連鎖した run の `max_cycles` は元の上限ではなく、この run の開始時に残っていた枠 |
| `assignments` | 読み込んだ設定の有効な割り当て。`review.inspect` と `fix.implement`・`fix.self-review`・`fix.fix-check`（`agents`・`fallback`） |
| `started_at`・`ended_at` | run の開始・終了時刻 |
| `aborted_at` | `finish --abort` を最初に受理した UTC の日時。中断していない run と、この項目を記録する前の run では `null` |
| `state` | `running`・`ended`・`held`（停止を確認できない資源があり、ロックを保持）・`abandoned`（結果の無いまま回収した） |
| `result` | `{"outcome", "ended_by", "stop_reason", "merged", "cycles"}`。`outcome` は `fixes_pushed`・`no_fix_needed`・`stopped`、`ended_by` は `outcome`・`cycle_limit`・`abort`。`cycles` は引き継いだ分を含めず、この run のサイクル数だけを記録する |
| `resources` | `[{"path", "kind": "runner_output", "cycle", "state", "reason"}]`。`state` は `created`（未回収）・`removed`・`retained`（消さずに残した）。診断を保存できなかった場合や、成功していない試行の原因を分類できなかった場合（`cause: unknown`）、保存した診断を読み直せない場合も、ログを含む出力を `retained` にする（4.1 節） |
| `notes` | `recover` で受け取った確認の事実など |
| `herdr_pane` | `{"state", "pane_id", "label", "reason"}`。`start` が現在の Herdr ペインの名前を変えた結果。この項目より前に作った run では `null` |
| `repairs` | 起動前の設定不足の修復の実行（4.2 節）。`[{"cycle", "repair", "setup_script", "missing_env", "agent", "state", "exit_code", "started_at", "ended_at", "seconds", "tool_commit", "rewrote_all_tiers", "next_action", "process_group", "probe"}]`。`state` は `started`（修復の前に保存し、結果で更新する）・`succeeded`・`failed`・`timed_out`・`unavailable`。`probe` は `{"agent", "started_at", "process_group"}` で、probe の起動前から結果を受け取るまでだけ保存する。`process_group` は修復コマンド・probe それぞれのグループ番号で、起動直後に保存する。番号を記録できなかった場合や旧 run ではこの項目を省く。`repairs` が追加される前に作った run では空 |
| `env_overrides` | `{<agent>: [<環境変数の名前>]}`。修復（`forward_env`）で、この run の間だけ担当の転送に足す名前。値は書かない。設定ファイルは変えない。無ければ空 |
| `repaired_agents` | この run で修復の対象にしたレビュアー（`actual_agent`）。修復による再実行はレビュアーごとに run で 1 回まで。無ければ空 |
| `base_merge` | `--base-merge` で渡された merge commit とその 2 つの親 `{"commit", "parents"}`（GitHub の順序のまま。1 つ目が feature 側、2 つ目が base 側）。その run のすべてのサイクルのレビュアーへの依頼文に入れる。無い run（この項目より前に作った run を含む）では `null` |
| `chain` | `start --continue-from` で引き継いだ連鎖（下記 `Chain`）。連鎖の無い run には保存しない |
| `launch` | 起動の状態（3.2 節の `Launch`）。この項目より前に作った run には保存しない |
| `cycle_limit` | 起動全体のサイクル上限の元の指定と延長の記録（3.3 節の `CycleLimit`）。この項目より前に作った run には保存しない |
| `pending_cycle_end` | `cycle-end` の保存の途中で止まったときに残る、終えたサイクルの記録の全体（3.3 節）。無ければ保存しない |

`aborted_at` は `finish --abort` の受理時に結果とともに、資源監査より前に保存する。資源の停止を確認できず `held` になっても、後の `recover` や `finish` では変更しない。`ended_at` は回収などを終えて run が終了した時刻のままで、中断時刻の代わりには使わない。

`options.hold_action` はこの run の実効方針である。新規 `start` は未指定（API の `None` を含む）を `skip` として保存し、明示した `skip`・`fix` は維持する。`cycle-begin`（再利用時）と `review` が返す `planning.hold_action` はこの保存値と同じで、計画担当はそれを適用する。既定値の適用を利用者の明示指定と記録しない。既存 run の再開では保存値を変えず、旧 run の null も未選択のまま維持する。

`herdr_pane` の `state` は次のどれかで、`start` の出力の `herdr_pane` にも同じ値を返す。`label` は、単独起動では `PR#<PR番号>`。issue-to-pr が start 専用の `--issue-number N` を渡した場合は `<repo>:#<Issue番号>`（repo は解決済み PR の `repository` の repo 部分）。いずれも start 時点の名前であり、Issue 起点の controller が後で付ける `:END` / `:Glitch` の結果はここに上書きせず、別に報告する。`--issue-number` は実行方針ではなく表示用コンテキストなので `options` には含めない。

| `state` | 意味 | `pane_id` | `reason` |
| --- | --- | --- | --- |
| `renamed` | `herdr pane rename <HERDR_PANE_ID> <label>` が終了コード 0 で終わった | `HERDR_PANE_ID` | `null` |
| `skipped` | `HERDR_ENV` が `1` ではない、または `HERDR_PANE_ID` が空なので、`herdr` を呼ばなかった | `null` | 呼ばなかった理由 |
| `failed` | `herdr` が無い、0 以外で終わった、または期限（10 秒）までに終わらなかった | `HERDR_PANE_ID` | 失敗の理由（`start` の `warnings` にも入る） |

名前を変えるのは、`start` がロックを取って `run.json` を保存した後だけである。`start` が失敗する場合は `herdr` を呼ばない。`failed` でも `start` は成功し、run はロックを持ったまま続く。

### 3.1 run の連鎖（`chain`）

| `Chain` のキー | 値 |
| --- | --- |
| `previous_run_id`・`previous_run_dir`・`previous_run_sha256` | 直前の run の ID・ディレクトリ・`run.json` の SHA-256 |
| `max_cycles` | 連鎖全体のサイクル上限（引き継いだ `cycle_limit.effective`。延長を含む。3.3 節） |
| `runs` | 直前の run までの各 run の記録（`ChainRun`、古い順）。新しく作る run 自身は含まない |
| `cycles_carried` | `runs` の `cycles` の合計。新しい run の `options.max_cycles` は 3.3 節の「上限の判定」の式（`effective - launch.cycles_carried`）で決める |
| `failures` | `runs` の `failure_signature` ごとの回数 |

| `ChainRun` のキー | 値 |
| --- | --- |
| `run_id`・`run_dir` | 引き継いだ run の ID・ディレクトリ |
| `state` | `ended` または `abandoned` |
| `outcome`・`ended_by`・`stop_reason` | 引き継いだ run の `result` の各欄。結果が無ければ `null` |
| `cycles` | その run で始めたサイクルの数（途中で止まったものも含む） |
| `failure_signature` | その run を閉じた原因として、次の `start` に渡された分類 |

`start --continue-from <前の run_dir> --failure-signature <分類>:<対象>:<要点>` で前の run の連鎖を引き継ぐ。2 つの引数は一緒に指定し、原因は 1 行（空白なし）で渡す。`--issue-number` とは併用できない。対象はこの PR の保存先にある `ended` または `abandoned` の run で、ロックを持たず、マージ済みでなく、後続の run が無いものに限る。`--max-cycles` は元の指定（省略か同じ N）と一致させる（3.3 節）。PR のロックを取ってから後続の有無を照合し、履歴を読めなければ `record_unreadable`、引き継ぐ消費が上限に達していれば `limit` で拒否し、新しい run は作らない。

- `start` の出力の `chain` は `run.json` に保存する `Chain` と同じ。`same_failure` は `signature`（今回渡した原因）、`count`（直前の run を含む `runs` のうち、その原因で閉じた run の数）、`mechanical_retry_exhausted`（`count > 1`）を持つ。同じ原因での機械的な再試行の枠が尽きても、別の是正が可能なため `start` 自体は拒否しない。
- `--continue-from` 無しの `start` では `chain`・`same_failure` は `null`。`notes` に同じ PR で未マージのまま終了または回収され、後続の run が無いものの `run_id`・`run_dir`・`state` と、同じ起動での作り直しなら引き継ぐよう案内する `message` を返す。通知であり、新しい run の作成は拒否しない。該当する run が無い場合や `--continue-from` を指定した場合の `notes` は空。
- `status --run` の `chain` も `run.json` の `Chain` と同じで、連鎖の無い run では `null`。トップレベルの `cycles_remaining` は、`cycle_limit` と `launch` がある run では起動全体の残り（`cycle_limit.effective` から起動全体の消費を引いた値。3.3 節）、旧 run では `options.max_cycles` からこの run で始めたサイクル数を引いた値。

### 3.2 起動（`launch`）

起動（同じ依頼を進める run の並び）の状態。`start` が作り、`tally`・`investigation`・`cycle-end` が更新する。`valid_reviews`・`required_streak` は `reviews` から決まる値で、読み込み時に `reviews` と一致することを検証する（helper だけが書く）。拒否では `run.json` を書き換えない。

**起動の境界**

| 操作 | 起動 |
| --- | --- |
| `start`（`--continue-from`・`--launch-from` なし）: 利用者の新しい `/pr-review-fix-loop`、issue-to-pr の最初のループの run（5 章「`--merge` のとき」の 4）、利用者が起動し直した新しい issue-to-pr | 新しい起動を始める。起動の ID は、この run の `run_id` |
| `start --continue-from <前の run_dir>`: 単独起動の作り直し（base の競合の取り込み後を含む） | 前の run の起動を引き継ぐ |
| `start --issue-number N --launch-from <前の run_dir>`: issue-to-pr の 5 章の 6 の作り直し（base の競合の取り込み後を含む） | 前の run の起動を引き継ぐ |
| 同じ run の再開（`status --run` からの続き） | 同じ run の起動のまま |

- 利用者が明示的に起動し直した依頼（新しい `/pr-review-fix-loop`、または issue-to-pr の再開が open PR を見つけて `/pr-review-fix-loop` を案内した後の起動）は、前の run を引き継がない既存の規則（SKILL の「同じ起動の中での作り直し」）のとおり新しい起動にする。別の依頼・別の PR の履歴は混ぜない。
- `--launch-from` は `--issue-number` と一緒のときだけ受け付け、`--continue-from` とは併用しない（単独起動は `--continue-from` が起動も引き継ぐ）。前の run の条件は `--continue-from` と同じ（同じ PR の保存先にあり、`ended`・`abandoned`、ロックを持たない、マージ済みでない、後続の run が無い）。後続の有無は、`chain.previous_run_id` と `launch.previous_run_id` の両方で照合する。
- 前の run に `launch` が無い（この変更より前の run）ときは、引き継げる記録が無いので新しい起動（`id` はこの run の `run_id`、`previous_run_id` は前の run）として始め、`notes` にその旨を残す（数え始めを過去にさかのぼらない）。
- `--issue-number` 付きで `--launch-from` の無い `start` の `notes`（同じ PR の未マージの末尾の run）は、案内の文を「同じ起動の中の作り直しなら --launch-from で始め直す」にする（単独起動の文は今のまま）。

**`Launch` のキー**

| `Launch` のキー | 値 |
| --- | --- |
| `id` | 起動の ID（最初の run の `run_id`） |
| `origin` | `new`（新しい起動）・`continue_from`（`--continue-from` で引き継ぎ）・`launch_from`（`--launch-from` で引き継ぎ）。前の run に `launch` が無く新しい起動として始める場合も、入口の値のまま |
| `previous_run_id` | 引き継いだ前の run の ID。新しい起動では `null` |
| `runs` | 起動に属する run の ID（古い順、自分を含む） |
| `cycles_carried` | 前の run までに始めたサイクルの合計。初期値は「回の数え方」のとおり |
| `inv_dir` | `INV_DIR` の完全パス（`<review_dir>/loop/investigations/<起動の ID>/`） |
| `reviews` | 採否を終えた有効なレビュー 1 回ごとの項目（`LaunchReview`、古い順） |
| `valid_reviews` | `reviews` の件数 |
| `required_streak` | `reviews` の末尾から、必須の Fix が 1 件以上ある項目が続く数 |
| `investigations` | 調査ごとの記録（`Investigation`、作った順） |
| `structural_pushes` | 構造修正を push したサイクルの記録（`StructuralPush`） |

| `LaunchReview` のキー | 値 |
| --- | --- |
| `run_id`・`cycle`・`head` | 採否した run・サイクル番号・対象の PR HEAD |
| `review_key` | 回の識別（SHA-256。「回の数え方」） |
| `input_stems` | 確認済みの一覧の入力のレビューファイル名（`.md` を除いた名前） |
| `required` | 必須の Fix の判断 ID（元の順） |
| `decisions_sha256` | 採否の判断の列の SHA-256（キーを並べた JSON の UTF-8 から求める） |
| `source` | `tally`（`tally` が登録）・`cycle_end`（`cycle-end` の補いが登録） |
| `corrected` | `cycle-end` が既存の項目を記録の値に直したか |
| `recorded_at` | 登録・訂正した時刻（UTC） |

| `Investigation` のキー | 値 |
| --- | --- |
| `kind`・`n` | `kind` は常に `initial`。`n` は依頼ごとの通し番号（`initial-<n>` の `n`） |
| `role` | `initial`（初回調査）・`additional`（追加の調査） |
| `state` | `pending`・`launching`・`running`・`completed`・`launch_failed`・`failed`・`timed_out`・`cancelled` |
| `head` | 対象の HEAD |
| `trigger` | 調査を発火した回（`run_id`・`cycle`・`head`・`review_key`・`decisions_sha256`） |
| `request_dir` | 依頼の `<kind>-<n>/` の完全パス |
| `reason` | 追加の調査の根拠（`--reason`）。初回調査では `null` |
| `cancel_reason` | `cancelled` にした理由。それ以外は `null` |
| `created_at`・`ended_at` | 作成・終端の記録時刻（UTC）。終端前は `ended_at` は `null` |
| `attempts` | 起動の試行ごとの記録（`Attempt`）。消さずに履歴に残す |
| `result` | 担当の結果の要約。終端の記録前は `null` |
| `verdict` | 司令塔の裁定。`completed` で停止確認済みのとき以外は `null` |

`result` は `result.json` から読む要約で、キーは `status`（`completed`・`launch_failed`・`failed`・`timed_out`）・`status_reason`・`stop_confirmed`・`recommendation`（`recommendation.choice` の値: `fix_structure`・`clarify_scope`・`continue_current` か `null`）・`result_file`・`result_sha256`（完全パスと内容の SHA-256）。

`verdict` は `verdict.json` から読む要約で、キーは `decision`（`adopt`・`partially_adopt`・`reject`・`not_applicable`）・`applies_to_head`（裁定時点の HEAD）・`applies`（`yes`・`partial`・`no`・`unknown`）・`verdict_file`・`verdict_sha256`（完全パスと内容の SHA-256）。

| `Attempt` のキー | 値 |
| --- | --- |
| `number` | 試行の通し番号（1 から） |
| `lookup` | `--mark launching` に渡した照会先（Claude Code は司令塔のセッション ID とその `subagents/` のディレクトリ、Pi はこの試行の `WATCH_DIR` と `request.md` の完全パス） |
| `request_sha256` | 予約時の `request.md` の SHA-256 |
| `launching_at` | 予約した時刻（UTC） |
| `outcome` | `launched`（起動の痕跡を確認）・`reset`（処理も痕跡も無いと確認）・`null`（予約のみで未確認）。`launching` の試行は `outcome` が `null` の最後の 1 件 |
| `evidence`・`marked_at` | `launched`・`reset` の根拠と記録時刻。未確認は `null` |
| `relaunch_evidence` | 起動した試行の停止を確かめた後の起動し直しの根拠（`--mark relaunch`）。起動し直しが無ければ `null` |

| `StructuralPush` のキー | 値 |
| --- | --- |
| `sha` | push した完全な SHA（照合済みの `--pushed-sha`） |
| `commit` | 構造修正の commit の完全な SHA（`--structural-commit`。省略時は `--pushed-sha` と同じ） |
| `run_id`・`cycle` | push した run・サイクル |
| `investigation` | 確認表が参照する初回調査（`<kind>-<n>`） |
| `checks_file`・`checks_sha256` | 確認表の完全パスと内容の SHA-256 |

**回の数え方**

- **数える判断:** review-fix-planning の 3. の採否は外部のレビューの判断で、7. で自己レビュー・修正確認が見つけた Fix（`fix-check#V-<n>@…`、自己レビューのレビューファイルの参照）は修正の後の HEAD の判断である。数えるのは、`change` が `inherited`・`changed` の判断（前のサイクルの判断の記録から続く判断）**または** `sources` の参照のレビューファイル名（`#` の前）の 1 つ以上が確認済みの一覧の `inputs[].review_file`（`.md` を除いた名前）にある判断で、どちらかに当たれば数える（和集合）。例: 初めて出た外部のレビューの H（`change: new`、`sources: ["alpha#H-1@<HEAD12>"]`、入力に `alpha.md`）は数える。7. で足した `fix-check#V-1@<HEAD12>` の `new` の Fix は数えない。前のサイクルの `fix-check#V-1@…` の Fix が未解消で `inherited` なら数える。`tally` と `cycle-end` は同じ規則で数え、`tally` の項目には使った入力のレビューファイル名（`input_stems`）を残し、`cycle-end` はその `input_stems` で同じ和集合を適用する。
- **必須の Fix:** `state` が `fix` で、`d1` がある（object）か `reason` が `H:` で始まる判断の ID。`N:`・`Hold:` は数えない。
- **回の識別（`review_key`）:** そのサイクルで採否に実際に使った確認済みの入力で回を識別する。`REVIEW_DIR/verified/<HEAD 先頭 12 文字>.json`（review-verify の確認済みの一覧、`kind: verified`・`mode: cycle`・`reviewed_head` がサイクルの HEAD）の `inputs[]` が指すレビューファイル（`review_file`）と候補一覧（`findings_file`、null なら無し）を `REVIEW_DIR` の中で解決し、「`review_file`・その内容の SHA-256・`findings_file`・その内容の SHA-256」の行を並べ替えて連結した文字列の SHA-256 である。今回受け付けたレビュアーだけでなく、採否で読んだ以前の成果も含まれる。成果の内容が同じなら、確認済みの一覧を作り直しても同じ回になる。HEAD は対象の照合に使い、回の識別には使わない。確認済みの一覧が無い・読めない・別の HEAD のもの、または入力のファイルが `REVIEW_DIR` の外・無い・通常ファイルでないときは、`tally` を終了コード 2 で拒否する（採否の前に一覧を作る review-fix-planning の 1. の手順をやり直す）。
- **1 回の単位:** 起動の `reviews` に同じ `review_key` の項目があれば、その項目を置き換える（同じ成果に対する判定のやり直し。run の作り直し・再開の後に同じ成果を再利用した判定も含む）。無ければ足す。作り直した run が同じ HEAD を新しくレビューし直し、別の成果を受け付けて採否を終えたときは、HEAD が同じでも別の回として数える。レビュアーの再試行はサイクルの中なので数えない。
- **連続の回数（`required_streak`）:** `reviews` の末尾から、必須の Fix が 1 件以上ある項目が続く数。必須の Fix の無い項目で 0 に戻る。採否の前に中断した回（`tally` を呼ばずに止まった回）は項目にならないので、数えず、連続を切りもしない。
- 有効なレビューの回数（`valid_reviews`）は `reviews` の件数である。予算上の消費（`cycles_consumed`）は、前の run までに始めたサイクルの合計（`cycles_carried`）とこの run のサイクル数の和で、既存のサイクルの上限・予算の数え方とは別に返すだけにする（`options.max_cycles` は変えない）。
- **`cycles_carried` の初期値:** 新しい起動は 0。`--continue-from` は `chain.cycles_carried`（前の run に `launch` が無い場合も同じ）。`--launch-from` は前の run の `cycles_consumed`（前の `cycles_carried` + 前の run のサイクル数）。前の run に `launch` が無い（この変更より前の run）ときは、新しい起動（`id` はこの run の `run_id`、`origin` は入口の値、`previous_run_id` は前の run）として始め、`cycles_carried` は `--continue-from` では `chain.cycles_carried`、`--launch-from` では前の run のサイクル数にして、`notes` にその旨を残す（0 にしない）。issue-to-pr では、連鎖の記録がすべて `launch` を持つときだけ、`loop-chain-status --current-run` の `cycles_used` と現在の run の `launch.cycles_consumed` が一致することを照合し、違えば `launch_mismatch` で拒否する。`launch` の無い記録を含む連鎖では、この一致は照合しない（古い run のサイクルを `launch` が知らないため）。

**`tally`（有効なレビューの登録と初回調査の判定）**

```text
loop.py tally --run <run_dir> --decisions <file>
```

- **登録する時点:** review-fix-planning の「3. 採否を決める」で全件の採否を決めた後、修正の方針の確定・実装（4.）の前に、司令塔が呼ぶ。計画中（`planning`）のサイクルだけが対象で、計画に進んだサイクルは、受け付けたレビュアーの成果か照合済みの再利用があることを意味する。`tally` の判定と、それが求める調査の処理を終えることを、4. へ進む条件にする。
- **入力:** `--decisions` は、3. で決めた判断を判断の記録の `decisions` と同じ形で入れた JSON の object（`{"decisions": [...]}`）で、司令塔が `ROUND_DIR/tally-decisions.json` に書く（下書きの判断の記録をそのまま渡してもよい。そのときは `reviewed_head`・`pr` も照合する）。各判断の `id`（空でない文字列）・`state`（`fix`・`hold`・`skip`・`resolved`・`unverified`）・`change`（`new`・`inherited`・`changed`）・`reason`（文字列）・`sources`（文字列の list）を検査する。採否をやり直したら同じファイルを書き直して `tally` をやり直す。`run_dir` は、review-fix-planning の 5. の 7 の条件 3 と同じ方法で確かめた、自分が進めている run である。pr-review-fix-loop から呼ばれていない単独の review-fix-planning では `tally` を呼ばない。`launch` の無い旧 run では `launch_missing` を返す（下記「状態を読めないとき」）。
- **出力:** 成功では `cycle`・`head`・`launch`（`cycles_consumed` を含む）と `investigation`（`action`・対象の `investigation`・`inv_dir`・`request_dir`）を返す。登録の後、起動の `investigations` を見て `investigation.action` を返す:

| 状態 | `action` | 司令塔がすること |
| --- | --- | --- |
| 初回調査が無い（無いか `cancelled` だけ）で、`required_streak` < 3 | `none` | そのまま 4. へ |
| 初回調査が無く、`required_streak` ≥ 3 | `start` | `pending` の初回調査（`kind: initial`、`role: initial`）を作って返す。手順のとおり調査を行う |
| `pending`（発火の条件が今も成り立つ） | `start` | `trigger` を末尾の回に合わせ直して返す。まだ起動していないので起動する。起動した試行がある `pending`（`relaunch` の後）は `trigger` を合わせ直さず、同じ依頼のまま返す |
| `pending` で試行が上限（2 回）に達した | `exhausted` | 起動し直さない。`launch_failed` の `result.json` を書いて `--mark ended` |
| `pending`（発火の条件が崩れた） | （取り消して判定し直す） | `cancelled` にした後の判定の `action` に従う |
| `launching` | `reconcile_launch` | 下の「起動の予約と確認」で `--mark launched` か `--mark reset` |
| `running`、または終端だが `stop_confirmed` が偽 | `confirm` | 起動し直さない。手順の §9 で停止と結果を確かめて `investigation --mark ended`（手順が起動し直しを求めるときだけ `--mark relaunch`） |
| 終端（停止確認済み）で、追加の調査の条件に当たらない | `none` | 4. へ（二重に起動しない） |
| 初回調査が `completed`（停止確認済み）で、その `trigger` の回より後の項目だけで `required_streak` が 3 以上、追加の調査が未実施 | `consider_additional` | 新しい種類の必須の Fix があるときだけ追加の調査を始める（下記「追加の調査」）。出力の `investigation`・`request_dir` は `null` で、追加の調査は `--mark additional` が作る |

**調査の状態（`investigation --mark`）**

調査の状態は次のとおり遷移する。

```text
pending ──--mark launching──> launching ──--mark launched──> running ──--mark ended──> completed | launch_failed | failed | timed_out
   ▲                                                          │
   └──────────────────--mark relaunch（停止を確かめた試行の起動し直し）──┘
   │                              │
   │                              └──--mark reset──> pending（この試行の処理が残っておらず、痕跡も結果も無いと確かめた）
   ├──--mark ended（launch_failed だけ）──> launch_failed（起動前に止めた）
   └──（tally・reset の照合で発火の条件が崩れた）──> cancelled（未起動のまま取り消す）
```

- **予約と発火の回の結び付け:** `pending` は、発火した回（`trigger`: `run_id`・`cycle`・`head`・`review_key`・`decisions_sha256`）に結び付ける。`tally`・`--mark reset` のたびに、今の `reviews` の末尾で `required_streak` ≥ 3 かを照合し、成り立てば `trigger` を末尾の回に合わせ直す（対象の HEAD もその回の HEAD、採否のハッシュも今の判定）。成り立たなければ（同じ成果の再判定で必須の Fix が無くなった、新しい回で連続が切れた）、未起動のまま `cancelled` にして理由を残し、今の列で判定し直す。`cancelled` は初回調査を起動したことに数えない。
- **準備した依頼と今の判定の照合:** `--mark launching` は、`trigger` の `review_key`・`decisions_sha256` が `reviews` の末尾の回と一致し、`request_dir/inputs.json` の `target.head_sha` が `trigger.head` と一致するときだけ受け付ける。`request_dir` は依頼（対象の HEAD・`review_key`・採否のハッシュ）ごとに決め、合わせ直しで依頼が変わった後に前の `request_dir` が既にあれば新しい `n` を返す。同じ回の採否をやり直して必須の Fix の内訳が変わったときは、今の採否で依頼を準備し直す（前の準備物は上書きしない）。HEAD と採否が変わらなければ、`run_id`・`cycle` が変わっても（作り直した run・同じ回の再判定）同じ依頼のまま再開できる。起動した試行がある `pending`（`relaunch` の後）は、`reviews` の末尾ではなく起動した試行の依頼と同じこと（`request.md` の SHA-256）を照合し、同じ依頼の起動し直しを受け付ける。
- **起動の予約と確認を分ける:** 司令塔は担当を起動する直前に `--mark launching --evidence "<照会先>"` で試行 k（`attempts` の通し番号）を予約する。照会先は、Claude Code では司令塔のセッション ID とその `subagents/` のディレクトリ、Pi ではこの試行の `WATCH_DIR` と `request.md` の完全パス。起動の証跡を得たら `--mark launched --evidence "<根拠>"` で `running` にする。`launching` が残ったまま再開したら（`reconcile_launch`）、起動し直す前に次のどちらかを確かめる。「送っていない」ことは記録の不在だけでは確かめられないので、判定するのは「この試行の処理が残っていないか」と「痕跡・結果が無いか」である。
  - **起動の痕跡がある（`--mark launched`）:** Claude Code では、予約した司令塔のセッションの `subagents/agent-*.jsonl` のうち、最初の `user` の本文が `request.md` の全文と一致し（手順 §2.2 の照合と同じ規則）、前の試行の `agentId` として記録したものでないものがある。Pi では、`WATCH_DIR/declaration.json` がある、または `WATCH_DIR/target.stdout.log` が空でない。以降は手順 §9 で停止と結果を確かめる（完了した応答が残っていれば、それを使い起動し直さない）。
  - **処理も痕跡も無い（`--mark reset`）:** Claude Code では、予約した司令塔のセッションがこのセッションであるか、終わっていることを確かめ（担当は司令塔のプロセスの中で動くため）、そのセッションの `subagents/` に上の一致するものが無い。Pi では、`--state-dir` がこの `WATCH_DIR` の `task_watch.py run` のプロセスも、標準入力（`/proc/<pid>/fd/0`）がこの `request.md` のプロセスも無く、`declaration.json` が無く、`target.stdout.log` が無いか空である。`reset` は試行を消さずに履歴に残し、`pending` に戻す。
  - **起動し直しの上限:** 1 つの調査の試行は 2 回まで（手順 §2 の「停止が確認できた場合に限り 1 回まで起動し直す」と同じ）。2 回目の試行で `reset` に当たったら起動し直さず、`launch_failed` の `result.json` を書いて `--mark ended` にする（`pending` から `ended` に進める例外と同じ扱い）。
  - **起動した試行からの起動し直し:** 手順 §2.2 の 5（モデルの不一致）・§2.3（Pi）のとおり、起動した試行の停止を確かめてから起動し直すときは、`--mark relaunch --evidence "<停止を確かめた事実と、起動し直す理由>"` で `running` から `pending` に戻す（試行は `outcome: launched` のまま残し、根拠を `relaunch_evidence` に足す）。試行が 2 回に達していれば拒否する（`launch_failed` の `result.json` を書いて `--mark ended`）。その後は同じ `request_dir` で `--mark launching` から続ける（Pi の `watch/` の移動は手順 §2.3 のとおり）。
  - どちらとも確かめられなければ（予約したセッションが生きているか分からない、プロセスの有無を確かめられないなど）、起動し直さず、修正にも進まない（最終停止の条件 3）。二重起動と、調査を飛ばした修正の両方を防ぐためである。起動側に試行の ID を渡す新しい仕組みは作らない（両ランタイムとも上の既存の記録とプロセスの確認で区別できるため）。
- **各 `--mark` の受け付け条件:** `--evidence`（`launching`・`launched`・`reset`・`relaunch`）と `--reason`（`additional`）は必須で、空や `<...>` の形を拒否する（既存の `require_fact`）。
  - `--mark launching`: 最新の調査が `pending` で、発火の条件と上の「準備した依頼と今の判定の照合」が成り立ち、`request_dir` に `request.md` と `inputs.json`（通常ファイル）があり、試行が 2 回未満のときだけ受け付け、試行（番号・照会先・`request.md` の SHA-256・時刻）を保存する。
  - `--mark launched`・`--mark reset`: `launching` のときだけ受け付け、根拠を試行に残す。`reset` の出力の `investigation` は、`pending` に戻した後の判定し直しの結果（`tally` の `investigation` と同じ形）。
  - `--mark relaunch`: `running` で試行が 2 回未満のときだけ受け付ける。
  - `--mark ended`: `request_dir/result.json` を読み、`schema_version: 1`・`kind: initial`・`target.head_sha` が調査の対象の HEAD と一致・`status` が 4 値のどれか・`agent.stop_confirmed` が真偽値であることを確かめて、状態を `status` の値にし、結果の要約を保存する。`status` が `completed` で停止確認済みなら `verdict.json` も読み、`schema_version: 1`・`decision`・`applies_to_head`（`head`・`value`）を確かめて裁定の要約を保存する。`running` から受け付ける。`pending` から直接 `ended` にできるのは `launch_failed` だけ（起動前に止めた場合、または 2 回目の試行の `reset` の後）。`launching` からは受け付けない（先に起動の痕跡を確かめる）。終端の記録は、前の記録の `stop_confirmed` が偽のときだけ記録し直せる。
  - `--mark additional`: 判定が `consider_additional` のときだけ受け付ける（下記「追加の調査」）。
  - 状態の順序の誤り（対象の状態の調査が無いなど）は終了コード 3（`state`）、それ以外の受け付け条件の失敗（依頼・発火の条件・試行の上限）は終了コード 2（`arguments`）で拒否する。
- **調査の依頼の置き場所:** `INV_DIR` は `<review_dir>/loop/investigations/<起動の ID>/`。依頼ごとの `<kind>-<n>/` は、まだ存在せず、どの調査の `request_dir` でもない最小の `n` を helper が決めて返す（`request_dir`）。`trigger` を別の回に合わせ直したとき、または `cancelled` の後に新しく予約したときに、前の `request_dir` が既にあれば、新しい `n` を返し、残った準備物を上書きしない。
- 調査の状態が `completed` 以外（起動不能・失敗・期限切れ）でも、停止と対象の保全を確かめたら、司令塔は既存の修正の手順（4.）へ戻る。調査の成功としては記録しない。停止を確かめられないときは修正に進まず止まる（最終停止の条件 3）。

**追加の調査**

- **条件:** 初回調査が `completed`（停止確認済み）で、その `trigger` の回より後の `reviews` の項目だけで必須の Fix を含む採否がまた 3 回続き（同じ HEAD を新しくレビューし直した回も、`trigger` より後の項目なら数える）、かつ最新の採否の必須の Fix に、初回調査の `defect_classes` のどれにも当たらない種類があると司令塔が確かめたとき。種類の判定は次の対応付けで行い、根拠（判断 ID・確認済みの一覧の ID・`defect_classes` の ID）を `--reason` に書く。判断の記録の判断 ID は、その `sources` の参照を、そのサイクルの確認済みの一覧（`verified/<HEAD12>.json`）の `findings[].sources` と照合して確認済みの一覧の ID（`V-<n>`）に対応付ける。初回調査の `findings_map` は（`cycle`・`head`・`finding`）で確認済みの一覧の ID を欠陥の種類に対応付けているので、同じ判断 ID が以前のサイクルで対応付いた種類も引き継ぐ。比べるのは、最新の外部のレビューの確認済みの一覧に解決できる必須の Fix だけで、`fix-check`・自己レビューの出典の Fix は比べない。既存の種類の新しい入力（新しい `V-<n>` で `findings_map` に無いもの）は、司令塔が初回調査の `defect_classes[].description`・`structural_cause` と照合して同じ種類に寄せ、その対応を `--reason` に残す。どの種類にも寄せられない必須の Fix があるときだけ「新しい種類」とする。初回調査が `launch_failed`・`failed`・`timed_out` だっただけでは追加しない（同じ入力・調査の失敗を理由に起動を重ねない）。
- **回数:** 1 つの起動で 1 回まで（初回と合わせて 2 回まで）。追加の調査も手順の `kind: initial` の依頼で、`request_dir` は同じ `INV_DIR` の次の `initial-<n>/` にし、`role: additional` で区別する（手順を変えずに `--mark ended` の `kind: initial` の検証と合わせる）。`investigation --mark additional --reason "<根拠>"` で `pending`（`role: additional`、`trigger` は最新の回）を作り、以降は初回と同じ `launching`・`launched`・`ended` で記録する。2 回目の追加は拒否する。`pending` の追加の調査も、初回と同じく発火の条件（初回の `trigger` より後の項目だけで 3 回続く）を照合し、崩れたら `cancelled` にする。
- **時間:** 手順の既定の期限（45 分）を使い、Issue 全体の能動時間・既存の期限に含める。予算を別枠にせず、リセットしない。

**`cycle-end` の照合と `--structural-fix`**

`outcome` が `fixes_pushed`・`no_fix_needed` のとき、次の順に行う。

1. 起動の最新の調査が `pending`・`launching`・`running` なら、修正の前に処理すべき調査が残っているので、何も書かずに終了コード 3（`state`、`cause: investigation_unresolved`）で拒否する。`next_operations` は「手順どおり調査を処理して `investigation --mark` で記録し、同じ `cycle-end`」と「起動できない理由があれば `launch_failed` の `result.json` を書いて `--mark ended`」。
2. 採用した判断の記録（投稿済みのコメント、または `--record-file`）の `decisions` から、上の「数える判断」の規則で必須の Fix を求める。このサイクルの `tally` の項目（`run_id`・`cycle` が一致する項目）があれば、その `input_stems` で数えて比べ、違えば記録の値に直して `corrected: true` を付ける（`source` は元の項目の値のまま。必須の Fix が同じなら項目を書き換えない）。このサイクルの項目が無ければ、確認済みの一覧から `review_key`・`input_stems` を `tally` と同じ方法で求めて登録する（`source: cycle_end`。同じ `review_key` の項目が既にあれば、必須の Fix が違うときだけその項目を `corrected: true` で直し、`source` は元の値のまま残す。必須の Fix が同じなら書き換えない）。項目も確認済みの一覧も無い `fixes_pushed` は、この起動で `tally` を一度でも使っていれば（`reviews` に `source: tally` の項目がある）、数えられないまま修正を完了させないため、何も書かずに終了コード 4（`launch_skipped`、`cause: launch`）で拒否する。`next_operations` は「review-verify で確認済みの一覧を作り直してから同じ `cycle-end`」と `finish --abort`。この起動で `tally` を一度も使っていない（旧手順の司令塔・既存のテストの形）ときは、照合の材料が無いので拒否せず、登録しない。
3. `fixes_pushed` で、2 で直した・足した結果で初めて初回調査の条件（`required_streak` ≥ 3）が成立し、初回調査がまだ無い（無いか `cancelled` だけ）なら、修正の前の判定を飛ばして push した異常である。何も書かずに終了コード 4（`launch_skipped`、`cause: launch`）で拒否し、`next_operations` は `finish --abort="external: 修正の前の初回調査の判定を通らずに push した（サイクル <n>）"` だけにする。通常のサイクルの完了や次の回への繰り越しにはしない。作り直した run では、次の有効なレビューで条件が続けば、その `tally` で初回調査を起動する。
4. 3 に当たらない補い・訂正（条件が成立しない、`no_fix_needed` など）は、そのまま記録して続ける。

- `stopped` は採否が決まったかを記録から区別できないので登録せず、`tally` の項目はそのまま残す。未処理の調査も拒否せずに次の run へ引き継ぐ（再開の後に上の「調査の状態」で処理する）。
- 3 の拒否は、上限・`cycle_limit` の判定を変えない（記録を書かずに拒否する既存の拒否と同じ扱い）。

**`--structural-fix`（構造修正の push の記録）:** 構造修正を push したサイクルの `cycle-end` に渡す。`fixes_pushed` の `cycle-end` にだけ渡せ、push の照合の後に照合する。次をすべて満たすときだけ受け付け、push した SHA（`sha`）と構造修正の commit の SHA（`commit`）を `launch.structural_pushes` に `{sha, commit, run_id, cycle, investigation: "<kind>-<n>", checks_file, checks_sha256}` で残す。

- `--structural-commit <SHA>`: 構造修正の commit の完全な SHA（小文字の 16 進数 40 桁）。`--structural-fix` と一緒のときだけ受け付け、省略したら `--pushed-sha` を使う。自己確認による追加 commit で push した HEAD が構造修正の commit と違うときに渡す。
- `outcome` が `fixes_pushed` で、push の照合（`--pushed-sha` と記録の `commit`、PR の HEAD）を通った。
- 構造修正の commit が、このサイクルのレビューした HEAD（`cycle.head`）より後で、push した SHA 以前にある。GitHub の compare で `cycle.head` → commit が `ahead`、commit → `--pushed-sha` が `ahead` か `identical` であることを照合し、違えば終了コード 2 で拒否する。
- 既存の確認表 `REVIEW_DIR/structural-checks/<構造修正の commit の完全な SHA>.md`（[decisions.md](../../review-fix-planning/references/decisions.md) の「構造修正の push の前の確認」が置く）が通常ファイルとしてあり、その本文に、構造修正の commit の完全な SHA と、起動のある調査の `result.json`・`verdict.json` の完全パス（`launch.investigations[].result.result_file`・`verdict.verdict_file`）がある。照合する調査は「最新の調査」ではなく、確認表が参照するこの調査である。確認表が複数の調査を参照する、どの調査も参照しないときは拒否する。照合できるのは `role: initial` の調査だけで、追加の調査（`role: additional`）は `--structural-fix` の根拠にしない（追加の調査の結果は修正の採否に使えるが、構造修正の push としては記録しない）。
- 確認表が参照する調査が `completed`（停止確認済み）で、裁定が `adopt`・`partially_adopt`。helper は差分から構造修正かを推測せず、確認表と調査の記録の対応だけを照合する。
- 条件を満たさなければ、何も書かずに終了コード 2 で拒否する。確認表の名前・中身を decisions.md の規則（ファイル名は構造修正の commit の完全な SHA、本文にその SHA と `result.json`・`verdict.json` の完全パス）と照合して直してから同じ `cycle-end` をやり直す。`--structural-fix` を外してよいのは、その push が構造修正でなかったときだけである。確認表を直せないときは外さずに止まって報告する。`launch` の無い旧 run では終了コード 3（`state`、`cause: launch_missing`）で拒否し、`next_operations` は `--structural-fix` を外して同じ `cycle-end` をやり直す案内を返す（構造修正の push は、この変更の後に始めた起動から記録する）。

**issue-to-pr の引き継ぎ（`loop-chain`・`loop-chain-status`）**

issue-to-pr の `run_record.py` は、`status --run` の `launch`（`id`・`previous_run_id`・`valid_reviews`・`required_streak`・`cycles_consumed`・調査の状態と対象の HEAD・裁定・構造修正の SHA）を連鎖の記録に写す。連鎖に記録があり、その記録が `launch` を持つときは、新しい記録の `launch.id` が連鎖の最初の `launch` を持つ記録と同じで、`launch.previous_run_id` が直前の記録の `run_id` であることを確かめ、違えば `launch_mismatch` で拒否する（連鎖は書き換えない）。`loop-chain-status --current-run <run_dir>` は、同じ照合を現在の run の `run.json` の `launch` で行い、さらに連鎖の記録がすべて `launch` を持つときは出力の `cycles_used` と現在の run の `launch.cycles_consumed` の一致を確かめる。出力に `launch` を足す。`launch` を持たない記録（この変更より前の loop.py）は照合しない（既存の連鎖をそのまま読む）。既存のキーは消さず、意味も変えない（`loop-chain-status` の出力は `cycles_used`・`max_cycles`・`budget`、`loop-chain` の出力は `cycles_used`・`max_cycles`・`budget`・`runs` など。`runs` は `loop-chain` の出力にだけある）。

**状態を読めないとき**

- `status --run` は `launch` に `cycles_consumed`（`cycles_carried` + この run のサイクル数）を足して返す。`launch` の無い旧 run は `null`。`tally`・`investigation` の出力も同じ `launch` を返す。
- `launch` の無い旧 run への `tally`・`investigation` は、終了コード 3（`state`、`cause: launch_missing`）で拒否し、`next_operations` に「調査の判定を使わずに既存の手順で計画を続ける」を返す。調査済みとも未調査とも決めつけない。
- `run.json` の `launch` の検証の失敗（`valid_reviews`・`required_streak` の食い違いなど）は、既存の `record_unreadable` として扱い、手で直さない（[.agents/recoverable-failures.md](../../../recoverable-failures.md)）。
- `result.json`・`verdict.json` が無い・形が違う・`result.json` の対象の HEAD が違うときは、終了コード 2 で拒否し、状態を変えない。
- 確認済みの一覧（`review_key` の元）を読めないときの `tally` の拒否は「回の数え方」のとおり。

### 3.3 サイクルの上限（`cycle_limit`）

起動全体のサイクル上限の元の指定と、構造修正の push による 1 回だけの延長の記録。`start` が作り、`cycle-end` が延長を更新する。run の作り直し（`--continue-from`・`--launch-from`）ではそのまま引き継ぐ。起動の記録（`launch`）には足さない。

**形（`CycleLimit`）**

| キー | 値 |
| --- | --- |
| `source` | `default`（`--max-cycles` を省略した起動）・`explicit`（明示した起動）・`unknown`（`cycle_limit` の無い旧 run から引き継いだ起動。延長しない） |
| `requested` | 元の指定（省略時は既定の 3） |
| `effective` | 起動全体の上限（`requested` + 延長分）。延長が無ければ `requested` と同じ |
| `extension` | 延長の記録（下記の `CycleExtension`）。延長は起動に 1 回だけで、未延長なら `null` |
| `declined` | 司令塔が最終停止の条件で延長を断った記録（`reason`・`run_id`・`cycle`・`recorded_at`）。無ければ `null`。`declined` のある起動は以後も延長しない |
| `last_decision` | 直近の `cycle-end` が決めた延長の判断の記録（`reason`・`run_id`・`cycle`・`recorded_at`）。延長したら `reason` は `null`。`status`・保存の途中からの再開はこの値を読み直し、呼び出し元（`loop-chain`・`loop-chain-status`）にもそのまま写す。保存の無い旧 run は `null` |

| `CycleExtension` のキー | 値 |
| --- | --- |
| `added`・`before`・`after` | 延長分（2）と適用の前後の上限 |
| `structural_sha`・`structural_commit` | push した SHA と構造修正の commit（`launch.structural_pushes` の照合済みの値） |
| `investigation`・`checks_file` | 確認表が参照する初回調査（`<kind>-<n>`）と確認表の完全パス |
| `fixes` | 構造修正で対応した必須の Fix と確認表の行の対応（`[{"id", "rows"}]`。`--extension-evidence` から写す） |
| `evidence_file`・`evidence_sha256` | `--extension-evidence` に渡したファイルの完全パスと内容の SHA-256（ファイルは写さない） |
| `verification_head` | push した SHA。登録の `verify` の記録で延長した場合も、必須チェックの成功で延長した場合も同じ |
| `required_checks` | 必須チェックの成功で延長したときだけ書く。成功を確かめた必須チェックの名前の一覧（登録の順）。この項目の無い記録は、登録の `verify` の記録による延長 |
| `pending` | 延長の時点で未完了の後段の確認と理由（`[{"check", "reason"}]`。`--extension-evidence` から写す） |
| `run_id`・`cycle`・`recorded_at` | 延長を記録した run・サイクル・時刻（UTC） |

**上限の判定**

`cycle_limit` と `launch` がある run では、`cycle-begin`・`cycle-end` の上限の判定を起動全体の値で行う。

- 起動全体の消費 = 引き継いだサイクル（`launch.cycles_carried`。`launch` が無ければ `chain.cycles_carried`、どちらも無ければ 0）+ この run のサイクル数。
- `cycle-begin` は、始めるサイクルの前の消費が `effective` 以上なら終了コード 3（`state`、`cause: limit`）で拒否する。理由に延長の有無と `effective` を含む。
- `cycle-end` は、`fixes_pushed` でこのサイクルまでの消費が `effective` 以上なら run を `ended_by: cycle_limit` で終える。
- `--continue-from`・`--launch-from` のどちらでも同じ式で、ループ自身が通算の上限を守る（呼び出し元の照合を挟まずに `status.next` から再開しても超えない）。
- `options.max_cycles` はこの run の上限（`effective - launch.cycles_carried`。`start` の 3 経路とも同じ式で、引き継いだ消費が上限に達していても 1 は保つ）として保存し、延長で `effective` と同じく 2 増やす。ループ自身の判定には使わないが、review-fix-planning の条件 3（この run の cycle < `options.max_cycles`）が読むので、起動全体の残り（`cycles_remaining`）と一致させる。
- `cycle_limit` か `launch` の無い旧 run は、今までどおり `options.max_cycles` で判定する。
- `status` の `cycles_remaining` は、`cycle_limit` と `launch` がある run では `effective - 起動全体の消費`。

**引き継ぎ（`--continue-from`・`--launch-from`）**

- 前の run の `cycle_limit`（`extension`・`declined`・`last_decision` を含む）をそのまま引き継ぐ。`source` と `requested` は起動の最初の run の値から変わらない。
- 前の run の `source` が `default`・`explicit` のときは、`--max-cycles` が元の指定（省略か同じ N）と一致しなければ終了コード 2 で拒否する。整数が同じでも、省略と明示の区別が違えば拒否する。
- `source: unknown` の起動と `cycle_limit` の無い旧 run は、今までどおり整数だけで比べ（省略は既定の 3）、`unknown` として引き継ぐ。旧 run は元の整数を `unknown` として記録する。
- 引き継いだ起動で延長済みなら、2 回目の構造修正の push でも延長しない。延長の可否は延長を記録した `cycle-end` だけで決め、`start` では延長しない（`start` は検証の実証や必須の Fix の対応を照合できないため）。
- `--continue-from` は、引き継ぐ消費（連鎖の合計と起動全体の消費の大きい方）が `effective` に達していれば `cause: limit` で拒否し、新しい run は作らない。`--launch-from` は始められるが、`cycle-begin` が起動全体の消費で拒否する。

**延長の条件（`cycle-end`）**

延長は `cycle-end` の照合の結果から決める。次をすべて満たすときだけ適用する。

1. `cycle_limit.source` が `default`（明示の上限・`unknown` では延長しない）。
2. `cycle_limit.extension` が `null`（同じ起動の 2 回目は延長しない）。
3. このサイクルの `cycle-end` に `--structural-fix` があり、3.2 節の照合（初回調査の `completed`・停止確認・裁定 `adopt`/`partially_adopt`、確認表の commit と調査の参照、push した SHA の PR での確認）を通って `launch.structural_pushes` に記録された。
4. **必須の Fix との対応:** `cycle-end` の `--extension-evidence <JSON>` の `fixes`（`[{"id": "<必須の Fix の ID>", "rows": ["<確認表の行の id>", ...]}]`、1 件以上）。各 `id` がこのサイクルの採否の記録の数える必須の Fix（`launch.reviews` の `required`）で、採用した判断の記録で `state: fix` であること。各 `rows` が 1 件以上で、どの行も確認表の本文の行 ID と一致すること。確認表は push の記録時と同じ内容（`checks_sha256` の一致）だけを使い、後から書き換えられた表は信用しない。行 ID は次の文法だけで集める（この文法以外の書き方は行 ID にならない）: フェンスのコードブロック（`` ``` `` か `~~~` で始まる行から閉じる行まで）とインデント（4 つ以上の空白かタブ）のコードブロックの行は読まない。残りの行のうち `|` を含む行を表の行とし、先頭の `|` を除いた最初の `|` までを先頭のセルとする（両端の `|` の無い表も同じ規則で読む）。先頭のセルの前後の空白と、全体を囲むバッククォート 1 組を除いた値が `row-<n>`（`row-` と 1 桁以上の数字）に完全一致するものだけを行 ID とする。見出し（`id` など）・区切り行・空のセル・ほかの値は数えない。行の実行結果の意味は helper は解釈せず、確認表の書式（[decisions.md](../../review-fix-planning/references/decisions.md)）どおり司令塔が記録したものを根拠にする。
5. **必要な検証:** 同じ `--extension-evidence` の `verification`（`{"head": "<SHA>", "commands": [{"argv": [...], "exit_code": 0, "log": "<ログのパス>"}]}`、形は今のまま）。`head` が push した SHA と一致し、`commands` の各記録がすべて終了コード 0 で各 `log` が通常ファイルであること（入れる記録は成功したものに限る）。そのうえで、PR のリポジトリの `projects.toml` の登録（`tools.workspace.parse_registry` で一覧全体を検証して読む。読めない・一覧が不正・登録が無ければ延長しない）によって次のどちらかを求める。
   - **`required_checks` の無い登録:** `commands` が 1 件以上で、少なくとも 1 件の `argv` が登録の `verify`（ワークスペースは `./scripts/ci/verify-devenv.sh`）の全体の実行と対応すること。空白だけの `verify` は登録の入口が無いものとして扱う。対応する `argv` は次の 3 つの形だけ（有限の許可リスト）: (a) シェルの演算子・展開（`&`・`|`・`;`・`<`・`>`・`(`・`)`・バッククォート・`$`・`*`・`?`・`[`・改行）と先頭の変数代入（`NAME=value`）の無い単一コマンドの `verify` で、`argv == shlex.split(verify)`（完全一致）。(a') 同じ単一コマンドの `verify` で、`argv == shlex.split(verify) + ["full"]`（末尾に `full` を 1 つだけ足した形。`full` は引数を省くと `full` になる登録の正式な検証）。(b) `argv` が `["bash", "-c", verify]` か `["sh", "-c", verify]`（`verify` の文字列と完全一致）。`static`・`quick` など工程を狭めるプロファイルやほかの引数の追加（2 つ以上）・コマンド列の `verify` への `full` の追加は受け付けない。`./scripts/ci/verify.sh static` のように工程を狭めるプロファイルの記録は延長の根拠にしない（理由 `verification_missing` を返す）。restore など一部の工程だけの `argv`・コマンド列を語に分けた `argv`・先頭の実行ファイルだけが同じ `argv` は対応しない。どちらの登録でも、`exit_code` は整数だけを受け付け、真偽値や文字列を 0 に変換して成功扱いにしない。`log` の相対パスは cwd ではなく根拠のファイルの位置で解決する。
   - **`required_checks` のある登録:** `commands` は空でよく、登録の `verify` の記録は求めない。`local_verify` があれば、`argv` が `["env", "-u", "BASH_ENV", "bash", "-c", "<local_verify>"]`（`tools.workspace.local_verify_argv`）と完全一致する成功記録を 1 件以上求める。`local_verify` が空白だけなら延長しない。ローカルの検査の後、ループ自身が `gh pr view <番号> --repo <PR のリポジトリ> --json headRefOid,statusCheckRollup` を読み、`tools.workspace.evaluate_required_checks`（finalize と同じ判定）の結果が `success` のときだけ延長する。必須チェックが一覧に無い・未完了・失敗・`SKIPPED`・`NEUTRAL`・形が不明、または `headRefOid` が push した SHA と違う場合は延長しない（理由 `verification_missing`）。`cycle-end` の中では待たない。`gh` の読み取りの失敗は終了コード 5（`github`）で `cycle-end` を止め、何も記録しないので、原因を直して同じ `cycle-end` をやり直す。

   任意の `pending`（`[{"check": "<名前>", "reason": "<理由>"}]`）で、後段の確認（sweep-and-scope の確認など）だけが未完了であることと理由を渡せる。`pending` は延長を妨げず、延長の記録に写す。必要な検証の欠落（`head` が違う、失敗がある、登録に応じて必要な `verify` の記録・必須チェックの成功・`local_verify` の記録が無い）は `pending` で代えられない。
6. **最終停止の条件を優先:** 司令塔が既存の最終停止の条件（利用者の明示の中止・編集の禁止・マージの禁止、実際の予算・期限の超過）に当たると確かめたときは、`cycle-end` に `--decline-extension "<理由>"` を渡す。push の事実と構造修正の記録は残し、延長はせず、理由を `declined` に残す。

条件を満たさないときは延長せず、`cycle-end` はエラーにしない（構造修正の push の記録は従来どおり）。理由は `cycle_limit.last_decision` に保存し、`status`・`cycle-end`・保存の途中からの再開の `cycle_limit.not_extended_reason` に出す（読み直しても理由が変わらない）。

| 値 | 意味 |
| --- | --- |
| `explicit` | 明示の上限の起動 |
| `unknown_source` | `source: unknown` の起動（`cycle_limit` の無い旧 run は要約自体が `null`） |
| `no_structural_push` | このサイクルに照合済みの構造修正の push が無い |
| `evidence_missing` | `--extension-evidence` が無い |
| `no_required_fix` | 条件 4 を満たさない（必須の Fix でない・`state: fix` でない・行の対応が無い・確認表が変わっている） |
| `verification_missing` | 条件 5 を満たさない |
| `declined` | `--decline-extension` を渡した、または既に断った記録がある |
| `already_extended` | 延長済みの起動の 2 回目の構造修正（`extended: true` のまま。保存した `last_decision` から `status`・保存の途中からの再開でも読み直す） |

`--extension-evidence`・`--decline-extension` の形の誤り（JSON として読めない・型が違う・`--decline-extension` が空や `<...>` の形）は終了コード 2 で拒否し、何も記録しない。

適用: `extension` に上記のキーを残し、`effective` と `options.max_cycles` を 2 増やす。延長の判断（見送りの理由。延長したら `null`）は `last_decision` に保存する。延長は最初の `run.json` の書き込みで確定するので、途中で止まっても延長だけが残る・二度付く状態にならない。延長の確定の後に最終停止の条件（中止・期限・予算）が生じても、延長は上限を上げるだけで続行を強制しない。`finish --abort`・呼び出し元の予算の判定は、未完了の保存を完了した後にそのまま効く。

**司令塔の手順（`--extension-evidence`・`--decline-extension`）**

- `--extension-evidence` を渡すのは、初回調査（`role: initial`）の裁定に基づく構造修正を push したサイクル（`--structural-fix` を付けるサイクル）で、既定の上限の起動のとき。組み立て方:
  - `fixes`: 構造修正で対応した必須の Fix の ID（このサイクルの採否で `state: fix` のもの）と、最終 HEAD で確かめた確認表（`structural-checks/<構造修正の commit>.md`）の行の id の対応。
  - `verification`: push した SHA で実行した検証の `argv`・終了コード・ログ。`required_checks` の無い登録では、少なくとも 1 件は登録の `verify` の全体の実行と対応するコマンドにする（条件 5 の照合。一部の工程だけでは延長しない）。`required_checks` のある登録では、`local_verify` があればその記録（`env -u BASH_ENV bash -c '<local_verify>'`）だけを入れればよく、無ければ `commands` を空にできる。このときは `cycle-end` の前に、push した SHA の必須チェックの完了を `monitoring-long-tasks` で待つ（`gh pr view <PR の番号> --repo <PR のリポジトリ> --json headRefOid,statusCheckRollup` を読み直す）。待たずに `cycle-end` すると延長しない。
  - `pending`: 後段の確認（sweep-and-scope の確認など）だけが未完了なら、その名前と理由。未完了とその理由は review-fix-planning の手順どおり確認表にも残す。
  - ファイルは `REVIEW_DIR/structural-checks/<構造修正の commit>.extension.json` に置く。
- `--decline-extension` は、利用者の明示の中止・編集の禁止・マージの禁止、実際の予算・期限の超過に当たると確かめたときに渡す。理由には改行・日本語を含めてよい（空や `<...>` の形は拒否する）。明示の上限や構造修正の無いサイクルでは、延長の候補でないため記録されない。
- 形の誤りの拒否（終了コード 2）は、根拠のファイル・理由を直して同じ `cycle-end` をやり直す。
- 後段の確認が未完了でも、条件 1〜6 を満たせば延長の対象になる。

**途中の中断（`pending_cycle_end`）**

`cycle-end` は照合をすべて終えた後、まず `run.json` を書く。このとき、終えたサイクルの記録の全体を `pending_cycle_end`（`cycle`・`record`）に入れ、延長・構造修正の push・`run.result` も同じ書き込みに入れる。続けて `cycle-<n>.json` を書き、最後に `pending_cycle_end` を外した `run.json` を書く。別のファイルは作らないので、`cycle-*.json` の件数（呼び出し元の数え方）は変わらない。

`pending_cycle_end` が残る run（保存の途中で止まった）は、`run.json` だけで結果が決まっている。次の操作は、所有の確認（`require_owner`）を通った後、最初に未完了の保存を完了する（`cycle-<n>.json` を `pending_cycle_end.record` で書き、`pending_cycle_end` を外した `run.json` を書く）。完了は冪等で、GitHub・push の照合はやり直さない。

- 完了してから続ける操作: `cycle-end`（完了して、元の `cycle-end` と同じ形の出力を返す）・`cycle-begin`・`finish`（`--abort` を含む）・`recover`（ロックを解放する前に完了する。完了できなければロックを解放せずに拒否する）。
- `status` は書き込まずに `pending_cycle_end`（`cycle`）を報告し、`next` を `cycle-end --run <run_dir>` にする。
- `start --continue-from`・`--launch-from` は、前の run に `pending_cycle_end` が残っていれば何も変えずに拒否し、前の run での完了を案内する（`next_command` は `finish --run <前の run>`。`finish` が未完了の保存を完了する）。終わった run に残っている場合は `finish`・`recover` が完了できなかった記録の不備なので、issue-to-pr はこの案内に従わず記録を保全して止まる。
- `pending_cycle_end.record` を読めない・サイクル番号が最後のサイクルの記録と合わないときは、推測で完了せず、記録を保全して拒否する（`record_unreadable`）。
- 呼び出し元（issue-to-pr の `run_record.py`）は、`pending_cycle_end` が残る run を `loop-chain` に記録せず（`pending_cycle_end` で拒否）、`loop-chain-status --current-run` は `pending_cycle_end` を返す。`cycles_used` は `cycle-1.json` から連番で存在する `cycle-<n>.json` の件数（`cycle-<n>.finalize.json` などは数えない）で、`cycle-begin` がサイクルの開始時に `cycle-<n>.json` を書くため、完了の前後で変わらない。完了するまで残るのは、ディスク上のそのサイクルの記録が `planning` のままで、終えた記録が `pending_cycle_end.record` にだけあること。

**状態の出力（`status`・`cycle-end` の `cycle_limit`）**

`cycle_limit` の無い旧 run では `null`。それ以外は次の要約を返す。既存のキー（`cycles_remaining` など）は消さない。

| キー | 値 |
| --- | --- |
| `source`・`requested`・`effective` | 保存した値 |
| `extended` | 延長したか（真偽値） |
| `extension`・`declined` | 保存した記録（無ければ `null`） |
| `before`・`after` | 延長の前後の上限（延長が無ければ両方 `effective`） |
| `consumed` | 起動全体の消費（上記の式） |
| `remaining` | `effective - consumed` |
| `not_extended_reason` | 延長しなかった理由（延長したら `null`）。`cycle-end` が保存した `last_decision.reason` を `already_extended` も含めてそのまま読み直す（保存の無い旧 run は `extension`・`declined`・`source` から推し量る）。`status`・`cycle-end`・保存の途中からの再開で同じ値になる |

`check-options` の出力にも `cycle_limit`（`source`・`requested`）が付き、issue-to-pr の決定記録に写せる（写す手順はこの変更では定義していない）。

**呼び出し元（`run_record.py`）への写し**

- 連鎖の記録の `max_cycles` は、`cycle_limit` がある run では `cycle_limit.effective`（起動全体の上限）、無ければ今までどおり `options.max_cycles`。
- `loop-chain-status` の `max_cycles` は、`--current-run` があれば今の run の同じ規則の値（連鎖の最後の記録の値ではない）、無ければ連鎖の末尾の記録の値。
- `cycle_limit` の出力は 1 つの関数だけが組み立てる。連鎖の記録・`loop-chain` の判定・`loop-chain-status`（`--current-run` の有無の両方）がこの関数を通る。`--current-run` があれば今の run の `run.json` の保存した値、無ければ連鎖の末尾の記録の値を全項目そのまま写す。保存の無い旧 run・旧記録は `null`（推し量らない）。
- `loop-chain` の判定は延長後の `max_cycles` と `ended_by` で行い、延長で上限に達していない run を `cycle_limit` で止めない。
- 写しは保存した `last_decision`（見送りの理由）をそのまま含む。呼び出し元は保存した理由を落とさずに読める。写しのモデル（`_LoopCycleLimit`）は `extra="forbid"` で、`loop.py` の `CycleLimit` の全項目（`source`・`requested`・`effective`・`extension`・`declined`・`last_decision`）を持つ。`loop.py` に項目を足して写しに足し忘れると、読み取りがエラーで止まる（黙って項目が落ちない）。

## 4. サイクル（`cycle-<n>.json`）

| キー | 値 |
| --- | --- |
| `cycle`・`head` | サイクルの番号（run の中で 1 から）と、対象の PR HEAD |
| `state` | `reviewing`・`planning`・`ended` |
| `prior_round` | `cycle-begin` の時点で PR にあった判断の記録の最大の `round`。`cycle-end` はこれより後の記録だけをこのサイクルの記録として受け付ける（前の run の同じ HEAD の記録を拾わない） |
| `review.mode` | `run`（レビュアーを起動した）・`reuse`（現在の HEAD の成果を使った。対象は `review.reused[]` の条件に合う成果だけで、1 件も無ければ `run`）。`base_merge` のある run の 1 サイクル目は必ず `run`（同じ HEAD の成果を再利用しない） |
| `review.reviewers[]` | `requested_agent`・`actual_agent`、runner の state、`verdict`（`accepted`・`rejected`）と `reason`、runner が観測した `identity`、payload の `reviewer`・`timing`、成果 2 件のパスと SHA-256、`active_findings`、pr-review の `cleanup`・`warnings`・`retained_paths`。却下したときは `rejected_stage`（`runner`: 停止未確認・runner の失敗、`payload`: payload の形・pr-review の失敗、`binding`: request・担当・PR の不一致、`head`: レビューした HEAD の不一致、`artifacts`: 成果 2 件の欠落・不整合・固定した版の照合失敗など）と、その試行の `request.json` の写しの `request_file`・`request_sha256`（写せないときは null）。`problems` は検査で集めた問題の全件（各要素は `stage`・`field`・`message`・`pinned`）、`preserved` は却下時に見つかった保全した成果の絶対パスの一覧。項目の無い旧記録ではどちらも空として読む。`identity_rejected` は agy の必須照合・固定した版の照合などの失敗で、他の成功レビューがあっても計画に進まず、再実行もしないことを示す。`supplemented` は補って受け付けたときだけ記録する。`fields[]`（`field`・`original_present`・`original`・`value`・`evidence`）、実行記録の絶対パス `run_record` と `run_record_sha256`、`request_sha256`、成果 2 件のパス `review_file`・`findings_file` と `review_sha256`・`findings_sha256`、`recheck: passed` を含む。`original` は元の値（キーが無ければ null）、`original_present` は元のキーの有無、`value` は補った値、`evidence` は根拠の名前の一覧。`status` を補ったときは従来の `supplemented.status`（`value: success`・`run_record`・`run_record_sha256`）も残す。補って受け付けなければ `supplemented` は null。補った欄と実行記録のファイル名を `warnings` に 1 件追加する。失敗した担当がいるレビュアーには `diagnostic_file`・`diagnostic_sha256` と、保存できなかった理由の `diagnostic_error`（4.1 節） |
| `review.repair` | 起動前の設定不足の修復を提案したときだけ。`state`（`pending`・`done`。`done` は次の段（再実行の対象、または `cycle.state = "planning"`）と同じ保存で書く。計画へ進む前の照合で止まったときは、全対象を処理済みでも `pending` が残る。4.2 節）と `targets[]`（`agent`・`request_id`・`diagnostic_file`（元の失敗の診断）・`preflight`（診断の `launcher_preflight`）・`state`（`pending`・`succeeded`・`failed`）・`next_action`・`probes[]`（`<launcher> --version` の `exit_code`・`cause`））。4.2 節 |
| `review.rerun` | 再実行したときだけ。`agents`（起動し直した実担当）、`replaced`（置き換えた 1 回目の `reviewers[]` の記録。修復で再実行した担当の元の記録も入る）、`repaired`（修復で再実行に載せた担当）、再実行の `output_dir`・`started_at`・`ended_at`・`seconds`・`batch`・`after_run`・`after_run_retained`・`after_run_retired`・`declared_retained`・`cleanup`。保持・退役の 3 欄は `review` と同じ形式（下記）。`review.reviewers` は再実行の結果で置き換えた後の記録 |
| `review.reused[]` | 再利用した成果 2 件のパスと SHA-256、`model`・`runtime`・`reviewed_head`・`active_findings`。対象は、成果の `reviewer.provenance` の `role` が `inspect` で、`agent_id` が実効 inspect（`assignments` の `review.inspect` の `agents`・`fallback`）にあるものだけ。司令塔の自己レビューなど条件に合わない同じ HEAD の成果は再利用しない（残った成果を計画の入力として読むのは変わらない） |
| `review.unverified_saved` | 固定した run で `cycle-begin` の時点に未照合だった成果の対。`agents`（担当の配列）、`review_file`・`review_sha256`、`findings_file`・`findings_sha256`（候補一覧が無ければともに null）、`reason` を残す。項目の無い旧記録では空として読む。`cycle-begin` 時点の写しであり、成果が置き換わっても更新しない。置き換わらずに却下されたかは `review.reviewers[]` の `problems`（`field: unverified_saved`）と `identity_rejected` で確認する |
| `review.batch` | runner の run ID・state・assignments・`result_file`（写し）・`outside_changes`（識別した対象以外の監査できない登録）・`unprotected_changes`（対象とそれ以外の checkout の変化・回収と対象自身の監査の失敗。多くはほかのセッションの worktree。古い記録には無い） |
| `review.output_dir`・`comments_file`・`started_at`・`ended_at`・`seconds`・`cleanup` | レビューの実行と回収 |
| `review.after_run_retained` | 停止確認済みの後処理の stdout から読み取った保持の一覧。今回の `result.json` を `result_file` に示し、`retained` が配列の JSON を読む。各項目は `path`（`session_dir`、なければ `run_record`、どちらもなければ stdout のパス）・`reason`・`state_file`・`run_record`（後者 2 欄は報告が無ければ null）・`attempt`（最初の後処理は 0、やり直しは 1）・`index`（後処理のインデックス）・`unreadable`。既定の後処理の出力から保持情報を読めなかった場合は、stdout のパスと確認できなかった理由を `unreadable: true` で残す |
| `review.after_run_retired` | 同じ stdout の `retired` に後処理が報告した、退役済みの `session_dir` の一覧 |
| `review.declared_retained` | 停止確認済みの試行の payload の `retained_paths` にあるパスの一覧。各項目は `path`・`agent`（試行の担当）・`key`（object のキー。配列なら null）。ファイルのパスではない `pr_ref` は除く。試行の成否によらず、後処理が失敗した場合にも記録する |
| `planning` | `round`・`comment_id`・`posted`、`outcome`・`commit`・`stop_reason`・`merged`、判断の件数（`state` 別・`change` 別）、`planning_file`・`verified_file` とその SHA-256、`finalize`（結果の内容・`result_file`・`round_dir`）、`role_runs[]`（`run_roles.py` の出力ごとの実際の担当・状態と、試行の観測・有限の診断、保護対象の変化。4.3 節）、`ended_at` |
| `planning.pushed_sha` | `fixes_pushed` のときに必須の `cycle-end --pushed-sha <SHA>` で渡し、記録の `commit` と一致した、この依頼で push して読み戻した完全な SHA。無ければ項目を保存しない |
| `planning.foreign_head` | `fixes_pushed` の記録の `commit` より先に進んだ PR の HEAD。ほかの push を `planning.commit` に混ぜない。該当しなければ項目を保存しない |

`cycle-end` は、`planning_file`（`verified/<HEAD 先頭 12 文字>.planning.json`）が通常ファイルとしてあるとき、ハッシュを固定する前に、このサイクルの判断の記録（投稿済みの状況コメント、または `--record-file`）と照合する。確かめるのは、JSON の object で `kind` が `planning` であること、`pr`・`reviewed_head` がこのサイクルと同じであること、`comment_id` が採用した状況コメントの ID と同じであること（投稿済みのサイクルだけ）、`outcome` が判断の記録の `outcome` と同じであること、判断の記録に判断が 1 件以上あれば `schema` が `review-findings/v2` で `activities` に `decide` が 1 件以上あること。合わなければ何も保存せず、`planning_incomplete` で止まる。`cycle-end` は planning.json を書き換えない。planning.json が無いサイクルは照合せず、今までどおりパスとハッシュを null で記録する。finalize の停止でサイクルの `outcome` が `stopped` になっても、planning.json の `outcome` は判断の記録と同じ `no_fix_needed` のままでよい（停止はサイクルの記録の `outcome`・`stop_reason` に残る）。

`cycle-end` の成功出力の `foreign_head` は、`planning.foreign_head` の SHA（該当しなければ `null`）。SHA があるとき、サイクルの `outcome` は `fixes_pushed` のままだが、run は `stopped`（`ended_by: outcome`）になり、`next` は `finish`。finalize が `blocked_by: base_conflict` で停止したときは `outcome: stopped`、`next` は `finish` で、`follow_up: base_conflict` を返す。それ以外では `follow_up` は出力しない。

`after_run_retained`・`after_run_retired`・`declared_retained` の無い旧記録は、`review` と `review.rerun` のどちらでも、それぞれ空の配列として読む。

`review`（停止時はエラー出力の `details`）は対象サイクルの、`finish`・`recover` は run 全体の記録から `retained_details` を作る。各項目は `path`・`reason`・`source`・`cycle` を持ち、後処理の報告にあれば `state_file`・`run_record` も含む。`source: after_run` は後処理の保持報告または出力を読めなかった記録、`source: reviewer` は後処理で保持・回収を確認していないレビュアーの申告を表す。同じサイクルで後処理が退役を報告したセッションとその配下のパスは一覧に出さない。後処理で保持を確認できたパスとその配下は、レビュアーの申告として重ねて載せない。`retained` にもこれらのパスが文字列で入るが、loop の回収対象（`run.json` の `resources`）には登録しない。`finish`・`recover` は、停止を確認した runner 出力を回収する前に、保存済みの結果から保持情報を補う。後処理の結果が未記録、または停止未確認として記録済みの場合、`recover` は操作者が停止を確認してから同じ出力先の stdout ログを保全し、回収前に保持情報を補う。

**payload の欄を補う条件（`review.reviewers[]`）**

対象は runner の結果と最後の試行がともに `success`、最後の試行の終了コードが 0、全試行の停止を確認済みの場合の、最後の試行の JSON object の payload である。欄に欠けや写し違いがなく成果の検査も通るなら、補いのための実行記録は要求しない。

補うときは、次をすべて満たす実行記録と成果 2 件を根拠にする。

1. レビューディレクトリの `runs/*.json` のうち、pr-review の実行記録として読める通常ファイルで、`reviewer.provenance` の binding（`run_id`・`request_id`・`agent_id`・`role`）が試行の `request.json` と一致するものがちょうど 1 件ある。
2. 実行記録の `status` が `success` で、PR・`pr_head`・`reviewed_head` が対象と一致する。
3. 実行記録の `outputs` が、レビューディレクトリ直下の本文と `findings/` 直下の候補一覧を指す。どちらも通常ファイル（シンボリックリンクではない）で、SHA-256 が `outputs` と一致する。
4. 実行記録の `inputs.request.sha256` が試行の `request.json` のバイト列の SHA-256 と一致する。`--request` を受けた helper は起動時に `request.work_dir` と作業ディレクトリの一致を確かめる。
5. payload に `run_record` のキーがあれば、その値は照合した実行記録を指す。

| 補う欄 | 根拠の組に加えて確かめることと、補う値 |
| --- | --- |
| `status` | キーが無く、`cleanup: success` で `reason` が無いか null なら `success` を補う。キーがある場合は null でも補わない |
| `run_id`・`request_id`・`agent_id`・`role` | `request.json` の `agent_id` が実際の担当と一致し、成果の帰属も依頼と一致するなら、`request.json` の値を写す |
| `repository`・`pr_number` | 実行記録と候補一覧の PR が対象と一致するなら、対象のリポジトリと PR 番号を写す |
| `pr_head`・`reviewed_head` | 実行記録と候補一覧の `reviewed_head`、本文の最後の Review history が期待する HEAD と一致するなら、期待値を写す |
| `review_tools` | 固定した run だけで照合する。`review_tools` が無いか object でない場合は補う。object の場合は、`commit` が文字列でないか、試行の checkout で `tool_commit` に一意に解決する短い SHA（7 桁以上）なら `tool_commit` を使い、`worktree` が空か文字列でなければ試行の `work_dir` を使う。どちらもキーが無い場合を含み、試行の checkout と主スキルの照合が通ることが条件。同じ作業場所に解決する `worktree` の表記と余分なキーは残す |
| `review_file`・`findings_file` | 欠け、置き場所・名前の不備、別のファイルを指すなどの写し違いは、実行記録の `outputs` が指し、内容の検査を通った成果の絶対パスで補う |
| `active_findings` | 候補一覧の `findings` の件数が実行記録の `outputs.active_findings` と一致するときだけ、その件数を写す |

`status` に明記された失敗、`status` が無いときの失敗の報告（`cleanup` が `success` でない、または `reason` が null でない）、別の版を指すか照合できない `review_tools.commit`、別の場所を指すか解決できない `review_tools.worktree`、照合した実行記録を指さない `run_record` は上書きしない。根拠の組がそろわない欄も補わない。候補一覧の `kind`・PR・HEAD、本文の Review history、形式と対の整合性、候補一覧の `reviewer.review_file`・`reviewer.provenance`（依頼との binding と実際の担当を含む）、固定した版の主スキルのパス・SHA-256 と `provenance.skills` は成果そのものを検査し、食い違いを補いで隠さない。指摘・結論・件数・作業報告を新たに作らない。

検査は最初の問題で打ち切らず、必要な入力が得られない検査だけを省く。補った写しを再検査し、すべて通ったときだけ補いを確定する。agy の必須照合（init 観測と成果の帰属を含む）には、元の payload に `status` の補いだけを反映し、ほかの欄の補いで照合を通さない。元の payload、保存済みの成果、runner の結果ファイルは書き換えない。payload の原文は runner の結果の写しである `review.batch.result_file`（再実行分は `review.rerun.batch.result_file`）に残る。`supplemented.fields[]` の `original` も改行・日本語を含む元の値をそのまま残す。`review` の出力や停止時の `details` のレビュアー情報では、補った欄の名前を `supplemented_fields` で読める。

`problems` の `pinned: true` は、次の固定した版の照合の失敗を示す。固定していない run では `review_tools` と主スキルの照合は行わない。

- `review_tools` の欠け・写し違いを補えない、または `review_tools.commit`・`review_tools.worktree` が固定した版・作業場所と食い違う。
- `attempt.work_dir` を解決できない、またはその checkout の HEAD・追跡差分の照合が通らない。
- `candidates.skill`（主スキルのパス・固定した版の blob の SHA-256）が一致しない、または `candidates.provenance.skills` に固定した版の主スキルがない。
- `unverified_saved`：今回の依頼先または実際の担当の、前の run の未照合の成果が置き換わっていない。記録した本文・候補一覧のどちらかが同じ SHA-256 のまま残っていれば、そのパスを `preserved` に残す。

`pinned: true` の問題があれば `identity_rejected` になる。固定した run では、成功が確認できない停止済みの試行が残した成果の照合も従来どおり行う（runner が `success`・終了コード 0 でも payload の `status` が `success` でない場合を含む）。`supplement_payload` の検査を通った対だけを、その試行の検出分から除く。先行試行の検出分は同じパスでも除かない。未照合の成果が残れば `rejected_stage: artifacts` の `identity_rejected` で止まる。この検出による停止が無く、`supplement_payload` が問題を返した場合は、最初の問題の `stage` が `rejected_stage`、その `message` が `reason` になり、複数あるときは `reason` に「ほか N 件」を付ける。

レビュー・確認・判断の中身は写さない。参考データ（`.agents/review-findings.md` の識別情報・時間）は、パスで参照する成果の側にある。

再実行の対象は、runner は成功（停止確認済み・終了コード 0）したのに loop が受け付けなかったレビュアー（`rejected_stage` が `runner` 以外）と、起動前の設定不足を `repair` で修復できたレビュアー（`rejected_stage` が `runner`。4.2 節）だけで、1 サイクルに 1 回まで（両方があれば同じ再実行の batch に入る）。1 回目の runner の結果に、別の担当でも停止を確かめられない試行があれば再実行しない（資源を残し、`finish` と `recover` の停止確認の経路に返す）。最初の `review` はサイクルを `reviewing` のまま `review.rerun` を保存し、`next` に `review` を返す。2 回目の `review` は PR の HEAD を確かめてから、その実担当だけを fallback 無し・同じ role の期限で起動し、同じ検査を行う。却下した試行の `request.json` は runner の仕様で環境の値を含まない（`tools/agent_runner/interfaces.rst`）。停止を確かめられない試行の `request.json` は読まない。秘密が残りうる stdout・stderr は写さない。

受け付けたレビュアーがいる batch（初回・再実行）の後、計画へ進む前の保存済み agy 成果の照合に失敗すると、`review` はサイクルを `reviewing`（batch・reviewers を記録したまま）で保存し、終了コード 4（stage `review`、`next` は `finish --abort`）を返す。この状態の `status --run` の `next` は `review`。再開した `review` はレビュアーを起動し直さず、保存済みの runner の結果で全試行の停止を確かめ（受け付けたレビュアーの有無によらない）、照合をやり直す。照合が通らなければ同じ終了コード 4 を返して記録を変えない。照合が通った後、PR が open でサイクルと同じ HEAD であることを確かめ、違えば終了コード 4（`pr_not_open`・`head_moved`。`next` は `finish --abort`）を返して記録を変えない。どちらも通れば、受け付けたレビュアーで計画へ進む（`next` は `cycle-end`）。停止を確かめられない（結果を読めない・停止未確認）ときは、計画へ進まず run を `held` にして終了コード 7（`next` は `recover`）を返す。`identity_rejected` のレビュアーがいるサイクル（受け付けたレビュアーの有無、再実行の有無によらない）の `status --run` の `next` も `review`。再開した `review` はレビュアーを起動せず、記録を変えずに、最初の停止と同じ終了コード 4（`next` は照合の失敗の理由の `finish --abort`）を返す。受け付けたレビュアーがおらず `identity_rejected` も無い（全員の失敗）サイクルの `next` は、全員の失敗の理由の `finish --abort`（再開した `review` は終了コード 6）。

### 4.1 失敗した担当の診断（`cycle-<n>/diagnostics/<request_id>.json`）

`review` は、結果の検査後、runner の出力を回収する前に診断を保存する。対象は却下したレビュアーと、success 以外の試行があるレビュアー（fallback 成功も含む）。`Result.request_id` ごとに 1 ファイルで、すべての試行を起動順に含む。再実行は異なる request ID の診断を保存し、`review.rerun.replaced[]` は 1 回目の診断を参照する。`finish`・`recover` は新しく診断を生成しない。

生ログ・モデル本文・秘密値・自由形式の例外メッセージは診断に残さない。値は分類名・列挙値・数値・識別子だけである。

| キー | 値 |
| --- | --- |
| `schema`・`kind` | `"pr-review-fix-loop/v1"`・`"diagnostic"` |
| `request_id`・`role`・`requested_agent`・`actual_agent` | runner の `Result` の値 |
| `verdict`・`stage` | loop の判定（`accepted`・`rejected`）と却下の段階（`rejected_stage`。受け付けた場合は null） |
| `state` | runner の `Result.state` |
| `attempts[]` | `agent_id`・`state`・`reported_state`・`exit_code`・`stop_confirmed`・`elapsed_seconds`・`cause`・`unavailable`・`preparation_diagnostic`・`launcher_preflight` |

`reported_state` は adapter/runner が状態を上書きする前に観測した値（`tools/agent_runner/interfaces.rst`）。未観測は null とし、設定などから補わない。参考記録であり、採否・fallback・再試行は変えない。

`preparation_diagnostic` は、`attempt-<n>` ディレクトリ作成（`stage: "attempt_directory"`）または `prepare_worktree`（`stage: "worktree"`）の準備境界で失敗したときだけ付く有限分類（`{"stage", "reason"}`）で、正常準備後の CLI 失敗・旧記録では null とする。`reason` は `destination_exists`・`destination_invalid`・`already_registered`・`lock_held`・`permission_denied`・`revision_invalid`・`launch_failed`・`registration_unreadable`・`unknown` のいずれかで、パス・生 stderr・秘密値は保存しない。`registration_unreadable` は、git がほかの登録の管理ファイル（`commondir`・`locked`）を読めずに終わった形で、runner が上限まで再試行しても通らなかった（ほかの git の書き込み・削除の途中でも、管理ファイルの破損でも起きる）。停止未確認・出力外・symlink・特殊ファイル・読取不能の `worktree.stderr.log` や、未知・複数解釈のメッセージは推測せず `unknown` とする。`preparation_diagnostic` がある試行は `cause: "preparation"` とし、モデル用の `CAUSE_PATTERNS` は照合しない。不正な値の診断インスタンスは落とし、採否・state・回収条件を変えない。

各ログは、停止確認済みで `sensitive_paths`（配下も含む）の外にあり、同じ batch の出力内にある通常ファイルだけを読む。パスの途中にも symlink を許さず、FIFO などの特殊ファイル・出力外・別 run のログは読まない。読み取りは末尾 64 MiB までとし、読み始めが行の途中なら、切れた最初の行は本文の断片と区別できないので分類に使わない（行境界から始まる最初の行は完全な行として使う）。

分類には、観測できた終端失敗だけを使う。成功した試行に失敗原因は付けない。stdout の失敗イベントは最後のものを使い、再試行の開始・成功や正常な最終応答で過去の失敗を捨てる。JSON 行全体や `result`・`content` は照合せず、`error` イベントの `message` / `error.message`、codex の `turn.failed.error.message`、pi の `errorMessage`・再試行終了の `finalError` など、本文と区別できるフィールドだけを使う。失敗の報告があってもエラーの文を区別できなければ `unknown` とする。構造化された終端失敗があるときは stderr と混ぜない。stderr は終端の構造化エラー・再試行の記録・正常な応答で捨てた過去の失敗が無いときだけ使い、再試行前後を分離できない場合は推測しない。過去の失敗の無い正常な応答だけでは、stderr の利用も `response_extraction` の推測も妨げない。stdout を読むのは JSON event stream の `claude-code`・`codex`・`cursor`・`pi` だけで、Devin・runtime 未確認の stdout はモデル本文と区別できないため読まない。モデル本文・ツールの出力・プロンプトは分類に使わない。pi は最後の assistant メッセージの `stopReason` が `error` のときだけ、その `errorMessage` を使う（大きな `agent_end.messages` の履歴も対象）。再試行の通知は原因にせず、回復済みの pi の失敗メッセージも使わない。再試行を使い切った通知（`success: false`）は `finalError` で分類する。HTTP の状態コードは `HTTP`・`status`・`error code` などに続くときだけ数える。

既知のパターンを次の順で照合し、最初の分類を採る。照合した文字列は保存しない。

| `cause` | 意味 |
| --- | --- |
| `preparation` | `preparation_diagnostic` が記録された準備境界の失敗（`attempt_directory`・`worktree`）。モデル用パターンは照合しない |
| `launcher_setup` | Pi のランチャーが Pi を起動する前の確認で止まった設定不足（tier 設定・拡張・`models.json`・共通ヘルパ）。下の `launcher_preflight` の条件に当たる試行だけ。資格情報不足は `authentication` |
| `authentication` | 認証の失敗（資格情報が無い・無効・期限切れ） |
| `approval` | 承認待ち・承認の拒否 |
| `rate_limit` | 利用上限・残高不足 |
| `sandbox` | 隔離環境（bubblewrap）の失敗 |
| `timeout` | 提供元・通信の期限切れ（runner の期限切れは `state: timed_out`） |
| `connection` | 提供元への接続の失敗、一時的な障害（5xx・過負荷） |
| `runtime_error` | CLI 自身の例外・異常終了 |
| `response_extraction` | ログの照合がどれにも当たらず、両ログを丸ごと観測でき、停止確認済み・終了コード 0 で、終端失敗の報告が無いのに結果を得られなかった（`response_failed`・`missing_result`・`invalid_result`）。`reported_state` が `success` でなく、`sensitive_paths` が無いことも必要 |
| `review_tool_changed` | 失敗 payload の `reason_code` が `review_tool_changed`、または旧 helper が SKILL.md の不一致で止めた既知の reason。固定したレビュー用 checkout の版が prepare の後に変わった失敗。ログの見かけの文言では上書きしない |
| `unknown` | どれにも当たらない。未観測の情報を状態から推測しない |

`launcher_preflight` は、Pi のランチャーの起動前確認の失敗だけに付く有限の分類（`{"launcher", "kind", "repair", "setup_script", "missing_env", "next_action"}`）で、それ以外は null。対象は、担当の runtime が `pi` で `command[0]` の basename（launcher）が `pi` 以外、停止確認済み・終了コード 0 以外・準備境界の診断なし、stdout・stderr を丸ごと観測でき、stdout が空白だけ（Pi が起動していない）で、stderr の最初の空でない行が `[<launcher>] ` で始まる試行だけである。stdout にイベントがあれば、本文や stderr に `[piodg]` などがあっても対象にしない。

- `kind: "credential"`（`cause: authentication`）: stderr に環境変数の名前（`_API_KEY`・`_TOKEN`・`_KEY` で終わる）と資格情報不足の句がある、または共通ヘルパが `の資格情報がありません` と明示している。先に判定し、設定の修復は割り当てない。名前が担当の転送（設定の `env` と run の `env_overrides`）に無ければ `repair: "forward_env"`、あれば `repair: null`・`next_action: "provide_credential"`。名前が無ければ `missing_env: null`・`repair: null`・`next_action: "provide_credential"`。`missing_env` は名前だけで、値は読まない
- `kind: "setup"`（`cause: launcher_setup`）: stderr の中の既知の不足を述べる文言で `repair` を決める（`setup_pi_superagents`・`install_opendesign_go_reasoning`・`setup_provider` と `setup_script`・`refresh_pi_models`（Pi の組み込みの provider のモデルが保存済みのカタログにも無い不足。`next_action` は `refresh_pi_models`））。`setup_script` は `setup_pi_<provider>.zsh`（`setup_pi_superagents.zsh`・`setup_pi_provider.zsh` を除く）か、ランチャーが `pidid` のときの `setup_pi.zsh`（DeepInfra の設定）である。`setup_pi.zsh` はランチャーとの組でだけ許し、ほかのランチャーが同じ案内を出しても `setup_provider` にしない。`zsh scripts/...` のような案内の行だけでは決めない。共通ヘルパの tier の確認の出力（最初の空でない行が `[<launcher>] ERROR: pi-superagents の子 Pi が tier のモデルを使えません。`）は、固定形式の行だけを根拠に次の順で決める。(1) tier guard の不足の見出しの行（`[<launcher>] ERROR: pi-superagents の子 Pi で tier のモデルを確かめる拡張を、tier 設定が読み込みません。` を行全体で照合）は `setup_pi_superagents`。(2) 修復の記録の行（`    setup スクリプト: zsh scripts/<スクリプト>`。`\n` で区切った行全体の照合で、出てきた順に、上の許可と `tool_root` 配下の実在（symlink でない通常ファイル）の確認を満たす最初のスクリプト）は `setup_provider` と `setup_script`。(3) どちらでも決まらなければ、取り直せるカタログの不足を `refresh_pi_models` にする。stderr のほかの場所（tier の model の文字列など）にある `zsh scripts/...` は `setup_script` にしない。見出しが一致しない出力（個別ランチャー）は今までどおり文言の規則で決める。当たらなければ `repair: null` で、`next_action` は `install_bwrap`・`update_pi`・`inspect_launcher` のどれか

`unavailable` は取得できなかった情報（キーは `stdout`・`stderr`・`exit_code`・`reported_state`）と、その理由である。

| 理由 | 意味 |
| --- | --- |
| `not_recorded` | ログのパスが記録されていない |
| `not_stopped` | 停止未確認なので読まない |
| `sensitive` | `sensitive_paths` の配下なので読まない |
| `outside_output` | 同じ batch の出力外なので読まない |
| `missing`・`not_regular_file`・`unreadable` | 不在・symlink/特殊ファイル・読み取り不能 |
| `partial` | 末尾だけを読んだ。読めた完全な行は分類に使うが、`response_extraction` の推測には使わない |
| `not_observed` | `exit_code`・`reported_state` が null、またはモデル本文などの stdout を読んでいない |

診断のパスと SHA-256 は `review.reviewers[]` の `diagnostic_file`・`diagnostic_sha256` で参照する。成功出力の `accepted`・`rejected` と終了コード 6 の `rejected` には `diagnostic_file`・`diagnostic_error` を返す。保存不能なら参照とハッシュは null、`diagnostic_error` は errno の名前か例外の型の名前だけを含む理由とする。

診断を保存できなかった場合のほか、その回（1 回目または再実行）の保存済み診断に成功していない試行（`state != "success"`）の `cause: unknown` がある場合や、診断を読み直せない場合も、その回のログを含む出力を `resources` の `retained` として元の場所に残す。採否や再試行は変えず、停止済みの所有 worktree の登録だけを安全条件に従って外す。通常の成功出力には残したパスも `retained` に入る。

### 4.2 起動前の設定不足の修復（`repair`）

`review` の 1 回目の batch の後、次をすべて満たすレビュアーがいれば、サイクルを `reviewing` のまま `review.repair`（`pending`）を保存し、`repaired_agents` に足して、出力の `repair` と `next` に `repair --run <run_dir>` を返す。計画へは進めない。

- runner の結果の全試行の停止を確認できた
- そのレビュアーは `rejected`・`rejected_stage: runner`・`identity_rejected` が偽で、診断を保存でき、最後の試行の `launcher_preflight.repair` が null でない
- ほかに `accepted` のレビュアーか、既存の再実行の対象がいる（全員が runner で失敗したサイクルでは修復しない）
- 修復の鍵（`repair`・`setup_script`・`missing_env` の組）がこの run の `repairs` に無く、レビュアーが `repaired_agents` に無い

`repair --run` は、`pending` の修復だけを受け付ける（`review` は `pending` の修復がある間は終了コード 3 `state` で止まる）。担当ごとに次を行う。

1. 修復を実行する。コマンドを起動する前に `repairs` に `started` を保存し、終わったら結果で更新する。同じ鍵の結果がこの run にあれば実行し直さずにその結果を使う。修復の結果が残り、`probe` の目印がなく、対象の状態を保存する前に止まった run では、再開した `repair` が `repairs` の結果から対象の状態を決め直す。`forward_env` は `repairs` の `succeeded` と担当の `env_overrides` にある名前で成功とし、`env_overrides` を足した後の担当の `env` は判定に使わない。許可リストは `zsh scripts/setup_pi_superagents.zsh`（引数なし）・`install -m 0644 .devcontainer/pi-opendesign-go-reasoning.ts ~/.local/bin/pi-opendesign-go-reasoning.ts`・`zsh scripts/<setup_script>`・`pi update --models` で、cwd は `tool_root`、期限は 600 秒。`<setup_script>` は `setup_pi_<provider>.zsh`（`setup_pi_superagents.zsh`・`setup_pi_provider.zsh` を除く）か、対象の担当の設定の `command[0]` の basename が `pidid` のときの `setup_pi.zsh`（DeepInfra）で、実行の直前にもこの組を確かめる。`pi update --models` と `setup_provider`（`zsh scripts/<setup_script>`。`pidid` の `setup_pi.zsh` を含む）は、失敗した担当が実際に読むカタログや `models.json` を更新するため、probe と同じ担当の環境で実行する（ほかの修復は司令塔の環境）。`PI_CODING_AGENT_DIR` が設定されていれば、検査した agent dir の絶対パスに置き換えて渡す（コマンドの cwd に依らず検査した場所を書くため。未設定なら足さない）。担当の環境の agent dir（`PI_CODING_AGENT_DIR` があれば `~`・`~/` を `HOME` へ展開したもの、無ければ `HOME/.pi/agent`）が `HOME/.pi/agent` でない、または `HOME` が空のときは実行せず `unavailable` にする（`pi update --models` の `next_action` は分類のまま `refresh_pi_models`、`setup_provider` は `run_setup`）。`pidid` の `setup_pi.zsh` には、担当の `env` に無くても `DEEPINFRA_TOKEN` を `with_keys.py` の読み元から補ってこの環境に足し、値が無ければ setup を起動せず `failed`（`next_action: provide_credential`）にする。stdout は捨て、stderr はメモリでだけ読んで、非 0 のときの `next_action`（`install_bwrap`・`inspect_launcher`）にだけ使う。`forward_env` はコマンドを実行せず、名前の値が現在の環境か `with_keys.py` の読み元に空でなくあることを確かめて `env_overrides` に足す（値は書かない）。

   修復コマンドは独立したプロセスグループで起動し、起動直後にグループの番号を `repairs` の該当する記録の `process_group` に保存する。期限切れになったらグループごと `SIGKILL` で止め、猶予 5 秒の間に `/proc` を調べる。状態が `Z`（ゾンビ）または `X`（終了済み）のプロセスは、`Z`・`X` 以外のスレッドが残っていなければ生きているメンバーに数えない。読み取りや解析ができない場合は、その回を未確認とする。生きているメンバーがいないことを 2 回続けて確認し、その後に直接の子を 1 秒以内に回収できたときだけ、`timed_out`（`next_action: inspect_launcher`）を記録する。グループの停止を確かめられない、確認が中断された、または直接の子の回収が 1 秒以内に終わらない場合は、記録を `started` のまま残し、`notes` にプロセスグループの番号を書いて終了コード 3（`interrupted_repair`、`next` は `recover`）で止まる。

2. コマンドが終了コード 0 なら、担当の `command` に `--version` を付けた probe を、runner と同じ子の環境で、独立したプロセスグループで起動する（期限 60 秒、出力は記録しない）。起動する直前に、修復の記録に probe を起動する担当と開始時刻を `probe` の目印として保存する。起動直後にグループの番号を `probe.process_group` に保存する。修復コマンドの実行者・開始時刻・グループ番号・結果は変えない。probe が結果を返したら（起動できなかった場合も含む）、目印を消して保存する。probe が終了コード 0 なら成功。非 0 で、起動前確認の新しい既知の不足を示せば、その修復をして 2 に戻る（担当ごとに 3 種類まで）。

   probe が期限切れになったら、1 と同じ手順でプロセスグループの停止を確かめ、直接の子を回収する。両方を終えた場合は `probe` の目印を消し、probe は失敗として扱う。停止を確認できなかった場合は、目印を残す。停止未確認のエラーを処理できたときは、`notes` にプロセスグループの番号を書いて終了コード 3（`interrupted_repair`、`next` は `recover`）で止まる。

3. それ以外は失敗で、`next_action` を `review.repair.targets[]` に残す。2 の probe が `refresh_pi_models`・`setup_provider` の不足を示し、この run の同じ鍵（`repair`・`setup_script`・`missing_env`）の修復が成功済みのとき（カタログの更新や setup での定義の反映後もモデルが無い）は、もう一度勧めず `next_action` を `inspect_launcher` にする。

修復コマンド・probe ともに、グループを抜けた子孫と、期限内に終わったコマンドの子孫は観測しない。ただし、修復コマンドや probe の途中で `repair` が中断されたら、期限の前後を問わず修復コマンドの `started` の記録か probe の目印が残る。コマンドや probe を起動し直さずに停止の確認へ進む。

`done` と次の段（再実行の対象、または `cycle.state = "planning"`）は同じ保存で書く。成功した担当は `review.rerun` の `agents`・`replaced`・`repaired` に入り、`next` は `review` になる。成功した担当が無ければ、保存済み agy 成果の照合を通してから受け付けたレビュアーで計画へ進む（`next` は `cycle-end`）。照合で止まったときは `review.repair.state` が `pending` のまま残り（`status` の `next` は `repair`）、再開した `repair` は処理済みの対象を実行し直さず照合からやり直す。

照合の後、計画へ進む前に、PR が open でサイクルと同じ HEAD であることを確かめる。条件を満たさなければ終了コード 4（`pr_not_open`・`head_moved`、`next` は `finish --abort`）で止まる。サイクルは `reviewing`、`review.repair.state` は `pending` のままで、処理済みの対象の結果（`review.repair.targets[]`・`repairs`）も保存済みのまま残る。再開した `repair` は処理済みの対象を実行し直さず、照合と PR の確認からやり直す。

`env_overrides` は、その後の同じ run のすべての batch（初回・再実行）で担当の転送に足し、値は `with_keys.py` の読み元から補う。

`rewrote_all_tiers` が真になるのは `setup_pi_superagents` が終了コード 0 で終わったときだけ。このとき全ランチャーの tier 設定がリポジトリの定義で置き直されている（既存スクリプトは差分があった設定だけを `.bak.<日時>` に退避する）。

修復の `started` の記録か `probe` の目印が残る run では、`repair`・`review` は修復を実行せず終了コード 3（`interrupted_repair`）で止まり、`status` も `next` に `recover` を案内する。`finish` でも run を終えず、ロックを保持して `recover` を案内する。停止確認は [SKILL.md](../SKILL.md) の「レビュー・修復の中断／停止未確認」に従う。まず、その run の `repair` を実行した `loop.py` のコマンドが終わったことを、起動したツールが返した終了コードか終了コード付きの完了通知で確かめる。子のグループが空でも `loop.py` は動いていることがある。`loop.py` の終了を確かめられなければ、`next` が `recover` でも実行せず、ロックと資源を残して利用者に報告する。終了を確かめたら状態を読み直す。

`repair`・`review`・`finish` と停止確認の事実を渡していない `recover` は、CLI の標準出力にある最上位の `rejection.errors[]` に同じ停止対象の項目を返す。`process` が `command` なら修復の記録、`probe` なら probe を指し、`agent`・`started_at`・`process_group` はその起動の担当・開始時刻・グループ番号を示す。`repair` が `forward_env` の項目は子コマンドも probe も起動しないため、`process_group` は常に `null` で、その項目では `loop.py` の終了だけを確かめる。それ以外の項目ではグループの停止も確かめる。その場合、`process_group` が `null` で、その起動の番号が `notes` にも無ければ、ロックと資源を残して利用者に報告する。該当する停止対象をすべて確認したら、`loop.py` の終了の根拠とグループの観測結果（`forward_env` の項目では子を起動しないこと）を `recover` の `--operator-confirmed-stopped` に渡す。渡した事実は `notes` に残る。

### 4.3 役割の実行の記録（`planning.role_runs[]`）

`cycle-end` に渡した `--role-run` ごとに、`<dir>/roles.json` の `batch` から次の値を写す。

| キー | 値 |
| --- | --- |
| `dir` | `--role-run` に渡した出力ディレクトリの絶対パス |
| `state`・`assignments` | runner の `BatchResult.state`・`assignments` |
| `outside_changes` | `BatchResult.outside_changes`（識別した対象以外の監査できない登録）。新しい記録では常にリスト。この項目がなかったサイクルの記録では `null` |
| `unprotected_changes` | `BatchResult.unprotected_changes`（採否を妨げない観測）。元の `batch` にキーが無ければ `null` |
| `checkout_audit` | `BatchResult.checkout_audit`（`path`・`kind`・`reason`・`locked`・`prunable`・`protected`・`target`）。元の `batch` にキーが無ければ `null` |
| `results[]` | 役割ごとの結果（下の表） |

`results[]` の各要素:

| キー | 値 |
| --- | --- |
| `role`・`requested_agent`・`actual_agent`・`state` | runner の `Result` の値 |
| `identity` | 最後の試行の `identity`。試行が無ければ `null` |
| `attempts` | 試行ごとの観測を起動順に並べる。`self` など試行が無ければ `[]`。この項目がなかったサイクルの記録では `null` |

`attempts[]` の各要素:

| キー | 値 |
| --- | --- |
| `agent_id` | 試行の担当。fallback では役割の `actual_agent` と異なることがある |
| `state`・`reported_state` | runner の判定と、adapter/runner が上書きする前に観測した状態。未観測の `reported_state` は `null` |
| `exit_code`・`stop_confirmed`・`elapsed_seconds` | 終了コード（無ければ `null`）・停止確認・所要時間（秒） |
| `collection_diagnostic` | runner の `CollectionDiagnostic`（`reason`・`terminal`）。収集時の診断が無い試行や、この項目の無い古い `roles.json` では `null` |
| `preparation_diagnostic` | runner の `PreparationDiagnostic`（`stage`・`reason`）。準備段階の失敗でなければ `null` |

runner のモデルで検証した値から必要な項目だけを写す。生の stream・stderr・モデル本文（`payload`）・自由形式の例外メッセージ・秘密値は保存しない。試行ごとの `identity`、`work_dir`・`stdout_path`・`stderr_path`・`request_path`、`sensitive_paths`・`denied_tools` も写さない。

リストの観測では、`null` は記録していないこと（項目の無い古いサイクルの記録や `roles.json`）、`[]` は記録した結果が空だったことを表す。runner の `BatchResult` は `unprotected_changes`・`checkout_audit` が欠落していれば `[]` で補うため、この 2 項目は元の JSON の `batch` にキーがあるかで区別する。

self-review を復旧した計画（`run_roles.py --recover-from`）では、`cycle-end` の時点で復旧元の出力先にも通常ファイルの `roles.json` があれば、復旧元と復旧側が別のエントリとして入る。復旧元には、担当を起動する前の失敗の診断（`preparation_diagnostic`）や採否を妨げない観測も残る。

これらの値は参考記録であり、`cycle-end` の採否・`next`・run の結果を変えない。

## 5. 終了コードと `stage`

| コード | 意味 | 主な `stage` |
| --- | --- | --- |
| 0 | 成功 | ― |
| 1 | 想定外の内部エラー（stderr に traceback） | ― |
| 2 | 引数・入力の誤り | `arguments`（`tally`・`investigation`・`--structural-fix` の入力の誤りを含む）、`config` |
| 3 | 排他・状態の順序の違反 | `lock_held`、`not_owner`、`state`（`launch_missing`・`investigation_unresolved`・`investigation` の順序の誤りを含む）、`interrupted_review`、`interrupted_repair` |
| 4 | 対象の食い違い、または待ち・確認待ち | `pr_not_open`、`base_conflict`、`head_moved`、`record_missing`、`record_inconsistent`、`planning_incomplete`、`pushed_head_mismatch`、`merge_mismatch`、`finalize_pending`、`launch_skipped` |
| 5 | 外部（GitHub・git・runner）の失敗 | `github`、`git`、`parent`、`runner` |
| 6 | 全レビュアーの結果を受け付けられなかった | `review` |
| 7 | 資源の停止を確認できない（ロックを保持） | `resources` |

`cycle-begin` の終了コード 4（`base_conflict`）は、PR が base と競合している（REST の `mergeable: false` かつ `mergeable_state: dirty`）ことを示す。サイクルを作らず、状況コメントも投稿せず、`next` は `finish --abort`（理由は base との競合）である。base の取り込みと新しい run の開始は [base-conflict.md](base-conflict.md) の手順に従う。`mergeable` が `null`（計算中）・`true`、または `mergeable_state` がそれ以外なら、`cycle-begin` は今までどおり進む。

`check-options` は記録を書かない。成功の出力は `{"status": "ok", "options", "assignments", "controller", "next": null}` で、`options` は `run.json` の `options` から `fresh_review` を除いた形、`assignments`・`controller` は `run.json` と同じ形である。失敗は終了コード 2（`arguments`・`config`）で、`run_dir` と `next` は null。

失敗の出力は `{"status": "error", "stage", "reason", "run_dir", "next", "requires_input"}`。全レビュアーの失敗（終了コード 6）では、診断の参照や保存不能の理由を含む `rejected` も返す（4.1 節）。`requires_input` は、`next` に足すオプションと、そこに書く事実の説明（`recover` の `--operator-confirmed-stopped` など）。書きかけの値を実行させないよう、`next` にはそのオプションを含めない。失敗しても、それまでに保存した記録と runner の結果は書き換えない。引数の書式の誤り（argparse が拒否するもの）だけは、標準エラー出力の usage と終了コード 2 で、JSON を書かない。

`cycle-end` の主な拒否と原因:

| コード | `stage` | `rejection.cause` | 条件 |
| --- | --- | --- | --- |
| 3 | `state` | `order` / `ended` | 計画中のサイクルが無い、または run が終了済み |
| 2 | `arguments` | `input` | `no_fix_needed` の結果ファイルが置き場所に無い・読めない・形式が違う、`--finalize-result` に置き場所と違うパスを渡した、採用した PR コメントと結果の `comment.comment_id` が一致しない、待ち・確認待ちの結果に `rejection.target` が無い、または `stopped` の結果の PR の `rejection.target`（`kind` が無いか `pull_request`）が示す PR や HEAD が一致しない、`fixes_pushed` の `--pushed-sha` が無い、など。`errors` には置き場所（`check: finalize_result_file`）、コメント ID（`check: comment_id`）、`rejection.target` の照合で見つかった問題ごとに期待値・実値を返す |
| 4 | `record_missing` | `record` | このサイクルの記録が PR に無く、`--record-file` も無い。`preserved` には渡されたパスを示す。置き場所に通常ファイルとして結果があれば、中身を読まずにそのパスも `preserved` に示す。待ち・確認待ちは [execution.md](../../review-fix-planning/references/execution.md) 3 章に従う。結果に `comment` があれば新しく投稿せず、`no_fix_needed` の投稿は finalize.py に任せる。`fixes_pushed`・`stopped` は計画を完了して投稿する。投稿 helper の失敗を確認したら `--record-file` を渡す。続けられなければ `finish --abort` |
| 4 | `record_inconsistent` | `record` | `--record-file` の記録が壊れているか PR・HEAD・`round` が違う、`check_input_basis`・`check_against` の失敗、受け付けない `outcome` など。未投稿の記録の整合検査では両方の検査の問題を `errors` にまとめる |
| 4 | `planning_incomplete` | `record` | `planning_file` が仮の版のまま、またはこのサイクルの判断の記録と合わない（読めない・`kind`・`pr`・`reviewed_head`・`comment_id`・`outcome`・`decide`）。`errors`（`check: planning`）に食い違いごとの期待値・実値を返す。何も保存しない。司令塔が planning.json を完成させ、元の呼び出しと同じ引数で `cycle-end` をやり直す。`next` は `record_missing` と同じ `cycle-end --run <run_dir>` で、元の引数（`--pushed-sha`・`--record-file`・`--role-run`・`--round-dir` など）は含まない。PR がマージ済みでも同じで、やり直した `cycle-end` が今までどおり PR の状態からマージを確かめる。直す根拠が無ければ `finish --abort` |
| 4 | `pr_not_open` | `pr_not_open` | push の照合先の PR が open ではない |
| 4 | `pushed_head_mismatch` | `record` | `--pushed-sha` と記録の `commit` が違うか、`commit` が push 前のサイクルの HEAD と同じ |
| 4 | `pushed_head_mismatch` | `wait` | PR の HEAD が push 前のサイクルの HEAD のままか、記録の `commit` の祖先（compare の `behind`）。remote の読み取りへ進み、読み戻し済みの `--pushed-sha` と違えば push を再送せず中断する |
| 4 | `pushed_head_mismatch` | `head_moved` | PR の HEAD が記録の `commit` を含まない（`diverged`）、または compare が想定外の値 |
| 4 | `merge_mismatch` | `wait` | finalize の結果は `merged: true` だが、PR は未マージ |
| 4 | `merge_mismatch` | `record` | finalize は `merged: true` だが別の HEAD がマージされた、または finalize の結果は `no_fix_needed` だが `merged: false` |
| 4 | `finalize_pending` | `wait` | `no_fix_needed` の記録に対し、同じ PR・HEAD の finalize が待ち・確認待ちを返した。状態は書かず、診断を `errors`（finalize から引き継いだ項目の `check` は `finalize.<元の check>`）、保全情報とコメントの参照を `preserved` に残す。[execution.md](../../review-fix-planning/references/execution.md) 3 章に従って終端の結果で呼び直すか、上限・予算に達した場合（条件 1）や必要な確認ができない場合（条件 3）は `finish --abort` |

`cycle-end` は拒否で `run.json`・`cycle-<n>.json` を書き換えない。`cause: wait`（`scope: operation`）はサイクルも run も終えていないことを示す。`rejection.next_operations` の `operation`・`when`・`effect` を読み、条件を満たす操作の後に同じ `cycle-end` をやり直す。cause だけを見て繰り返さない。

照合に関する拒否の `rejection.target` は `run_id`・`run_dir`・`pr` とサイクルの `cycle`・`head` を示す。`rejection.errors` は検査ごとの `check`・`location`・`message` と、照合した値の `expected`・`actual` などを持つ。`rejection.preserved` には、拒否の判断に用いた保全済みの情報を返す。該当するものだけが入り、拒否で変更・削除しない。

| `rejection.preserved[].kind` | 値 |
| --- | --- |
| `record_file` | `--record-file` で渡した判断の記録の `path` |
| `pr_comment` | 採用した判断の記録の `id`（`comment_id`）とコメントへの参照 `ref` |
| `record_commit`・`pushed_sha` | 記録の `commit` と、引数 `--pushed-sha` で照合に使った `sha` |
| `finalize_result` | finalize の結果の置き場所、または `--finalize-result` で渡した `path` |
| `round_dir` | `--round-dir` で渡した `path` |

## 6. マージ後の中断記録の照合（`reconcile.json`）

`finalize.py` がマージを完了した後、`cycle-end` の API 障害などで `finish --abort` した場合に限り、次で結果を照合できる。

```text
loop.py reconcile --run <run_dir> --finalize-result <finalize.py の結果ファイル> --comment-id <投稿済みコメント ID>
```

- 対象は `ended`・`stopped`・`ended_by=abort` の run で、最後のサイクルが `planning`、`planning` の内容が未保存のものだけ。
- PR のロックがあれば、所有者によらず拒否する。照合ではロックの取得・更新・解放、資源の回収をしない。
- finalize の `no_fix_needed`・`merged=true`・`comment.comment_id` を指定 ID に照合する。GitHub は読み取りだけを行い、PR のマージ済み状態と同じ HEAD、指定コメントの PR・HEAD・`prior_round` より新しい `round`・`no_fix_needed` を照合し、判断の記録の整合検査も行う。指定 ID は、投稿者と先頭マーカーを含む既存ルールで採用された判断の記録に限る。
- GitHub のコメント投稿・更新日時とマージ日時が、対象サイクルの開始以降、元の run の `aborted_at` より前であることを確認する。投稿はマージ以前、更新は投稿以降でなければならない。秒単位の日時で順序を確定できないため、中断と同じ秒の更新・マージは拒否する。取得した本文同士も照合し、後続 run の最終化や中断後の編集を採用しない。
- `aborted_at` の無い旧 run は構造として読み込めるが、中断時刻を確定できないため、新規の照合と保存済み照合結果の読み戻しを拒否する。`ended_at` から推測したり、既存の記録に中断時刻を補ったりしない。
- レビューの起動、コメントの投稿、push、マージは行わない。元の `run.json`・`cycle-<n>.json` は変更しない。
- 成功したときだけ `reconcile.json` を新規作成する。同じ証拠での再実行は無変更で成功し、違う証拠では既存ファイルを上書きしない。

| キー | 値 |
| --- | --- |
| `schema`・`kind` | `"pr-review-fix-loop/v1"`・`"reconcile"` |
| `run_id`・`pr`・`cycle`・`head` | 照合した対象 |
| `run_sha256`・`cycle_sha256` | 元の `run.json` と最後の `cycle-<n>.json` の SHA-256 |
| `finalize`・`finalize_sha256` | finalize の結果ファイルの完全パス・内容（`FinalizePart`。`round_dir` は null）とファイルの SHA-256 |
| `comment_id`・`comment_sha256`・`round` | 投稿済み判断の記録のコメント ID、コメント本文の UTF-8 の SHA-256、判断の記録の番号 |
| `comment_created_at`・`comment_updated_at`・`merged_at` | GitHub が返したコメント投稿・更新日時、マージ日時 |
| `result` | 照合後の `no_fix_needed`・`ended_by=outcome`・`stop_reason=null`・`merged=true` とサイクル数 |
| `reconciled_at` | 照合した UTC の日時。元の run が終了した日時とは別 |

`status --run` は照合結果と元の run・最後のサイクルの識別情報、内容の SHA-256、上記の日時条件を確かめてから、照合後の `result` と最後のサイクルの要約を返す。元の結果は `original_result`、照合の証拠は `reconciled` に併記し、`next` は null のままとする。不整合な照合結果を黙って適用・無視せず、終了コード 4 の `record_inconsistent` で拒否する。照合結果が無い場合は従来どおり。

`run.json` とサイクルを直接読む処理や、`review_eval` が既に収集した履歴は中断当時の記録を保持する。照合後の結果が必要な場合は `status --run` を使い、元の中断結果と区別する。照合は評価履歴の再計算や関連 Issue の状態確認・更新をしない。

## 7. 読む側の注意

- サイクルの番号は run の中の通し番号で、判断の記録の `round`（PR 全体の通し番号）とは別である。対応は `planning.round` にある。
- `review.reviewers[].identity` は runner の事後の観測、`reviewer` は pr-review が成果に記録した値で、同じとは限らない。未観測の値を設定から補わない。
- `merged` は、finalize の結果と PR の実際の状態の両方で確かめた値である。
- `recover` は、停止を確かめた事実を受け取った資源でも、秘密が残りうるファイル（runner の `sensitive_paths`。runner の結果が無いときはディレクトリ全体）を消さずに残し、`retained` に完全パスを書く。
