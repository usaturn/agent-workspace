---
name: pr-review-fix-loop
description: 利用者が `/pr-review-fix-loop <PR>`（Pi は `/skill:pr-review-fix-loop <PR>`）で明示的に起動したとき、または issue-to-pr が利用者の明示した `--merge` で PR を作った後に呼ぶときだけ使う。runner で並行に起動したレビュアーのレビューと、review-fix-planning による修正・push・最終化を、マージか停止かサイクルの上限まで繰り返す。通常の PR レビューや修正計画の依頼からは起動しない。
disable-model-invocation: true
argument-hint: "<PR番号またはURL> [--max-cycles N] [--hold-action skip|fix] [--assign ROLE=AGENT[,AGENT]] [--template PATH] [--fresh-review]"
---

# PR 修正ループ

この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。

このスキルを起動したセッション（あなた）が司令塔である。

- **レビュアー**は、helper が agent-runner で並行に起動する（workflow `review` の role `inspect`）。各レビュアーは pr-review を非対話で 1 回実行する。
- **計画と修正**は、あなたが review-fix-planning の手順で自分で行う。採否・修正・push・状況コメント・最終化（マージと関連 Issue の更新）まで含む。実装・自己レビュー・修正の確認は、review-fix-planning が `run_roles.py` で設定の割り当てどおりに起動する。
- **helper**（`scripts/loop.py`）が、PR ごとのロック、PR の HEAD の照合、レビュアーの結果の検査、同じ commit の再レビューの省略、判断の記録の照合、資源の回収を行う。

## 守ること

- 利用者が明示的に起動したとき、または issue-to-pr が利用者の明示した `--merge` で作った PR に対して呼ぶとき（`.agents/skills/issue-to-pr/SKILL.md`）だけ使う。PR の URL や、通常のレビュー・修正の依頼から自動で始めない。
- helper は、成功・失敗とも標準出力に JSON を 1 つ書く（引数の書式の誤りだけは、終了コード 2 と標準エラー出力の usage）。`next` は次に実行する完全なコマンドである。コマンドを自分で組み立て直さない。`requires_input` があるときは、そこに書かれたオプションに、自分で確かめた事実を書き足してから実行する（`<...>` のような書きかけの値は拒否される）。`status` が `error` なら、`stage` と `reason` を読んで「止まったとき」に従う。
- ロックと記録（`<review_dir>/loop/`）を手で作成・編集・削除しない。
- `rejected` のレビュアーを「指摘なし」として扱わない。
- loop 自身は PR にコメントしない。PR への書き込みは、review-fix-planning の状況コメントと最終化と、review-fix-planning が戻した約束を述べる PR 本文の記述の訂正（`review-fix-planning` の `references/decisions.md`「判定の基準の出所」）だけである。
- 新しい PR を作らない。force push、`main` への直接の push、admin マージをしない。

## 起動

利用者が渡した PR とオプションを、そのまま `start` に渡す。オプションを足したり、既定値を作ったりしない。issue-to-pr から呼ぶときだけ、検査済みの `merge.loop_args` とは別に、入力解決・所有者確認済みの対象 Issue 番号を `--issue-number N` として渡す（表示用の内部コンテキストで、マージ権限や対象 Issue を推測する用途には使わない）。同じく issue-to-pr だけが、PR の base の branch を内部の文脈 `--merge-into <branch>` として `--issue-number` と一緒に渡す（下の `--merge-into`）。`TOOL_ROOT` は親の main worktree（`.agents/scripts/agent_tmp.py root` が出力するパス）にする。feature worktree の `loop.py` を使わない（PR で変更中のスキル・helper でレビューさせない）。

`start` の前に、利用者のオプションのうち `check-options` が受け付けるもの（`--max-cycles`・`--hold-action`・`--assign`・`--template`）だけを、値と順を変えずに `check-options` に渡す（`--fresh-review` は `start` 専用なので `start` にだけ渡す）。`--controller-model` は現在のモデルを得られたときだけ渡す（「ランタイムごとの違い」）。出力の `controller.model` を、`start` の `--controller-model` と、review-fix-planning が状況コメントに使う `MODEL_NAME` にする。

```bash
TOOL_ROOT="$(git rev-parse --show-toplevel)"  # このスキルを読んだ親リポジトリの checkout
uv run --project "$TOOL_ROOT/tools/devenv" --locked python \
  "$TOOL_ROOT/.agents/skills/pr-review-fix-loop/scripts/loop.py" check-options \
  --controller-runtime "<ランタイム>" [--controller-model "<現在のモデル>"] \
  <check-options が受け付ける利用者のオプション>
uv run --project "$TOOL_ROOT/tools/devenv" --locked python \
  "$TOOL_ROOT/.agents/skills/pr-review-fix-loop/scripts/loop.py" start "<PR>" \
  --controller-runtime "<ランタイム>" --controller-model "<check-options の controller.model>" \
  <利用者が指定したオプション>
```

`start` が成功したら、`next` に進む前に、その依頼の記録に出力の `run_id`・`run_dir`・`pr` を保存する。再開するときや、残ったロックの持ち主を照合するときは、この記録を使う。

引数の書式の誤りでも、標準出力に `stage: arguments` と `rejection.cause: input` を含む JSON が出る。終了コード 2 と標準エラー出力の usage は変わらない。この場合は「守ること」の括弧書きよりも、ここで述べた出力に従う。

- `--controller-runtime` は司令塔のランタイムの小文字の名前で、`.agents/scripts/controller_runtimes.py` に登録した名前（規則は [.agents/review-records.md](../../review-records.md) 3 章。`unknown` は使えない。例: `claude-code`・`devin`・`pi`・`codex`・`cursor`・`agy`）。`--controller-model` は省くと `<runtime>-unobserved` になる。`start` の `--controller-model` は `MODEL_NAME` と同じ値にし、run の途中でモデルが変わっても、その run では変えない。
- 作り直し（`--continue-from`・`--launch-from`・`--base-merge` で始める新しい run）の `start` には、前の run の `run.json` の `controller`（`runtime`・`model`）をそのまま渡す。未観測の値も渡し直す。
- `--max-cycles N`: サイクルの上限（1〜10、既定 3）。省略した起動に限り、初回調査の裁定に基づく構造修正を検証して push できたら 1 回だけ 5 に延びる（[records.md](references/records.md) の 3.3 節）。明示した N は増えない。作り直し（`--continue-from`・`--launch-from`）では元の指定のままにする。
- `--hold-action skip|fix`: 利用者が指定したときだけ渡す。新規起動で未指定なら helper が `skip` を適用する。明示した `skip`・`fix` はそのまま適用する。
- `--assign ROLE=AGENT[,AGENT]`（複数可）: `inspect`（レビュアー、複数可）と、`implement`・`self-review`・`fix-check`（各 1 つ。review-fix-planning の `run_roles.py` に渡す）。agent は agent-runner の設定に定義された名前。
  - `inspect`・`self-review`・`fix-check` には、runtime が `codex` の担当（`codex` など）を一次担当にも fallback にも割り当てられない。codex は read-only の sandbox で起動し、helper を起動できない（理由は `tools/agent_runner/runtimes/codex.rst` の「制約・既知の限界」）。`implement` には割り当てられる。
  - `inspect`・`self-review` には、pr-review の prepare 対応外の runtime の担当も、一次担当にも fallback（`self` の後ろも含む）にも割り当てられない（#971。検査は `run_roles.py` の `reject_review_agents`）。外部担当の agy・Muse の受け入れ・再利用には下の必須照合がある。`fix-check` はこの検査の対象外。
  - `start` は、`run_roles.py` が設定だけで拒否する fix の割り当て（上の codex の担当のほか、一次担当が 2 つ以上、`self-review`・`fix-check` の `writes = true` など）と、完了できない `inspect` の割り当て（codex の担当、prepare 対応外の runtime）を、run を作る前に終了コード 2（`config`）で拒否する。
