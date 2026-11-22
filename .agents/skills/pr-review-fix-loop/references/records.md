# pr-review-fix-loop の記録（`pr-review-fix-loop/v1`）

helper（`scripts/loop.py`）が書く記録の形式・置き場所・終了コードを定める。記録を書くのは helper だけで、司令塔とレビュアーは書かない。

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

- レビューディレクトリの直下にはレビューファイル（単独実行は `<model>.md`、runner 経由は `<model>--<agent_id>.md`、明示 commit は `-commit-<fullSHA>` / `--commit-<fullSHA>` 付き）以外のファイルを置かない（`.agents/review-findings.md` 2 章）。`loop/` はサブディレクトリである。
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
| `controller` | `{"model", "runtime"}`（司令塔） |
| `options` | `max_cycles`、`hold_action`、`assign`（`--assign` の値）、`template`、`config`、`fresh_review` |
| `assignments` | 読み込んだ設定の有効な割り当て。`review.inspect` と `fix.implement`・`fix.self-review`・`fix.fix-check`（`agents`・`fallback`） |
| `started_at`・`ended_at` | run の開始・終了時刻 |
| `aborted_at` | `finish --abort` を最初に受理した UTC の日時。中断していない run と、この項目を記録する前の run では `null` |
| `state` | `running`・`ended`・`held`（停止を確認できない資源があり、ロックを保持）・`abandoned`（結果の無いまま回収した） |
| `result` | `{"outcome", "ended_by", "stop_reason", "merged", "cycles"}`。`outcome` は `fixes_pushed`・`no_fix_needed`・`stopped`、`ended_by` は `outcome`・`cycle_limit`・`abort` |
| `resources` | `[{"path", "kind": "runner_output", "cycle", "state", "reason"}]`。`state` は `created`（未回収）・`removed`・`retained`（消さずに残した）。診断を保存できなかった場合や、成功していない試行の原因を分類できなかった場合（`cause: unknown`）、保存した診断を読み直せない場合も、ログを含む出力を `retained` にする（4.1 節） |
| `notes` | `recover` で受け取った確認の事実など |
| `herdr_pane` | `{"state", "pane_id", "label", "reason"}`。`start` が現在の Herdr ペインの名前を変えた結果。この項目より前に作った run では `null` |
| `repairs` | 起動前の設定不足の修復の実行（4.2 節）。`[{"cycle", "repair", "setup_script", "missing_env", "agent", "state", "exit_code", "started_at", "ended_at", "seconds", "tool_commit", "rewrote_all_tiers", "next_action"}]`。`state` は `started`（実行の前に保存し、結果で更新する）・`succeeded`・`failed`・`timed_out`・`unavailable`。この項目より前に作った run では空 |
| `env_overrides` | `{<agent>: [<環境変数の名前>]}`。修復（`forward_env`）で、この run の間だけ担当の転送に足す名前。値は書かない。設定ファイルは変えない。無ければ空 |
| `repaired_agents` | この run で修復の対象にしたレビュアー（`actual_agent`）。修復による再実行はレビュアーごとに run で 1 回まで。無ければ空 |
| `base_merge` | `--base-merge` で渡された merge commit とその 2 つの親 `{"commit", "parents"}`（GitHub の順序のまま。1 つ目が feature 側、2 つ目が base 側）。その run のすべてのサイクルのレビュアーへの依頼文に入れる。無い run（この項目より前に作った run を含む）では `null` |

`aborted_at` は `finish --abort` の受理時に結果とともに、資源監査より前に保存する。資源の停止を確認できず `held` になっても、後の `recover` や `finish` では変更しない。`ended_at` は回収などを終えて run が終了した時刻のままで、中断時刻の代わりには使わない。

`options.hold_action` はこの run の実効方針である。新規 `start` は未指定（API の `None` を含む）を `skip` として保存し、明示した `skip`・`fix` は維持する。`cycle-begin`（再利用時）と `review` が返す `planning.hold_action` はこの保存値と同じで、計画担当はそれを適用する。既定値の適用を利用者の明示指定と記録しない。既存 run の再開では保存値を変えず、旧 run の null も未選択のまま維持する。

`herdr_pane` の `state` は次のどれかで、`start` の出力の `herdr_pane` にも同じ値を返す。`label` は、単独起動では `PR#<PR番号>`。issue-to-pr が start 専用の `--issue-number N` を渡した場合は `<repo>:#<Issue番号>`（repo は解決済み PR の `repository` の repo 部分）。いずれも start 時点の名前であり、Issue 起点の controller が後で付ける `:END` / `:Glitch` の結果はここに上書きせず、別に報告する。`--issue-number` は実行方針ではなく表示用コンテキストなので `options` には含めない。

| `state` | 意味 | `pane_id` | `reason` |
| --- | --- | --- | --- |
| `renamed` | `herdr pane rename <HERDR_PANE_ID> <label>` が終了コード 0 で終わった | `HERDR_PANE_ID` | `null` |
| `skipped` | `HERDR_ENV` が `1` ではない、または `HERDR_PANE_ID` が空なので、`herdr` を呼ばなかった | `null` | 呼ばなかった理由 |
| `failed` | `herdr` が無い、0 以外で終わった、または期限（10 秒）までに終わらなかった | `HERDR_PANE_ID` | 失敗の理由（`start` の `warnings` にも入る） |

名前を変えるのは、`start` がロックを取って `run.json` を保存した後だけである。`start` が失敗する場合は `herdr` を呼ばない。`failed` でも `start` は成功し、run はロックを持ったまま続く。

## 4. サイクル（`cycle-<n>.json`）