- `start` が作る新しい run は、レビュアーの skill・参照文書・helper を run の `tool_commit` に固定する（`run.json` の `pinned_review_tools: true`）。レビュアーは agent-runner が作った attempt worktree を起動 cwd とし、その版の skill・helper を使う。親 main checkout は `tools/devenv` の Python 環境と保存先にだけ使う。`start` 後に親の checkout が切り替わっても、run の `tool_commit` の版を使う。固定の印の無い旧 run は従来どおり親 checkout の skill・helper を使い、新しい司令塔でも続けられる。固定が有効な run は旧版の司令塔では厳格な記録検証で開けない。
- `--template`: agent-runner の設定（既定は雛形 `.devcontainer/agent-runner.toml`）。
- `--fresh-review`: 現在の HEAD のレビューの成果があっても、レビュアーを起動する。
- `--base-merge <SHA>`: `--issue-number` と同じく、司令塔が base の取り込みの手順（[base-conflict.md](references/base-conflict.md)）で新しい run を始めるときに渡す内部の文脈である。利用者のオプションではなく、issue-to-pr の `loop_args` には足さず、`check-options` の対象でもない。`start` は、値が完全な SHA で、対象リポジトリにある 2 つの親を持つ commit で、PR の HEAD の祖先（HEAD 自身を含む）であることを GitHub API で確かめ、違えば終了コード 2 で止まる。`run.json` の `base_merge` に保存し、その run のすべてのサイクルのレビュアーへの依頼文に入れる。
- `--merge-into <branch>`: `--base-merge` と同じ形の内部の文脈である。issue-to-pr だけが `--issue-number` と一緒に渡し（`--issue-number` が無いと終了コード 2）、利用者のオプションではなく、issue-to-pr の `loop_args` には足さず、`check-options` の対象でもない。`start` は PR の base（`baseRefName`）がこの値と違えば終了コード 2 で拒否し、一致すれば run のディレクトリに照合先の記録 `merge-target.json`（`repository`・`pr`・`base`）を書く。`--launch-from` で作り直すときは、前の run のディレクトリに記録があれば同じ値を求め、違えば拒否する（記録が無い前の run には求めない）。出力の `merge_into` に渡した値が入る（渡さなければ null）。finalize が `--result-file` の隣でこの記録を読み、マージの前後で base を照合する（review-fix-planning の SKILL.md）。
- `check-options`: `start` と同じオプション（`--fresh-review` を除く）・司令塔の登録・agent-runner の設定だけを、`start` と同じ関数で検査する。PR・ロック・run・GitHub・Herdr に触れず、記録を書かない。成功の出力の `options`・`assignments`・`controller`（`runtime`・`model`・`model_source`）は `start` が `run.json` に保存するものと同じで、`next` は null。単独起動では `start` の前に、issue-to-pr が `--merge` のときは worktree を作る前に呼ぶ。
- `start` の `config` や `check-options` の拒否では、`rejection.errors` を読み、`--assign`・`--template` などを利用者の元の指定と照合する。司令塔の写し違いや引数の並べ方の誤りなら、元の指定どおりに直して同じ操作を 1 回やり直す。指定どおりで拒否されたら、別の担当や `self` に切り替えず、理由を利用者に伝えて止まる（[最終停止の条件](../../recoverable-failures.md#最終停止の条件) 4）。司令塔の登録と自己レビューの対応による拒否は「ランタイムごとの違い」の「司令塔の登録と自己レビュー」に従う。
- 対象は `usaturn` 配下の open な PR だけ（review-fix-planning と同じ）。
- 終了コード 3（`lock_held`）では、`rejection.cause` を読む。ロックは古く見えても手で消さない。
  - `lock_stale`: 終わった run のロックが残っている。`next` の `status` で持ち主を確かめ、この依頼で保存した `start` の出力と一致するときだけ「止まったとき」の手順で解放を完了させる。解放の出力が `completed_release: true` なら、利用者の元の指定どおりに `start` を 1 回やり直す。
  - `lock_other`: 別の run がロックを持ち、終了済みとは確認できていない。`next` の `status` で確かめ、この依頼で起動した run と照合できるときだけ、その run を再開するか閉じる。それ以外は解放も上書きもせず、持ち主を報告して止まる（[最終停止の条件](../../recoverable-failures.md#最終停止の条件) 3）。
  - `lock_unreadable`: ロックを読めない。手で直さず、パスと理由を報告して止まる（[最終停止の条件](../../recoverable-failures.md#最終停止の条件) 3）。
- `warnings` に未 commit の変更があるときは、レビュアーが使う版を利用者に伝える。新しい run では commit `tool_commit` のスキル・helper を使い、未 commit の変更はレビュー用の版に含まれない。旧 run では親 checkout の作業ツリー（未 commit の変更を含む）を読む。
- Herdr のペインの中（`HERDR_ENV=1` で `HERDR_PANE_ID` がある）で起動すると、`start` は run を始めた後で現在のペインを rename する。単独起動は従来どおり `PR#<PR番号>`。issue-to-pr が start 専用の `--issue-number N`（正整数）を渡した場合だけ、解決済み PR の `owner/repo` の `repo` 部分とその Issue 番号で `<repo>:#<Issue番号>` にする。PR 本文や現在のペイン名から Issue を推測しない。
  - start 時点の結果は出力と `run.json` の `herdr_pane` にある。ループ開始の rename を自分で重ねて呼ばない。名前を変えられなくても run は続き、理由が `warnings` に入るので利用者に伝える。
  - Issue 起点の `:END` / `:Glitch` の更新・優先順位・失敗報告は、呼出元 issue-to-pr の 3 章が担当する。単独起動の終了時の名前は変更しない。いずれも Herdr 外・現在 pane 不明なら別 pane を推測せず、他 pane・focus を操作しない。

## サイクル

1. **`cycle-begin`**: 返った `review.mode` を見る。
   - `run`: `next`（`review`）を実行する。
   - `reuse`: 現在の HEAD の成果のうち、実効 inspect の担当（一次担当・fallback。`run.json` の `assignments` の `review.inspect`）が残したものを使う。対象は、成果の `reviewer.provenance` の `role` が `inspect` で、`agent_id` がこの担当の ID の成果だけである。条件に合う成果があればレビュアーを起動せずに 3 へ進み、無ければ `run` になる。司令塔の push 前の自己レビューはレビュアーの代わりにしない（成果は残り、計画の入力として読むのは今までどおり）。
     - 固定した run では、現在の HEAD を指す本文のうち、候補一覧か実行記録から `inspect` の成果と分かるものを、担当の割り当てにかかわらず調べる。本文と候補一覧の対が形式・PR・HEAD・Review history・対の整合性の検査を通り、同じ `tool_commit` に固定した run（別の run を含む）の `review.reviewers[]` に、その候補一覧のパスと成果 2 件の SHA-256 が一致する `verdict: accepted` の記録があれば照合済みとする。`review.reused[]` は根拠にしない。候補一覧が無い、または候補一覧と実行記録などで担当が食い違う対も未照合として扱う。`--fresh-review` や `base_merge` のある run の 1 サイクル目も、この照合は省かない。
     - 未照合の対の担当がすべて一次担当なら、どの成果も再利用せず、`review.mode: run` としてレビュアーを起動する。未照合の対はサイクルの記録の `review.unverified_saved` に残し、出力の `notes` に再利用しない理由を返す。一次担当でない担当（fallback だけの担当、割り当てに無い担当）が 1 人でも含まれる場合、その成果はこの run の一次担当では置き換わらず、計画の入力に混ざるため、サイクルを作らず終了コード 4（`reuse`）で止める。
     - この停止では `details.unverified` の担当、本文と候補一覧のパス・SHA-256、未照合の理由を読み、成果は変更・削除しない。下の `saved_artifacts` と共通規則で復旧を試みる。この run で続けられなければ `finish --abort` で閉じる。依頼全体を終えるかは、割り当ての維持や帰属の確認を妨げる具体的な制約に基づいて決める。
     - 保存済みの agy・Muse 成果は、同じ成果を指す実行記録の `runner` 欄（runner の後処理 attach-runner が書く）に停止確認済みの成功観測があり、model/session が一致することも必要である。この照合に失敗した成果は、終了コード 4（`reuse`、`next` は `finish --abort`）で止め、計画に渡さない。下の `saved_artifacts` に従い、手で成果を変更・削除しない。この検査も `--fresh-review` で省かない。
     - 司令塔自身の自己レビューの成果（provenance の `agent_id` が `self`、`role` が `self-review`）は、runtime を問わず、同じ reviewer・HEAD・成果 2 件のハッシュを持ち、`status` が `success` で `runner` 欄の無い実行記録が必要である。無ければ上と同じく止める（候補一覧が無く本文だけ残った場合も同じ）。この成果は外部 inspect の再利用には数えない。
   - 終了コード 4（`base_conflict`）: PR が base と競合している（`mergeable: false` かつ `mergeable_state: dirty`）。サイクルは作られない。`next` の `finish --abort` で終え、[base-conflict.md](references/base-conflict.md) の取り込みの手順に進む。レビュアーは起動しない。`mergeable` が `null`（計算中）・`true`、または `mergeable_state` がそれ以外なら、今までどおり進む。
   - `base_merge` のある run（`run.json`）の 1 サイクル目は、同じ HEAD の成果がレビューディレクトリにあっても再利用しない（`review.mode` は `run`）。解消を必ずレビュアーに確かめさせるためである。レビュアーは、PR の履歴にあるすべての取り込みの merge commit（前の run がレビューを経ずに終わった取り込みを含む）と、追随で直した箇所を確かめる（[base-conflict.md](references/base-conflict.md) の 10 節）。
2. **`review`**: 全レビュアーが終わるまで同期で待つ（「監視」）。`accepted` と `rejected` を確かめる。`rejected` は失敗したレビュアーで、指摘 0 件ではない。`rejected_stage` は却下した段階（`runner`・`payload`・`binding`・`head`・`artifacts`）である。成功の出力で `next` が `review` または `repair` なら計画に進まず、返されたコマンドをそのまま実行する。`rerun` は再実行を終えた後の出力にも残るので、実行の要否は `next` で判断する。
   - **再実行**: 全試行の停止を確認したバッチに限り、helper が却下した枠ごとに、修復後の再実行も含めて同じサイクルで 1 回だけ依頼し直す。結果の不備だけでなく、`identity_rejected` や、停止済みで原因を分類できた期限切れ・起動失敗などの一時的な runner の失敗も対象になりうる。いずれかの試行に人の認証・承認待ち、利用上限、隔離・準備の問題、未対応・中断、秘密の漏えいの疑い（`sensitive_paths`）があれば、その枠では fallback も起動しない。バッチに監査できない変更（`outside_changes`）があれば誰も再実行しない。停止を確認できない場合は「止まったとき」に従う。
   - 原則として同じ実担当に依頼する。同じ担当では直せない場合でも、helper の安全条件を通り置き換えるべき未照合の成果がなければ、元の割り当て内の未使用の fallback をその枠の担当として直接起動できる。照合が必要な成果が残っていれば、その成果を書いた担当だけが置き換えられる。担当を特定できないか、その担当を起動できない場合は他の枠も起動し直さずに止まる。司令塔は `rerun.agents`、`rerun.not_rerun`（起動しない枠と理由）、`rerun.feedback`（方式と理由の要約）を読み、自分で割り当てや依頼文を組み直さない。
   - 再実行の依頼文の `previous_attempts` には、起動する担当ごとに前回の却下理由・検出した全エラー・保全した成果の写しが入る。担当は自分の項目を読み、pr-review の [非対話の手順](../pr-review/references/noninteractive.md) の形式で結果を返す。形式だけの不備で同じ担当の同じ試行の成果を照合できたときは `mode: reemit`。`reusable` の内容が対象 HEAD のレビューとして妥当なら、prepare と complete を通して保存し直すだけでよい。内容に疑いがある場合と `mode: review` の場合はレビューをやり直す。`preserved` は調査用であり、そのまま採用しない。
   - 保存の後に失敗したレビュアーの成果がレビューディレクトリに残れば、review-fix-planning が読むことがある。状況コメントには、loop の判定（`rejected` と理由）と、そのレビュアーの成果を計画の入力にしたかを書く。補って受け付けたレビュアーは、補った欄（`supplemented_fields`）と `warnings` の内容もレビュアーの欄に書く。`retained` のパスは最終報告に書く。
   - 失敗した担当がいるレビュアーには、試行ごとの診断（`diagnostic_file`）がある。fallback が成功して受け付けたレビュアーや、終了コード 6 のエラー出力の `rejected` にも含まれる。原因の分類（`cause`）・上書き前に観測した状態（`reported_state`）・取得できなかった情報（`unavailable`）は診断で調べる（[records.md](references/records.md) の 4.1 節）。成功していない試行の原因を分類できなかった（`cause: unknown`）ときや、保存した診断を読み直せないときは、その回の runner のログを含む出力を消さずに残し、`retained` に返す。`reported_state` は参考記録で、採否や再試行の判断には使わない。
   - **起動前の設定不足の修復**: Pi のランチャー（`piodg` など）が Pi を起動する前の確認で止まったレビュアーは、診断の `cause` が `launcher_setup`（設定不足）か `authentication`（資格情報不足）になり、`launcher_preflight` に修復の方法と次の操作（`next_action`）が入る。修復できる見込みがあると、`review` は計画へ進まず、出力の `repair` と `next` に `repair --run <run_dir>` を返す。そのときは追加の確認をせずに `next` を実行する。`repair` は許可リストの修復（`zsh scripts/setup_pi_superagents.zsh`（`--if-absent` なし。**全ランチャーの tier 設定をリポジトリの定義で置き直す**）、`pi-opendesign-go-reasoning.ts` の `install`、provider の `zsh scripts/setup_pi_<provider>.zsh`（**担当の環境で実行し、担当の agent dir が `~/.pi/agent` のときだけ**）、`pidid` の `zsh scripts/setup_pi.zsh`（DeepInfra。**担当の環境で実行し、`DEEPINFRA_TOKEN` を補って渡す。担当の agent dir が `~/.pi/agent` のときだけ**）、`pi update --models`（**レビュアーの担当の環境で実行し、担当の agent dir が `~/.pi/agent` のときだけ**。`~/.pi/agent/models-store.json` を pi.dev のカタログで書き換える）、または run の間だけ転送する環境変数の名前の追加）を `tool_root` で実行し、`<launcher> --version` で確かめてから、成功した担当を再実行に載せる（`next` は `review`）。修復は鍵ごと、修復による再実行はレビュアーごとに run で 1 回まで。全員が runner で失敗した場合も、条件を満たす担当がいれば修復を提案する。修復できなかった担当は `rejected` のまま再実行に載せず、`next_action`（`refresh_pi_models`・`provide_credential`・`install_bwrap`・`update_pi`・`inspect_launcher` など）を最終報告に書く。記録は `run.json` の `repairs`・`env_overrides`・`repaired_agents` と、サイクルの `review.repair`（[records.md](references/records.md) の 3 章・4 章）。状況コメントのレビュアーの欄には、修復と再実行の結果を書く。
   - 固定した run では、`review_tools`（`commit`・`worktree`）を run の `tool_commit` と停止確認済みの試行の `work_dir` に照合し、その checkout の HEAD・追跡差分と候補一覧の主スキルのパス・SHA-256 も確かめる。payload に欄の欠けや写し違いがあっても、試行の `request.json`、pr-review の実行記録、成果 2 件の照合で値が決まり、補った後の検査も通れば受け付けて続ける。補った欄と根拠はサイクルの `review.reviewers[]` の `supplemented` に残し、`warnings` にも補ったことを記録する（[records.md](references/records.md) の 4 章「payload の欄を補う条件」）。
     - 成果が実際に別の版・HEAD・PR・試行のもの、または根拠が足りず照合できないときは、成功した成果として受け付けず、変更・削除せずに保全する。司令塔は、`rejected`（停止時は `details.rejected`）の `reason`・`problems` の全件・`preserved` のパスと、サイクルの `review.batch.result_file`（再実行分は `review.rerun.batch.result_file`）の原文を確かめる。
     - 固定した版の照合に失敗したときや、成功を確認できない停止済みの試行が未照合の成果を残したときは `identity_rejected` になる。`review.unverified_saved` のうち、依頼先または実際の担当の対も確認する。本文と記録した候補一覧のどちらかが同じ SHA-256 のまま残っていれば、今回の runner が失敗して成果を残さなかったときも `identity_rejected`（`rejected_stage: artifacts`、`problems` の `field: unverified_saved`）になる。固定した checkout の版が変わった失敗は、診断の `cause` が `review_tool_changed` になる。
   - agy・Muse のレビュアーは受け入れの前に、runner の成功・停止・exit 0 と、同じ試行の開始情報・停止後の識別情報・保存成果の帰属を照合する。fallback の後は最後の成功試行と実担当の設定 runtime を使う。ただし先行の agy・Muse 試行が未照合の成果を残した場合は、fallback が成功しても `identity_rejected` になる。payload が無くても成果の provenance と試行の request から検出する。成果を残さない失敗からの fallback は引き続き受け付ける。
   - **必須照合で却下したとき**: 1 回目は、`identity_rejected` の全枠を再実行に載せられる場合だけ `review` へ進む。再実行にも同じ必須照合をかける。受け付けたレビューが 1 件以上あっても、`identity_rejected` や元の未照合の成果が残れば計画に進めない。helper は元の成果ごとに、再実行で受け付けた成果のパスと現在の SHA-256 が一致するか、そのパスが無くなって計画の入力に入らないことを確かめる。司令塔が未照合の成果を手で編集・削除して通してはいけない。解消できなければ終了コード 4（`review`、`next` は `finish --abort`）。
   - **全員の失敗**: 再実行や修復の予定が残っていればそちらへ進む。手段を評価し終えても受け付けたレビューが 0 件なら終了コード 6（`review`）で、指摘 0 件として計画へは進まない。再実行後に 0 件なら、計画に進む場合の未照合成果の確認より先にこの判定を行う。`details.rejection.remaining_means` を読み、「止まったとき」に従う。
   - 診断を保存できなかった（`diagnostic_error`）ときや、失敗の原因を分類できずにログを残したときは、その理由と出力先の完全パス（`retained`。終了コード 6 では `run.json` の `resources`）を利用者に伝える。保存した診断を読み直せなかった場合も同様に報告する。停止時のエラー出力では `details.retained_details` も確認し、後処理が保持したセッションやレビュアーが申告したパスと理由を報告する。生ログやモデル本文、秘密値は転載しない。
3. **計画**: review-fix-planning の SKILL.md を読み、`planning.review_dir`（レビューディレクトリの完全パス）を第 1 引数にして、その手順を最後まで行う。
   - `planning.hold_action` をこの run の Hold 方針として渡す。新規 run は未指定時の既定 `skip` または利用者の明示 `skip`・`fix` であり、既定の適用を利用者の明示選択と書かない。このループの既定 `skip` は Hold にだけ適用し、理由付き `Skip` として判断を残す（`Resolved` にしない）。必須修正や `Unverified` は、review-fix-planning の既存規則で扱う。
   - 旧 run の `planning.hold_action` が null なら未選択のまま扱い、Hold が残れば review-fix-planning の認可不足で `stopped` にする。単独の review-fix-planning の未指定時の規則は変えない。
   - `run_roles.py` の呼び出しには、`planning.run_roles_options` をそのまま足す。
   - 挙動の再現が要るときは、review-fix-planning 2 章の専用 worktree で確かめる。
   - 関連検証が失敗したら、review-fix-planning の規則どおり原因を診断して直す。loop は計画の結果を待ち、サイクルを終えない。
   - 各 `run_roles.py` の出力は、結果の転記・取込・accept の後に review-fix-planning の `cleanup_roles.py` で worktree の登録だけを外す。`roles.json`・ログ・receipt・出力は `cycle-end` が読むので残す。retained/exit2/`roles.json` 不在のときは消さず、完全パスと理由を最終報告へ渡す。
   - 採否を決めた後、修正の方針・実装の前に、review-fix-planning の「3. 採否を決める」の「pr-review-fix-loop から呼ばれたとき（初回調査の判定）」のとおり `tally --run <run_dir> --decisions <file>` を呼び、返った `investigation.action` に従って初回調査を行う。両入口（issue-to-pr の `--merge`・単独の起動）とも同じで、調査の状態は `investigation --run <run_dir> --mark <状態>` で記録する（[records.md](references/records.md) の 3.2 節）。
   - review-fix-planning は、状況コメント（判断の記録）を投稿して、`fixes_pushed`・`no_fix_needed`・`stopped` のどれかで終わる。
4. **`cycle-end`**: 呼ぶ前に、この計画の全 role-run の cleanup が済んだことを planner の報告で確認する（role-run が無いサイクルはこの確認を省略する）。`ROUND_DIR` と role 出力はまだ消さない。次の引数を付けて呼ぶ。
   - 呼ぶ前に、planner が `verified/<HEAD 先頭 12 文字>.planning.json` を完成させたことを確かめる（`comment_id` が投稿した状況コメントの ID、`outcome` が判断の記録と同じ値、判断が 1 件以上なら v2 の `activities` に `decide` の活動。時間が分からなければ未計測にし、0 秒を補わない）。`no_fix_needed` では、finalize.py が状況コメントを投稿するので、finalize の終端の結果が書かれた後に `comment_id` を書く。finalize が停止しても planning.json の `outcome` は判断の記録と同じ `no_fix_needed` のままにする。仮の版のままだと `cycle-end` は何も保存せず `planning_incomplete` で止まる。
   - `--role-run <dir>`: この計画で実行した `run_roles.py` の出力ディレクトリ（`--output-dir`）ごとに 1 つ。cleanup 後も `roles.json` を読めるので、出力ディレクトリの完全パスを渡す。実際の割り当てに加え、試行の観測・診断と保護対象の変化を記録する（[records.md](references/records.md) 4.3 節）。
     - self-review を復旧した run では、`roles.json` を持つ復旧側の出力先を渡す。さらに、`cycle-end` を呼ぶ時点で復旧の記録（`<planning_file>.recovery`）の `previous.output_dir` に `roles.json` が通常ファイルとしてあれば、復旧元の出力先も `--role-run` で渡す。復旧時の `previous.roles_sha256` ではなく、呼び出す時点のファイルの有無で決める。無ければ復旧側だけを渡す（`roles.json` が無い出力先を渡すと `cycle-end` は終了コード 2 で止まる）。
   - `--pushed-sha <SHA>`: `fixes_pushed` のとき必須。review-fix-planning の手順 8 で、この依頼で自分が push して読み戻した完全な SHA（issue-to-pr なら `PUSHED_SHA`）を渡す。再開時は、この依頼の push の記録（`PUSHED_SHAS`、前のセッションの報告・ログなど）を使う。この依頼の計画が投稿した状況コメントと確かめられたときに限り、その記録の `commit` も使える。現在の PR の HEAD をそのまま渡さない。
     - push の応答が失われ、まだ読み戻せていない場合は `cycle-end` の前に [recoverable-failures.md](../../recoverable-failures.md) の (f) に従って remote を照合する。remote が今回の計画の commit なら読み戻し済みとして渡す。操作の前の HEAD のままだと確かめ、review-fix-planning の手順で許される場合だけ push を 1 回やり直して読み戻す。別の HEAD なら再送せず `finish --abort`（条件 3）。
   - このサイクルの判断が `no_fix_needed` なら、finalize.py を呼ぶときに `cycle-begin` が返した `finalize_result_file`（再開時は計画中の `status --run <run_dir>` にも表示）を `--result-file` に渡す。`cycle-end` はその置き場所から結果を読むので `--finalize-result` は不要。指定するなら同じファイルに限る。`finalize_result_file` を `--result-file` に渡せば、finalize が隣の `merge-target.json`（run のディレクトリにある照合先の記録）を読んで base を照合するので、別の結果パスで finalize を実行しない。`--round-dir <dir>` には記録・本文・検証記録を置いたディレクトリ（`ROUND_DIR`）を渡す。
   - finalize が待ち・確認待ちを返したら、[execution.md](../review-fix-planning/references/execution.md) の 3 章に従い、同じ `--result-file` で finalize を続け、終端の結果が書かれてから `cycle-end` を呼ぶ。採用した記録が `no_fix_needed` で、置き場所に待ちの結果があれば、`cycle-end` は `finalize_pending` で拒否し、状態を変えない。
   - `--record-file <file>`: 投稿 helper が失敗し、状況コメントを投稿できなかったと確かめた場合は、投稿しようとした記録の JSON を渡す。
   - `--structural-fix`: 初回調査（`role: initial`）の裁定に基づく構造修正を push したサイクルだけ付ける。追加の調査（`role: additional`）の裁定に基づく修正は構造修正に当たらないので付けない（review-fix-planning の「3. 採否を決める」の 4）。`fixes_pushed` で push の照合を通り、確認表（`REVIEW_DIR/structural-checks/<構造修正の commit の完全な SHA>.md`。[decisions.md](../review-fix-planning/references/decisions.md) の「構造修正の push の前の確認」が置く）の本文にその commit の完全な SHA と、`role: initial` の調査の `result.json`・`verdict.json` の完全パスがあり、その調査が `completed`（停止確認済み）で裁定が `adopt`・`partially_adopt` のときだけ受け付け、push した SHA（`sha`）と構造修正の commit の SHA（`commit`）を起動の状態（`launch.structural_pushes`）に残す。
     - `--structural-commit <SHA>`: 構造修正の commit の完全な SHA（小文字の 16 進数 40 桁）。`--structural-fix` と一緒のときだけ受け付け、省略したら `--pushed-sha` を使う。自己確認による追加 commit で push した HEAD が構造修正の commit と違うときに渡す。その commit がこのサイクルのレビューした HEAD より後で、push した SHA 以前にあること（GitHub の compare で HEAD → commit が `ahead`、commit → push した SHA が `ahead` か `identical`）を照合し、違えば終了コード 2 で拒否する。
     - 条件を満たさなければ記録を書かずに終了コード 2 で拒否するので、確認表の名前・中身を decisions.md の規則と照合して直してから同じ `cycle-end` をやり直す。`--structural-fix` を外してよいのは、その push が構造修正でなかったときだけである。確認表を直せないときは外さずに止まって報告する。
5. `next` が `cycle-begin` なら 1 へ戻る。`finish` なら「終わり方」へ進む。

`cycle-end` が成功したら、planner が `cleanup_roles.py` の exit 0 と retained なしを確認し（role-run が無いサイクルはこの確認を省略する）、消してよいと示した `ROUND_DIR`（および自分の scratch）だけを、AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）で削除する。cleanup が exit 1/2、`roles.json` 不在、`cycle-end` の失敗、記録の取込み待ち・復旧待ちなら、`ROUND_DIR` と role 出力を残し、完全パスと保持理由を報告する。`finish` の `retained` には、loop 自身が作って残した資源のほか、後処理が保持したセッションやレビュアーが申告したパス（`retained_details`）も入る。いずれも role-run の片付け結果ではないので、`retained` が空でも片付けの証拠にしない。

`cycle-end` が返す主な拒否（条件の番号は [最終停止の条件](../../recoverable-failures.md#最終停止の条件) を指す）:

| 終了コード・`stage` | `rejection.cause` | 意味と対応 |
| --- | --- | --- |
| 3 `state` | `order` / `ended` | 計画中のサイクルが無いか、run が終了済み。別の工程が `next` にあればそちらへ進む。終わった run のサイクルはやり直さない |
| 4 `record_missing` | `record` | このサイクルの記録が PR に無く、`--record-file` も無い。finalize の結果は読まない。finalize の待ち・確認待ちは `execution.md` 3 章に従い、置き場所に終端の結果が書かれてから呼び直す。結果に `comment` があれば新しく投稿しない。`no_fix_needed` は finalize.py が投稿する。`fixes_pushed`・`stopped` は計画を完了して投稿し、同じ引数で呼ぶ。投稿 helper の失敗を確認したら `--record-file` を渡す。続けられなければ `finish --abort` |
| 4 `record_inconsistent` | `record` | `--record-file` が壊れているか PR・HEAD・`round` が違う、または記録の整合検査に失敗した。`rejection.errors` の全件を読む。未投稿の記録は、正しいファイルを確認するか、根拠を確認し review-fix-planning の規則で直して、未投稿のまま `--record-file` で渡し直す。自分が投稿した記録は、直す根拠がある場合だけ、同じ規則で直して投稿し直す。他者の投稿、または直す根拠や正しいファイルが無ければ `finish --abort`（未解決の帰属や記録の問題は条件 3） |
| 4 `planning_incomplete` | `record` | planning.json が仮の版のまま、またはこのサイクルの判断の記録と合わない。何も保存されていない。`rejection.errors` の全件を読み、planning.json を完成させて（review-fix-planning の規則。`cycle-end` は書き換えない）、元の呼び出しと同じ引数で `cycle-end` を呼ぶ。`next` には元の引数が含まれないので、そのまま実行しない。PR がマージ済みでも同じ手順で、マージの事実は変わらない。直す根拠が無い、または自分の記録でなければ `finish --abort`（条件 3） |
| 2 `arguments` | `input` | `no_fix_needed` の結果ファイルが置き場所に無い・読めない・形式が違う、`--finalize-result` に置き場所と違うパスを渡した、採用した PR コメントと結果の `comment.comment_id` が一致しない、待ち・確認待ちの結果に `rejection.target` が無い、または `stopped` の結果の PR の `rejection.target`（`kind` が無いか `pull_request`）が示す PR や HEAD が一致しない、`fixes_pushed` の `--pushed-sha` が無い、など。正しい結果が置き場所にあれば `--finalize-result` を省いて呼び直す。無ければ `next_operations` の条件を確かめ、finalize.py の `--result-file` に置き場所を渡して実行した後、同じ `cycle-end` を呼ぶ |
| 4 `pushed_head_mismatch` | `record` | `--pushed-sha` と記録の `commit` が違うか、`commit` が push 前のサイクルの HEAD と同じ。自分の push の記録との照合で SHA の写し違いと分かれば正しい SHA で 1 回。`--pushed-sha` と異なる未投稿の記録の `commit` に誤りがあると確認できたら、push して読み戻した SHA で直し、未投稿のまま `--record-file` で渡し直す。投稿済みの記録の訂正は review-fix-planning の規則で直して投稿し直す。訂正の根拠が無ければ自分の push として保存せず `finish --abort`（条件 3） |
| 4 `pr_not_open` | `pr_not_open` | push の照合先の PR が open ではない。観測した状態を確認し `finish --abort` |
| 4 `pushed_head_mismatch` | `wait` | PR の HEAD が push 前のサイクルの HEAD のままか、記録の commit より前（compare の `behind`）。下の remote 照合で続け方を決める |
| 4 `pushed_head_mismatch` | `head_moved` | PR の HEAD が自分の commit を含まないか、compare で祖先関係を確かめられない（`diverged`・想定外の値）。push を再送せず `finish --abort` し、「終わり方」の自分の commit が含まれない場合へ進む |
| 4 `merge_mismatch` | `wait` | finalize は `merged: true` だが PR が未マージ。マージを再送せず、反映を待って同じ引数で 1 回。まだ未マージならマージ済みと記録せず `finish --abort`（条件 3） |
| 4 `merge_mismatch` | `record` | 別の HEAD がマージされた場合は、このサイクルのマージと扱わず `finish --abort`。finalize が `no_fix_needed` かつ `merged: false` なら、置き場所に誤った結果があったと確かめ、そこにこのサイクルの正しい結果がある場合だけ同じ `cycle-end` を 1 回。直せなければ `finish --abort`（いずれも条件 3） |
| 4 `finalize_pending` | `wait` | `no_fix_needed` の記録に対し、同じ PR・HEAD の finalize が待ち・確認待ちを返した。`cycle-end` は状態を変えずに拒否する。`execution.md` 3 章に従い、終端の結果で呼び直すか、上限・予算に達した場合（条件 1）や必要な確認ができない場合（条件 3）は `finish --abort` |
| 3 `state` | `investigation_unresolved` | 修正の前に処理する調査（`pending`・`launching`・`running`）が起動の状態に残っている（`fixes_pushed`・`no_fix_needed` のとき）。review-fix-planning の 3. の手順で調査を処理して `investigation --mark` で記録してから、同じ `cycle-end` を呼ぶ。起動できない理由があれば `launch_failed` の `result.json` を書いて `--mark ended` |
| 4 `launch_skipped` | `launch` | 修正の前の初回調査の判定（`tally`）を通らずに push した（呼び忘れ・食い違いを補った結果で初めて発火の条件が成り立った、または `tally` を使っている起動で、このサイクルの `tally` の項目も確認済みの一覧も無い）。記録は書かれていない。確認済みの一覧が無い場合だけ、review-verify で作り直してから同じ `cycle-end` をやり直す（作り直せないなら `finish --abort`）。食い違いを補った結果で初めて発火の条件が成り立った場合は、一覧を作り直しても同じ拒否になるので、`next_operations` の `finish --abort` で異常として閉じる |

拒否では `run.json`・`cycle-<n>.json` を書き換えない。`cause: wait` ではサイクルを閉じず、run の結果も決めない。`rejection.next_operations` の `when` を満たす操作（待つ、finalize.py の再実行など）を行ってから、同じサイクルの `cycle-end` をやり直す。cause だけを見て繰り返さない。

- **push の remote 照合（`pushed_head_mismatch`・`wait`）**: `rejection.errors` にある push 前の HEAD・記録の commit・`--pushed-sha`・PR の HEAD・`comment_id`（投稿済みか）を読む。remote は `gh api repos/<owner>/<repo>/git/ref/heads/<head_ref>`（`head_ref` は PR の `head.ref`。コマンドは `errors` の `remote_command`）で読み、親 checkout の `origin` は使わない。
  - remote が記録の commit なら push は届いている。再送せず、間をおいて同じ引数で `cycle-end` を 1 回。
  - remote が読み戻し済みの `--pushed-sha` と異なる場合は、push 前の HEAD に戻った場合も、読み戻し後の別の変更と扱う。記録が未投稿でも再送せず、`head_moved` と同じ扱いで `finish --abort`（条件 3）。
- finalize の待ち・確認待ちの復旧は [execution.md](../review-fix-planning/references/execution.md) 3 章の「待機と打ち切り」「待機を打ち切る停止と復旧」に従う。

## 終わり方

ループの結果は `finish` の `result` で確認する。`cycle-end` の `outcome` はサイクルの結果であり、ほかの push が重なった場合は run の結果と異なる。

| run の結果 | 意味 |
| --- | --- |
| `no_fix_needed` | 修正不要を確かめ、マージと関連 Issue の更新まで終えた |
| `stopped` | 権限・環境・外部の具体的な障害で止まった（`stop_reason`） |
| `fixes_pushed`（`ended_by: cycle_limit`） | 修正を push したが、サイクルの上限に達した。マージしていない。延長の有無と前後の上限は `status` の `cycle_limit` で読む（[records.md](references/records.md) の 3.3 節）。上限は `cycle_limit` と `launch` がある run では起動全体の消費（引き継いだサイクル + この run のサイクル数）で判定し、旧 run は今までどおり `options.max_cycles` で判定する。`finish` で閉じ、作り直さない。上限に達した run からの `start --continue-from` は `cause: limit` で拒否される（条件 1）。上限を変えられるのは利用者が明示的に新しく起動するときだけ |

- `next` の `finish` を実行する。ロックを解放し、要約を返す。
- サイクルの途中で続けられなくなったとき（全レビュアーの失敗、計画を実行できない障害など）は、`finish --run <run_dir> --abort "<permission|environment|external>: <具体的な障害>"` で終える。理由には改行・日本語を含めてよい。分類と理由を合わせて `--abort` の 1 つの値として渡す。
- `--abort` の有無で `finish` が拒否されたときは、`rejection.next_operations` のうち意図した終わり方に合う候補を使う。途中で止めるなら `requires_input` に従って `--abort` に具体的な理由を渡し、結果が決まった run を閉じるなら `--abort` を付けない。止めずに続ける候補は `finish` とは別に扱う。
- 終わった run が持つロックの解放には、「止まったとき」の照合を先に行う。`finish`（`ended`）または `recover`（`abandoned`）の `completed_release: true` は、run の状態・結果を変えず、残っていた自分のロックの解放と記録の回収を完了したことを示す。サイクルをやり直す必要はない。
- `finish` の終了コード 7（`resources`）は、runner の試行の停止を確認できない資源があることを示す。ロックは保持される（「止まったとき」）。

**ほかの push があった場合**

- `cycle-end` が `foreign_head` に SHA を返したら、自分の push の後に別の push が入っている。サイクルは `fixes_pushed` で、`planning.commit` は自分の push のまま。PR の新しい HEAD は `planning.foreign_head` に別に残る。run は `stopped`（`ended_by: outcome`）で、`next` の `finish` で閉じる。同じ run で新しい HEAD をレビューしない。
- 自分の commit が PR の HEAD に含まれない場合は、`cycle-end` は状態を書かずに拒否する。push を再送せず `finish --abort` で閉じる。未公開の自分の commit はローカルの branch に残っていることを確認し、その SHA を報告する。必要な修正は新しい run で外部の HEAD の上にやり直し、古い commit を force push しない。
- 単独起動では、どちらの場合も、PR の timeline や commit の作者から外部の HEAD の出所を確認でき、利用者が取り込みや続行を禁じておらず、間をおいて PR を読み直しても HEAD が変わらず、残りのサイクルが 1 以上の場合だけ、下の手順で新しい run を始めて外部の HEAD をレビューし直す。外部の変更を上書きせず、自分の成果に数えない。出所・安定・帰属を確かめられなければ終える（条件 3）。issue-to-pr の run ではこの続け方を使わず、[issue-to-pr の 5 章「`--merge` のとき」の 4](../issue-to-pr/SKILL.md) に従い、PR の HEAD が `PUSHED_SHA` と一致しなければ採用しない（条件 3）。

**base の競合と、計画・最終化の停止**

- `cycle-end` が `follow_up: base_conflict` を返したら、待ちではなくサイクルが `stopped` で終わっている。finalize を繰り返さず、`finish` で閉じて [base-conflict.md](references/base-conflict.md) の手順へ進む。
- base を取り込むのは、競合で停止し、読み直した PR が `CONFLICTING` であるなど、base-conflict.md の条件を満たすときだけとする。単独起動では、停止した工程（`cycle-begin`・最終化）にかかわらず、取り込みの前に閉じた run の `status --run <run_dir>` の `cycles_remaining` を確かめる。0 なら取り込まない。取り込みの merge commit をレビューする新しい run を始められないためである。取り込んで push したら、`--base-merge` を付け、下の手順で新しい run を始める。取り込みは同文書の 1 節の回数の上限にも従う。
- 単独起動で base-conflict.md の手順から新しい run を `start` するときは、base の取り込みの有無にかかわらず、同文書が示す元のオプション（必要なら `--base-merge` も）に、下の「同じ起動の中での作り直し」の `--continue-from <前の run_dir>` と `--failure-signature` を足す。同文書の 1 節・10 節にある「最初の run と同じオプション」の指示より、単独起動ではこの項目を優先する。
- 判断の記録が `stopped` なら、同じ run の中で計画を続ける経路は無い。`finish` の後、`stop_reason` の分類と内訳を下の表で確認する。待ち・競合以外で finalize が `stopped` なら、`stop_reason` と `blocked_by`（`head_moved`・`record_changed`・`ci_failed` など）を読んで原因に合う続け方を選ぶ。同じ入力を機械的に繰り返さない。

| 停止の内訳 | 司令塔が確かめること | 続け方 | 終える理由（条件） |
| --- | --- | --- | --- |
| `permission: 1回枠を消費済みで追加レビューの認可が無い（…）` | 利用者が追加レビューを認可したか。同じ push 済み HEAD の予約が残るので、認可やサイクルの追加だけでは再開できない（[review-fix-planning の手順 7](../review-fix-planning/SKILL.md)） | 予約を保ったまま実行できる手順があると確かめた場合だけ、新しい run を始める | 2（人の認可が要る）、4（予約を守れない） |
| その他の `permission:` | 必要な権限・認証を人の操作で得られたか | 人の操作が済んだと確かめてから新しい run を始める | 2 |
| `environment:` | コマンド・入力・道具の不足などを、この依頼の範囲で直せるか | 直して再検証できたら新しい run を始める。`--failure-signature` は原因の分類に基づける | 直せなければ 4。同じ原因が無進捗で続けば 1 |
| `external:`（一時的な API の失敗・反映の遅れ） | 読み直して解消したか | 解消したら新しい run を始める | 1（上限・予算） |
| `external:`（ほかのセッションの変更・PR の状態の変化・記録の食い違い） | 出所・帰属・安定を確かめられるか | 「ほかの push があった場合」と同じ続行条件を満たすときだけ新しい run を始める | 3 |

**同じ起動の中での作り直し**

- 作り直す前に、[issue-to-pr の 5 章の 6](../issue-to-pr/SKILL.md) の「新しい run」と同じく、終わった run の最後のサイクルの finalize の結果とその隣の試行の記録（`.attempts.json`）を読み、投稿の成否が不明なら PR のコメント一覧で同じ `round`・HEAD の自分の記録を読み取りで探し、確認できなければ作り直さない（条件 3）。単独起動では、前の run を閉じてロックが解放されたことを確認し、`status --run <run_dir>` の `cycles_remaining` が 1 以上の場合だけ、元のオプションに `--continue-from <前の run_dir>` と `--failure-signature <分類>:<対象>:<要点>` を必ず足して `start` する。`--max-cycles` は残りの枠ではなく元の指定のままにする。2 つの引数は利用者のオプションではなく、司令塔が渡す内部の文脈であり、「起動」の「オプションを足さない」の例外である。`--failure-signature` には前の run を閉じた原因を、[recoverable-failures.md の「上限」](../../recoverable-failures.md#上限) の書式（1 行、空白なし）で渡す。利用者が新しく起動した依頼には前の run を引き継がない。
- `--issue-number` 付きで issue-to-pr から呼ばれた run では `--continue-from` と `--failure-signature` を使わず、`loop_args` にも足さない。issue-to-pr の 5 章の 6 に従い、そちらの `loop-chain` で上限を数える。
- `start` の `next` へ進む前に `same_failure` を読む。`mechanical_retry_exhausted` が真なら、同じ入力・同じ手段の機械的な再試行を重ねず、[recoverable-failures.md の「上限」](../../recoverable-failures.md#上限) に従って別の是正を評価する。
- `--continue-from` なしの `start` の `notes` に同じ PR の未マージの末尾の run が出たら、この依頼の run か照合する。同じ起動の中の作り直しだったと確認できた場合は、いま作った run を `finish --abort` で閉じ、ロックの解放を確かめ、引き継ぐべき前の run を `--continue-from` に渡して始め直す。新しい依頼なら `notes` だけを根拠に引き継がない。

## 止まったとき（中断・再開・回収）

失敗を直して続けるかは [.agents/recoverable-failures.md](../../recoverable-failures.md) に従う。復旧できる失敗は上限の中で直し、止まるときは [最終停止の条件](../../recoverable-failures.md#最終停止の条件) の番号と具体的な根拠を記録する。以下の「条件」の番号はこのリンク先を指す。

- **再開**: `status --run <run_dir>`（PR しか分からなければ `status <PR>`）で状態を読む。`status <PR>` で見つけただけの run を自分のものとみなさない。この依頼で保存した `start` の出力と照合し、その run がロックを持つと確かめてから `next` に進む。計画中なら「サイクル」の手順で `cycle-end` の引数をそろえる。状態は `<review_dir>/loop/` にあり、会話の記憶に頼らない。保存済みの `options.hold_action`（旧 run の null を含む）を維持し、新規起動の既定値で上書きしない。
- **`status` の `lingering_lock`**: `ended`・`abandoned` の run では `next` は `null`。その run のロックが残っていれば、持ち主と解放を完了させる操作、その条件が `lingering_lock` に入る。下の `lock_stale` と同じ照合を行い、一致したときだけ `lingering_lock.operation` を実行する。一致しなければ解放せず、持ち主を報告して止まる（条件 3）。終わっていない run でも、ロックを持たなければ `next` は `null` になる。`lock_owner`・`owns_lock` を確認し、その run に書き込みの操作をしない。

**起動・ロック・状態遷移・終了の拒否**: 標準出力の `rejection.cause` で対応を分ける。`target` と `errors` の全件で対象と理由を確かめ、`preserved` と `history` で保全したものと試した手段を確認する。次に取れる操作は `next_operations` から `when` を満たすものを選び、`requires_input` があれば確かめた事実を渡す。`state_next` は保存した状態から見た進行先であり、拒否の原因に対する操作ではない。そのまま実行しない。

- **`input`・`config`**: 利用者の元の指定と照合する。司令塔の組み立ての誤りなら指定どおりに直して同じ操作を 1 回やり直す。指定どおりの拒否なら、指定を変えず理由を利用者に伝えて止まる（条件 4）。ただし、廃止した `--config` で始めた自分の旧 run は続けられない。`next` の `finish --abort` で閉じてから、今の起動手順に従って `start` し直す（旧 run にも `status`・`finish --abort`・`recover` は使える）。
- **`github`・`git`**: 拒否された操作が状態を書いておらず、ネットワーク・5xx・rate limit・タイムアウトなど一時的な原因だと確かめた場合だけ、[上限](../../recoverable-failures.md#上限) に従って間をおいて同じ操作を 1 回やり直す。認証・権限の拒否は迂回せず、人の操作が必要なら止まる（条件 2）。
- **`wait`** はサイクルを閉じず、[サイクル](#サイクル)の拒否の表で該当する条件と次の操作を確認する。
- **`order`**: 正しい順序に戻る `next` があれば実行する。`next` が `null` で、`next_operations` に計画を進める候補があれば、計画中であることを確かめてから review-fix-planning の計画を最後まで進め、判断の記録を投稿する。「サイクル」の手順に沿って必要な `--role-run`・`--round-dir`・`--record-file` をそろえる。finalize を実行する場合は `status --run <run_dir>` の `finalize_result_file` を `--result-file` に渡してから `cycle-end` を実行する。その際は、`status --run <run_dir>` の `next`（拒否の出力の `state_next` と同じ `cycle-end --run <run_dir>`）に「サイクル」の手順 4 で必要な引数を足して実行する。`finish` の `--abort` の要否は「終わり方」に従う。`reconcile` が照合対象外の run を拒否したときは `status --run` で状態を読むだけにする。
- **`not_owner`（ロックが無い）**: `status --run` で状態を確かめる。run が `ended`・`abandoned` でロックが無ければ、解放済みと記録して続ける（issue-to-pr では `loop-chain` の記録、新しい run、または最終報告へ進む）。終わっていないのにロックが無ければ、その run を操作せず、所有を確認できないことを報告して止まる（条件 3）。
- **`lock_stale`**: `rejection.lock` と持ち主の `status --run` を読み、その run が終了済みでまだロックを持ち、run ID・`run_dir`・PR がこの依頼で自分が保存した `start` の出力と一致することを確かめる。この条件を満たしたときだけ `next_operations` が示す `finish --run`（`ended`）または `recover --run`（`abandoned`）で解放を完了させてから続ける。解放の出力が `completed_release: true` なら、拒否された元の操作（`start` など）を利用者の元の指定どおりに 1 回やり直す。一致しないか確認できなければ、解放せず持ち主を報告して止まる（条件 3）。
- **`lock_other`**: `rejection.lock` と持ち主の `status --run` を読み、持ち主の run ID がこの依頼で保存した `start` の出力と一致し、その run がロックを持つと確かめたときだけ、その run の `status` の `next` で続けるか閉じる。終了済みに変わっていれば `lingering_lock` の条件を確かめ直す。自分の run と確認できなければ解放も上書きもせず、持ち主を報告して止まる（条件 3）。
- **`ended`**: 拒否された操作を繰り返さず、`status --run` で状態とロックを確かめる。終了済みでロックが残っていれば `lingering_lock` の手順に従う。
- **`pr_not_open`・`limit`**: 手動のマージ・close など観測した PR の状態（`state`・`merged`・`merged_at`）、または利用者が明示した上限（条件 1）を記録して終える。`next` に `finish --abort` があれば、それで自分の run を閉じる。PR を開き直したり、上限を越えて続けたりしない。
- **`saved_artifacts`（`cycle-begin` の `reuse`）**: サイクルはまだ作られていない。`next` の `finish --abort` を実行する前に、次の順で復旧を試みる。
  1. 対象の PR・HEAD・固定版・担当と停止、ロックの所有、試行と成果の帰属、残り予算と消費済みサイクルを確認する。既に成功観測が結び付いたか同じ保存名の対が照合済みの成果に置き換わっていれば `cycle-begin` をやり直す。中断前の run で `review` による再開や `after_run` の再試行が可能な場合は、下の条件と上限に従って回収前に行う。`recover` 後は手で `attach-runner` を呼ばない。
  2. 固定版の現 HEAD で一次 inspect 担当の agy・Muse の成功記録と本文・候補一覧が対応し、`runner` の観測だけが欠けた場合は `cycle-begin --run <run_dir> --replace-unobserved '<確認した停止・所有・予算と取り直しの根拠>'` を実行する。元の試行と成果を保全し、`review.replacement_reason` と `replacement_copies` で根拠・保全先・ハッシュを確認する。過去 HEAD、自己レビュー、fallback、担当やハッシュの不一致、失敗観測には使わない。
  3. `next` の通常の `review` で取り直す。再利用せず、同じ一次担当の新しい対を受け付け、固定版と保存済み全件の照合を通してから計画に進む。照合を省いたり、成果を手で収集対象から外したりしない。拒否されたら新しい観測を基に[共通規則](../../recoverable-failures.md)で別の是正を試す。
- **`record`**: `cycle-begin` で拒否された記録が、この依頼で自分が投稿した状況コメントと確かめられたときだけ、review-fix-planning の規則で直して投稿し直し、`cycle-begin` をやり直す。他者の投稿か、作り直す根拠が無ければ、`next_operations` の `finish --abort` で自分の run を閉じ、問題を報告して止まる。同じ記録を読む新しい run を始めない（記録を監査できなければ条件 3）。`reconcile` で finalize の結果・コメント・PR の HEAD・時刻が元のサイクルと食い違ったときは、照合済みとせず、観測した値を報告して止まる（条件 3）。
- **`resources`**: `cycle-begin` が finalize の置き場所に既存のファイルなどを見つけた場合は、新しいサイクルを作らない。既存のものは上書き・削除せず、`next` の `finish --abort` で run を閉じ、パスを報告する。それ以外で `next` が `recover --run` の場合は、停止を確かめた事実を `--operator-confirmed-stopped` で渡す。確認の手順は下の「レビュー・修復の中断／停止未確認」に従う。停止を確かめられなければ、ロックと資源を残して止まる（条件 3）。
- **`record_unreadable`・`lock_unreadable`・`internal`**: 記録を手で直したり作り直したりせず、パスと理由を報告して止まる（条件 3）。`internal` では候補にある読み取り専用の `status --run` で状態を確かめ、失敗した書き込みの操作を重ねて実行しない。

- **レビュー段階の `details.rejection`**: `scope` で操作だけの拒否か復旧が必要かを区別する。`target` と `errors` の全件で対象と原因を特定し、`preserved` の成果・診断・ログへのパスと `history` の試行履歴を確認する。`next_operations` は操作の条件と効果を示す。実行するコマンドは `next` を使い、`requires_input` を満たすまで実行しない。
- **必須照合の停止・全員の失敗**: 照合で止まった場合は `not_rerun`（全員の失敗では `remaining_means` の `rerun` 内）や `errors` を読む。全員の失敗では `remaining_means` の再実行・修復・割り当て内 fallback・割り当て外の担当について、使ったか、使えないならなぜかを確かめる。残る手段が無ければ、[最終停止の条件](../../recoverable-failures.md#最終停止の条件) の該当番号と具体的な根拠（同じ失敗を解消できないなら 1、人の認証・承認が必要なら 2、明示された割り当てを守る限り手段が無いなら 4、成果の帰属を確かめられなければ 3 など）と、保全した成果を記録し、`next` の `finish --abort` で閉じる。終了コードだけで条件を決めない。
- **レビュー・修復の中断／停止未確認**: `interrupted_review`（出力はあるが結果が無い）、`interrupted_repair`（修復の `started` の記録か probe の目印が残る）、`resources`（`held` など）、停止・結果が未確認の `after_run` では、該当する runner・レビュアー・修復を実行した `loop.py`・修復コマンド・probe・後処理の停止を確かめる。
  - 修復の停止を確かめるときは、まず、その run で `repair` を実行した `loop.py` のコマンドが終わったことを、そのコマンドを起動したツールが返した終了コードか、終了コード付きのバックグラウンドの完了通知で確かめる。`loop.py` は子とは別のプロセスグループで動き、子が終わった後も結果を保存したり次の probe を起動したりする。子のグループが空でも `loop.py` の終了の根拠にしない。`status` の `next` が `recover` でも、この確認の前に `recover` を呼ばない。そのコマンドの終了を確かめられなければ、ロックと資源を残して利用者に報告し、止まる（条件 3）。終了を確かめたら `status --run` で状態を読み直す。
  - 結果の無い修復や probe の停止確認を求められたら、CLI の標準出力にある最上位の `rejection.errors[]` を読む。`review`・`repair`・`finish` と、`--operator-confirmed-stopped` を付けていない `recover` は、対象の `process`（`command` は修復の記録、`probe` は担当の probe）、`repair`（修復の種類）、`agent`（起動した担当）、`started_at`（開始時刻）、`process_group`（プロセスグループの番号）を返す。
  - `repair` が `forward_env` の項目は、子コマンドも probe も起動しないので `process_group` は常に `null` になる。その項目では `loop.py` の終了だけを確かめ、グループ番号を探したりグループの停止を確認したりしない。ほかに停止確認が必要な対象があれば、その確認は省略しない。
  - `forward_env` 以外の項目で `process_group` が `null` なら、`run.json` の `notes` にその起動のグループ番号がないか確かめる。どちらにも番号がなければ対象を特定できないので、ロックと資源を残して利用者に報告し、止まる（条件 3）。時刻などから候補を推測せず、候補が見つからないことを停止の根拠にしない。
  - グループ番号を特定できた項目は、起動時と同じ環境で、そのグループに生きているメンバーがいないことを次の方法で 2 回続けて確かめる。
  - `pgrep -g <番号>` が終了コード 1 で標準出力・標準エラーともに空なら、該当するプロセスは見つかっていない。終了コード 1 は該当なしを示す正常な結果で、終了コード 2 以上や診断が出た場合は停止の根拠にしない。終了コード 0 ではゾンビの PID も表示されるので、表示だけでは生きているか判断しない。
  - `pgrep` の代わりに、または表示されたプロセスの状態を判別するために、`ps -eo pid,pgid,stat` で `PGID` がその番号の行を調べる。`STAT` の先頭が `Z`（ゾンビ）または `X`（終了済み）なら、`ps -eL -o pid,lwp,pgid,stat` でスレッドも調べ、`Z`・`X` 以外のスレッドが残っていなければ停止済みとして扱う。`Z`・`X` 以外のプロセスやスレッドがあれば未停止とする。`ps` が失敗したり、権限不足などで対象を観測できなかったりした場合は、表示されなくても停止を確認したことにはしない。
  - 修復コマンドの子孫が資格情報を引数に持つことがあるため、この手順では引数を表示するオプション（`pgrep` の `-a`、`ps` の `args`・`cmd`・`command` など）は使わない。

  停止を確認できない間は、ロックと資源を残し、完全パスと理由を利用者に報告して止まる（条件 3）。確認したら `next` の `recover --run <run_dir>` に `--operator-confirmed-stopped` でその事実を渡す。修復の確認では、`loop.py` の終了の根拠と、対象のグループを観測した結果（`forward_env` の項目では子を起動しないこと）を含める。記録した資源だけを回収して中断した run を `abandoned` にする。同じ run で起動し直してはいけない。元の試行と成果を保全して、同じ PR の新しい run で照合をやり直す。`issue-to-pr` では `merge-loop.md` の作り直しの条件と履歴の引き継ぎを守る。拒否されたら上の `saved_artifacts` に従う。
- **`review` の後処理の失敗（`after_run`）**: `next` が `review` なら、レビュアーは起動せず、後処理だけを 1 回やり直す。既定の `attach-runner` だけを実行したことが記録され、全試行と後処理の停止を確認でき、競合ではないと判別できる失敗で、回収前の `result.json` を読める場合だけ案内される。元のレポートは `after_run_attempts` に残る。任意の後処理コマンド、観測値の競合、原因不明、結果を読めない場合、またはやり直し後の失敗では重ねて実行しない。`details.rejection` の `state`・`stop_confirmed`・ログのパスで状況を確かめ、`next` が `recover` なら上の手順に従う。
- **`review` の終了コード 4（`head_moved`）**: `cycle-begin` の後に PR の HEAD が動いた。`next` のとおり `finish --abort` で止め、新しい run を始める。
- **`review` の終了コード 5（`runner`）**: runner がレビュアーを起動できなかった。何も起動していなければ `next` は `review` で、原因（agent-runner の設定、入れ子の起動など）を直してからやり直す。出力が残っているときはレビュアーを起動し直さず、`details.rejection` を読み、停止の確認を添えて `next` の `recover` に進む。
- **最終化の停止**: finalize.py が `stopped`（CI の完了待ち、mergeable の計算中、一時的な API の失敗など）で終わり、同じ HEAD のまま原因が解消したら、`cycle-end` に渡した `--round-dir` の記録・本文・検証記録で finalize.py を再実行する（`.agents/skills/review-fix-planning/references/execution.md` の 3 章。手動マージ済みでも Issue の更新だけを行う）。`blocked_by: base_conflict` のときは、待っても解消しない base との競合なので finalize を再実行せず、[base-conflict.md](references/base-conflict.md) の手順に進む。新しい commit が push されたら、新しい run を `start` から始める。
- 他の run のロック・資源・worktree を消さない。glob や `rm -rf` で推測して消さない。

## 監視

`review` は、全レビュアーの終了と停止の確認まで戻らない（役割の期限に停止の猶予を足した時間。雛形の `inspect` は 2700 秒（45 分））。`monitoring-long-tasks` に従う。

- 完了通知のあるランタイム（Claude Code の `run_in_background` など）は、`review` をバックグラウンドで実行し、終了コード付きの通知を待つ。
- 完了通知の無いランタイム（Pi など）は、前景で実行する。期限は runner が守る。
- stall は、`cycle-<n>.json` の `review.output_dir` の下のログの更新時刻で判定する。再実行の間（`review.rerun` があり、その `batch` が無い）は `review.rerun.output_dir` の下を見る。1 回目の出力は、失敗の原因を分類できなかったり、診断を保存・確認できなかったりすると `retained` のまま残るので、再実行の stall 判定には使わない。10 分間隔の確認で 2 回続けて変わらなければ stall を疑い、プロセスを止めずに利用者へ報告し、ターンを終えずに待ち続ける（期限は runner が守る。stall の報告を、利用者の応答を待つ停止にしない）。
- 計画の工程はあなた自身の作業である。その中で起動する `run_roles.py` の待ち方は review-fix-planning に従う。

## 最終報告

- PR の URL、run ID、`<review_dir>/loop/<run_id>/` の完全パス
- base-conflict.md の手順で再開した場合は、すべての run ID と run のディレクトリ、各取り込みの merge commit の SHA と remerge-diff のログの完全パス、つなぎ・追随で直した箇所
- start 時点の Herdr ペイン名更新結果（`run.json` の `herdr_pane` の `state`。`skipped`・`failed` は `reason` も）。Issue 起点の終了時の更新結果とは区別する
- サイクルごとに: HEAD、レビューの `mode`、レビュアーごとの状態・実際の担当・モデル、判断の記録（round とコメントの URL）、結果、push した commit
- `status` を補って受け付けたレビュアーと、照合に使った実行記録の完全パス（サイクルの記録の `review.reviewers[]` にある `supplemented.status.run_record`）
- 失敗した担当の診断のパスと試行ごとの原因の分類（`cause`）。保存できなかったときは理由（`diagnostic_error`）
- 起動前の設定不足の修復をしたとき: `run.json` の `repairs` の修復ごとの方法・状態・終了コードと、再実行した担当。`setup_pi_superagents` の記録の `rewrote_all_tiers` が真なら（`succeeded` のとき）、「全ランチャーの tier 設定をリポジトリの定義で置き直した。既存スクリプトは差分があった設定だけを `.bak.<日時>` に退避した（差分が無ければ退避しない）」と書く。`probe` の目印が残っていれば、その担当の probe の結果を受け取らずに止まったことも書く。修復できなかった担当は `next_action`
- 最終の結果、`ended_by`、マージしたか、`stop_reason`
- 関連 Issue は、finalize の結果に含まれる、更新後に観測した state を書く。GitHub 側の自動 close を含め、Issue が閉じたことを要件が完了したことの証明として扱わない（要件の評価は review-fix-planning の記録に従う）
- 残した資源（`retained`）の完全パスと、回収の操作。原因を分類できなかった失敗のログを含む出力先も書く。`retained_details` は各項目のパス・理由・出所を書く。`source: after_run` は後処理が保持を報告したもの（既定の後処理の出力から保持を確認できなかった場合は、その stdout のパスと確認できなかった理由）、`source: reviewer` はレビュアーの申告で、後処理で保持・回収を確認していないもの。loop はこれらのパスを回収対象にせず、残した出力やセッションを削除するのは利用者。planner の role-run cleanup の exit・retained（role-run が無ければその旨）、`cycle-end` 後に削除した scratch も別に書く。`finish` の `retained: []` を role-run の片付けの証拠にしない
- 所要時間（全体とサイクルごと）
- **未マージで終わる起動**（`fixes_pushed`（`ended_by: cycle_limit`）、マージしていない `stopped`、ループのエラー）では、上に加えて次を書く。値は記録と helper の出力から読み、会話の記憶から書かない。読めない項目は推測で埋めず「未確認」と理由を書く。`ROUND_DIR`（`round.json`）は `cycle-end` の後に消えるので使わない。採否の内容は、サイクルの記録（`cycle-<n>.json`）の `planning.comment_id` が指す PR の判断の記録（review-fix-planning の `review_records.py` で読む）と `planning.verified_file` から読む。
  1. **起動と run・レビューの回数:** `status --run` の `launch` の `id`・`runs`・`cycles_consumed`・`valid_reviews`・`required_streak`、run ごとのサイクル数。issue-to-pr では `loop-chain-status` の `cycles_used` と、`loop-chain` の `runs`（連鎖に記録した run の一覧）も使える
  2. **報告対象のレビュー:** `launch.reviews` の最後の項目（`run_id`・`cycle`・`head`）。3〜5 はこのレビューのサイクルの記録から読む。`launch.reviews` が空なら「報告対象のレビューなし」とし、3〜5 は「未確認（有効なレビューなし）」
  3. **必須の指摘の種類:** 必須の Fix（`required` の判断 ID）を、[records.md](references/records.md) 3.2 節の「追加の調査」の対応付け（判断 ID の `sources` を、そのサイクルの確認済みの一覧の `findings[].sources` と照合して `V-<n>` にし、調査の `findings_map` の（`cycle`・`head`・`finding`）で種類に対応付ける。同じ判断 ID が以前のサイクルで対応付いた種類も引き継ぐ）で種類に対応付け、調査の `kind`・`n` を添える。まとめるのは、その調査の `verdict.json` でその種類の `classes[].decision` が `adopt`・`partially_adopt` で、`applies_to_head.findings` の所見が `yes` の種類だけ（`defect_classes[].description` の名前で書く）。それ以外（対応が無い、採用されていない、所見が `no`・`unknown`・無い）の必須の Fix は「未分類」として分けて書く（所見が `no` ならその旨も）。採用されなかった分類は「調査時点（HEAD `<sha>`）の分類（裁定: `<decision>`）」として分け、今の残件の種類にしない
  4. **Skip の件数:** 報告対象のサイクルの `planning` の `state` 別の件数のうち `skip`
  5. **前のサイクル由来の件数:** 必須の Fix の `reason` に書かれた起因（「`<SHA>` 起因」「前のサイクルの列挙から漏れた」など。[根本原因の調査](../review-fix-planning/references/root-cause-investigation.md) 7.2 節の `fix_origin` と同じ数え方）で「前の修正に由来」「取りこぼしに由来」「その他」を数え、決められないものは「未確認」に数える。報告対象のレビューを含む調査の `fix_origin` と食い違えば両方を書く
  6. **調査:** `launch.investigations[]` ごとの `state`・対象の `head`・`result.recommendation`・`verdict.decision`。`completed` 以外は `status_reason`（`cancelled` は `cancel_reason`）。`result.result_file` があれば、その `unverified` を「未確認の事項」として書く。1 件も無ければ「未実施」と理由（`required_streak` が 3 に届かない、など）
  7. **構造修正:** `launch.structural_pushes` の SHA。無ければ「なし」
  8. **上限と延長:** `status` の `cycle_limit` の `effective`・`consumed`・`remaining`。延長があれば `before` → `after`、根拠（`extension.structural_sha` と `fixes` の ID）、`extension.pending` の確認と理由。無ければ `not_extended_reason` と、`declined` なら `declined.reason`。延長済みで直近の判断が `already_extended` のときは、成立した延長と分けて書く。理由の文は要約せず原文のまま写す
  9. **未レビューの修正の HEAD:** 同じ起動の run・サイクルを新しい方からさかのぼり、最後の `planning.commit`（null でないもの）を取る。それより後の push は、この依頼の push の記録（issue-to-pr の `PUSHED_SHAS`、この依頼が投稿した状況コメントの `commit`）で照合できたときだけ使い、今の PR の HEAD で補わない。その SHA が `launch.reviews[].head` にあれば「採否済み」、その SHA のサイクルの `review.reviewers[]` に `accepted` があるか `review.reused` に照合済みの成果があれば「レビュー成果あり・採否未完了」、どちらでもなければ「未レビュー」、読めなければ「未確認」
  10. **次に試す是正:** 司令塔の判断と明記し、根拠（調査の推奨・裁定、issue-to-pr では `loop-chain` の出力の `same_failure.history` の適用済みの是正と結果）を添える。前に渡した `--next-means` を使うときは、入力であることを書き、連鎖の記録（`planned_next_means`）から読む
  - **公開できる要約:** 1〜10 を、ローカルのパス・依頼や返答の原文・ログを含めずに書いたもの（SHA・件数・状態・ID・分類の名前は載せてよい）。調査に由来する詳細は [根本原因の調査](../review-fix-planning/references/root-cause-investigation.md) 8 章の範囲に限る。単独起動では PR に投稿しない（PR への書き込みは状況コメントと最終化だけ）。issue-to-pr は実行記録に載せる（[issue-to-pr](../issue-to-pr/SKILL.md) の 5 章「`--merge` のとき」の 8）

## 記録

loop の記録の形式・置き場所・終了コードは [references/records.md](references/records.md) にある。記録は進行と参考データの索引で、レビュー・確認・判断の中身は既存の成果（レビューファイル、`findings/`、`verified/`、判断の記録）をパスと SHA-256 で参照する。

起動（同じ依頼を進める run の並び）の状態は `run.json` の `launch` にあり、`status --run` の `launch` で読む。起動の識別（`id`・`runs`）、通算の有効なレビュー回数（`valid_reviews`）、必須の Fix の連続の回数（`required_streak`）、予算上の消費の回数（`cycles_consumed`）、調査の状態と対象の HEAD（`investigations`）、裁定、構造修正の push の SHA（`structural_pushes`）を、両入口から同じ形で読める。単独起動の作り直し（`--continue-from`）と issue-to-pr の作り直し（`--launch-from`。issue-to-pr が渡す内部の文脈）で引き継ぎ、利用者が新しく起動した依頼は新しい起動になる。形と境界は [records.md](references/records.md) の 3.2 節。

## ランタイムごとの違い

- **起動**: Claude Code は `/pr-review-fix-loop <PR> ...`、Pi は `/skill:pr-review-fix-loop <PR> ...`。そのほかのランタイムは、このスキル（`.agents/skills/pr-review-fix-loop`）を明示して呼ぶ。
- **`disable-model-invocation: true`**: Claude Code がモデルの判断でこのスキルを起動しないようにする設定。ほかのランタイムでも、本文の「明示的に起動したときだけ使う」を守る。issue-to-pr が `--merge` で呼ぶときは、Skill ツールで起動できないので、親の main worktree のこのファイルを読んで従う。
- **`--controller-model`**: 現在のモデルは [.agents/review-records.md](../../review-records.md) 3 章の「司令塔のモデル」の表の方法で得る（Pi は pi-model-name で `PI_PROVIDER` と `PI_MODEL` を確かめる。agy は利用者が伝えた slug だけを使う）。得られなければ省き、設定や過去の記録から推測しない。
- **司令塔の登録と自己レビュー**: この項目を issue-to-pr・issue-followup-after-merge から参照する定義元とする。
  - `check-options`・`start` は、`.agents/scripts/controller_runtimes.py` に登録していない司令塔（`stage: arguments`）と、司令塔自身の自己レビューに対応していない司令塔への `self-review` の `self` の割り当て（`agents`・`fallback` のどちらでも。`stage: config`）を、終了コード 2 で拒否する。どちらも PR・ロック・run を作る前に止まる。
  - 司令塔の runtime 名の写し違いなら、正しい名前で 1 回やり直す。未登録の司令塔は、登録と対応（review-records 3 章の「新しい司令塔を足すとき」）が要るので、自分で登録せずに理由を伝えて止まる（[最終停止の条件](../../recoverable-failures.md#最終停止の条件) 4）。
  - 自己レビューに対応していない司令塔では、担当を自分で変えず、自己レビューの担当を外部担当にした再開のコマンドを案内して止まる（条件 4）。作り方: 利用者が `--assign self-review=...` を指定していれば、その指定を `--assign self-review=<外部担当>` に置き換え、指定していなければ `--assign self-review=<外部担当>` を足す。`loop.py` は同じ役割の `--assign` を 2 回受け付けないので、元の指定を残して足すと再開のコマンドは拒否される。
  - 自己レビューに対応した司令塔（登録の `self_review` が真。agy もこれに当たる）は、`self-review = self` のまま `start` する。司令塔自身の自己レビューは、review-fix-planning の [execution.md](../review-fix-planning/references/execution.md) の 2 節のとおり、pr-review の `prepare --self-review-planning` で行う。単独の `/review-fix-planning`・`/pr-review` も登録済みの司令塔に対応済みである。単独の `/review-fix-planning` は開始時に `controller_runtimes.py resolve` で登録とモデルを確かめ、単独の `/pr-review` は `--request` を付けない prepare で行う（agy を含む）。
  - 外部担当の agy・Muse の成果の必須照合（「サイクル」の受け入れ・再利用）は変わらない。pr-review の照合を緩めない。
- **監視の手段**: 上の「監視」と `.agents/monitoring-runtimes.md`。