| キー | 値 |
| --- | --- |
| `cycle`・`head` | サイクルの番号（run の中で 1 から）と、対象の PR HEAD |
| `state` | `reviewing`・`planning`・`ended` |
| `prior_round` | `cycle-begin` の時点で PR にあった判断の記録の最大の `round`。`cycle-end` はこれより後の記録だけをこのサイクルの記録として受け付ける（前の run の同じ HEAD の記録を拾わない） |
| `review.mode` | `run`（レビュアーを起動した）・`reuse`（現在の HEAD の成果を使った。対象は `review.reused[]` の条件に合う成果だけで、1 件も無ければ `run`）。`base_merge` のある run の 1 サイクル目は必ず `run`（同じ HEAD の成果を再利用しない） |
| `review.reviewers[]` | `requested_agent`・`actual_agent`、runner の state、`verdict`（`accepted`・`rejected`）と `reason`、runner が観測した `identity`、payload の `reviewer`・`timing`、成果 2 件のパスと SHA-256、`active_findings`、pr-review の `cleanup`・`warnings`・`retained_paths`。却下したときは `rejected_stage`（`runner`: 停止未確認・runner の失敗、`payload`: payload の形・pr-review の失敗、`binding`: request・担当・PR の不一致、`head`: レビューした HEAD の不一致、`artifacts`: 成果 2 件の欠落・不整合・固定したレビュー用 checkout の照合失敗）と、その試行の `request.json` の写しの `request_file`・`request_sha256`（写せないときは null）。`identity_rejected` は agy の帰属照合または新しい run の固定した checkout の照合に失敗し、他の成功レビューがあっても工程を止める記録。新しい run では、停止確認済みで payload が success でない試行（runner が success・終了コード 0 でも payload が failed のものを含む）が残した保存成果も、固定した版と照合できなければここに入る。ただし、下記の条件で `status` を補い、その後の照合もすべて通って受け付けた試行は `identity_rejected` に入らない。補った後の照合で却下した試行は `identity_rejected` に入る。`supplemented` には補った根拠（`status.value`: `success`、`status.run_record`: 実行記録の絶対パス、`status.run_record_sha256`: その SHA-256）を残す。補わなければ `null`。補ったときは、そのことと実行記録のファイル名を `warnings` に 1 件追加する。失敗した担当がいるレビュアーには `diagnostic_file`・`diagnostic_sha256` と、保存できなかった理由の `diagnostic_error`（4.1 節） |
| `review.repair` | 起動前の設定不足の修復を提案したときだけ。`state`（`pending`・`done`。`done` は次の段（再実行の対象、または `cycle.state = "planning"`）と同じ保存で書く。計画へ進む前の照合で止まったときは、全対象を処理済みでも `pending` が残る。4.2 節）と `targets[]`（`agent`・`request_id`・`diagnostic_file`（元の失敗の診断）・`preflight`（診断の `launcher_preflight`）・`state`（`pending`・`succeeded`・`failed`）・`next_action`・`probes[]`（`<launcher> --version` の `exit_code`・`cause`））。4.2 節 |
| `review.rerun` | 再実行したときだけ。`agents`（起動し直した実担当）、`replaced`（置き換えた 1 回目の `reviewers[]` の記録。修復で再実行した担当の元の記録も入る）、`repaired`（修復で再実行に載せた担当）、再実行の `output_dir`・`started_at`・`ended_at`・`seconds`・`batch`・`after_run`・`cleanup`。`review.reviewers` は再実行の結果で置き換えた後の記録 |
| `review.reused[]` | 再利用した成果 2 件のパスと SHA-256、`model`・`runtime`・`reviewed_head`・`active_findings`。対象は、成果の `reviewer.provenance` の `role` が `inspect` で、`agent_id` が実効 inspect（`assignments` の `review.inspect` の `agents`・`fallback`）にあるものだけ。司令塔の自己レビューなど条件に合わない同じ HEAD の成果は再利用しない（残った成果を計画の入力として読むのは変わらない） |
| `review.batch` | runner の run ID・state・assignments・`result_file`（写し）・`outside_changes`（識別した対象以外の監査できない登録）・`unprotected_changes`（対象とそれ以外の checkout の変化・回収と対象自身の監査の失敗。多くはほかのセッションの worktree。古い記録には無い） |
| `review.output_dir`・`comments_file`・`started_at`・`ended_at`・`seconds`・`cleanup` | レビューの実行と回収 |
| `planning` | `round`・`comment_id`・`posted`、`outcome`・`commit`・`stop_reason`・`merged`、判断の件数（`state` 別・`change` 別）、`planning_file`・`verified_file` とその SHA-256、`finalize`（結果の内容・`result_file`・`round_dir`）、`role_runs[]`（`run_roles.py` の出力ごとの実際の担当・状態と、試行の観測・有限の診断、保護対象の変化。4.3 節）、`ended_at` |

**固定した run で `status` を補う条件（`review.reviewers[]`）**

- runner の結果と最後の試行がともに `success` で、最後の試行の終了コードが 0、全試行の停止が確認済みである。
- 最後の試行の payload は JSON object で、`status` のキーが無い。キーがあれば `null` でも補わない。`cleanup` は `success` で、`reason` はキー無しか `null` である。
- その試行の `request.json` の binding（`run_id`・`request_id`・`agent_id`・`role`）と一致する pr-review の実行記録（`runs/*.json`）がちょうど 1 件ある。その記録の `status` は `success` で、PR・`pr_head`・`reviewed_head` がサイクルの対象と一致する。
- payload の成果パスは絶対パスで、レビューディレクトリ内の通常ファイル（シンボリックリンクではない）を指す。本文と候補一覧のファイル名と SHA-256 が実行記録の `outputs` と一致する。payload に `run_record` があれば、照合した実行記録を指す。

実行記録との照合が通れば、その試行の検出分からだけ、照合済みの本文と候補一覧の 1 対を除く。同じ試行の他の成果や、先行試行が検出した成果は除かない。先行試行が同じパスを検出した場合も、そのパスは残る。未照合の成果が残っていれば、従来どおり `identity_rejected` で止める。

未照合の成果が残っていなければ、実行記録の照合を通った試行は `status: success` を補って通常の照合に進む。binding・PR・HEAD・`review_tools`・成果・主スキル・provenance を照合し、agy では init 観測と成果の帰属も引き続き照合する。実行記録の照合に失敗した試行は補わず、成果が検出されなければ `payload` の段階で却下する。保存済みの成果と runner の結果ファイルは書き換えない。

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

1. 修復を実行する。コマンドを起動する前に `repairs` に `started` を保存し、終わったら結果で更新する。同じ鍵の結果がこの run にあれば実行し直さずにその結果を使う。対象の状態を保存する前に止まった run を再開した `repair` も `repairs` の結果から対象の状態を決め直す。`forward_env` は `repairs` の `succeeded` と担当の `env_overrides` にある名前で成功とし、`env_overrides` を足した後の担当の `env` は判定に使わない。許可リストは `zsh scripts/setup_pi_superagents.zsh`（引数なし）・`install -m 0644 .devcontainer/pi-opendesign-go-reasoning.ts ~/.local/bin/pi-opendesign-go-reasoning.ts`・`zsh scripts/<setup_script>`・`pi update --models` で、cwd は `tool_root`、期限は 600 秒。`<setup_script>` は `setup_pi_<provider>.zsh`（`setup_pi_superagents.zsh`・`setup_pi_provider.zsh` を除く）か、対象の担当の設定の `command[0]` の basename が `pidid` のときの `setup_pi.zsh`（DeepInfra）で、実行の直前にもこの組を確かめる。`pi update --models` と `setup_provider`（`zsh scripts/<setup_script>`。`pidid` の `setup_pi.zsh` を含む）は、失敗した担当が実際に読むカタログや `models.json` を更新するため、probe と同じ担当の環境で実行する（ほかの修復は司令塔の環境）。`PI_CODING_AGENT_DIR` が設定されていれば、検査した agent dir の絶対パスに置き換えて渡す（コマンドの cwd に依らず検査した場所を書くため。未設定なら足さない）。担当の環境の agent dir（`PI_CODING_AGENT_DIR` があれば `~`・`~/` を `HOME` へ展開したもの、無ければ `HOME/.pi/agent`）が `HOME/.pi/agent` でない、または `HOME` が空のときは実行せず `unavailable` にする（`pi update --models` の `next_action` は分類のまま `refresh_pi_models`、`setup_provider` は `run_setup`）。`pidid` の `setup_pi.zsh` には、担当の `env` に無くても `DEEPINFRA_TOKEN` を `with_keys.py` の読み元から補ってこの環境に足し、値が無ければ setup を起動せず `failed`（`next_action: provide_credential`）にする。stdout は捨て、stderr はメモリでだけ読んで、非 0 のときの `next_action`（`install_bwrap`・`inspect_launcher`）にだけ使う。`forward_env` はコマンドを実行せず、名前の値が現在の環境か `with_keys.py` の読み元に空でなくあることを確かめて `env_overrides` に足す（値は書かない）。
2. コマンドが終了コード 0 なら、担当の `command` に `--version` を付けた probe を、runner と同じ子の環境で起動する（期限 60 秒、出力は記録しない）。0 なら成功。非 0 で、起動前確認の新しい既知の不足を示せば、その修復をして 2 に戻る（担当ごとに 3 種類まで）。
3. それ以外は失敗で、`next_action` を `review.repair.targets[]` に残す。2 の probe が `refresh_pi_models`・`setup_provider` の不足を示し、この run の同じ鍵（`repair`・`setup_script`・`missing_env`）の修復が成功済みのとき（カタログの更新や setup での定義の反映後もモデルが無い）は、もう一度勧めず `next_action` を `inspect_launcher` にする。

`done` と次の段（再実行の対象、または `cycle.state = "planning"`）は同じ保存で書く。成功した担当は `review.rerun` の `agents`・`replaced`・`repaired` に入り、`next` は `review` になる。成功した担当が無ければ、保存済み agy 成果の照合を通してから受け付けたレビュアーで計画へ進む（`next` は `cycle-end`）。照合で止まったときは `review.repair.state` が `pending` のまま残り（`status` の `next` は `repair`）、再開した `repair` は処理済みの対象を実行し直さず照合からやり直す。

照合の後、計画へ進む前に、PR が open でサイクルと同じ HEAD であることを確かめる。条件を満たさなければ終了コード 4（`pr_not_open`・`head_moved`、`next` は `finish --abort`）で止まる。サイクルは `reviewing`、`review.repair.state` は `pending` のままで、処理済みの対象の結果（`review.repair.targets[]`・`repairs`）も保存済みのまま残る。再開した `repair` は処理済みの対象を実行し直さず、照合と PR の確認からやり直す。

`env_overrides` は、その後の同じ run のすべての batch（初回・再実行）で担当の転送に足し、値は `with_keys.py` の読み元から補う。

`rewrote_all_tiers` は `setup_pi_superagents` が終了コード 0 で終わったときだけ真。このとき全ランチャーの tier 設定がリポジトリの定義で置き直されている（既存スクリプトは差分があった設定だけを `.bak.<日時>` に退避する）。

結果の無い `started` の修復がある run では、`repair`・`review` は修復を実行せず終了コード 3（`interrupted_repair`）で止まり、`next` は `recover`。`recover` と `finish` は、修復のプロセスが残っていないことを確かめた事実（`--operator-confirmed-stopped`）が無ければ run を終えない。渡した事実は `notes` に残る。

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
| 2 | 引数・入力の誤り | `arguments`、`config` |
| 3 | 排他・状態の順序の違反 | `lock_held`、`not_owner`、`state`、`interrupted_review`、`interrupted_repair` |
| 4 | 対象の食い違い | `pr_not_open`、`base_conflict`、`head_moved`、`record_missing`、`record_inconsistent`、`pushed_head_mismatch`、`merge_mismatch` |
| 5 | 外部（GitHub・git・runner）の失敗 | `github`、`git`、`parent`、`runner` |
| 6 | 全レビュアーの結果を受け付けられなかった | `review` |
| 7 | 資源の停止を確認できない（ロックを保持） | `resources` |

`cycle-begin` の終了コード 4（`base_conflict`）は、PR が base と競合している（REST の `mergeable: false` かつ `mergeable_state: dirty`）ことを示す。サイクルを作らず、状況コメントも投稿せず、`next` は `finish --abort`（理由は base との競合）である。base の取り込みと新しい run の開始は [base-conflict.md](base-conflict.md) の手順に従う。`mergeable` が `null`（計算中）・`true`、または `mergeable_state` がそれ以外なら、`cycle-begin` は今までどおり進む。

`check-options` は記録を書かない。成功の出力は `{"status": "ok", "options", "assignments", "next": null}` で、`options` は `run.json` の `options` から `fresh_review` を除いた形、`assignments` は `run.json` と同じ形である。失敗は終了コード 2（`arguments`・`config`）で、`run_dir` と `next` は null。

失敗の出力は `{"status": "error", "stage", "reason", "run_dir", "next", "requires_input"}`。全レビュアーの失敗（終了コード 6）では、診断の参照や保存不能の理由を含む `rejected` も返す（4.1 節）。`requires_input` は、`next` に足すオプションと、そこに書く事実の説明（`recover` の `--operator-confirmed-stopped` など）。書きかけの値を実行させないよう、`next` にはそのオプションを含めない。失敗しても、それまでに保存した記録と runner の結果は書き換えない。引数の書式の誤り（argparse が拒否するもの）だけは、標準エラー出力の usage と終了コード 2 で、JSON を書かない。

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
