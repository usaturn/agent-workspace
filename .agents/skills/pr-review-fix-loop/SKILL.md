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
- loop 自身は PR にコメントしない。PR への書き込みは、review-fix-planning の状況コメントと最終化だけである。
- 新しい PR を作らない。force push、`main` への直接の push、admin マージをしない。

## 起動

利用者が渡した PR とオプションを、そのまま `start` に渡す。オプションを足したり、既定値を作ったりしない。issue-to-pr から呼ぶときだけ、検査済みの `merge.loop_args` とは別に、入力解決・所有者確認済みの対象 Issue 番号を `--issue-number N` として渡す（表示用の内部コンテキストで、マージ権限や対象 Issue を推測する用途には使わない）。`TOOL_ROOT` は親の main worktree（`.agents/scripts/agent_tmp.py root` が出力するパス）にする。feature worktree の `loop.py` を使わない（PR で変更中のスキル・helper でレビューさせない）。

```bash
TOOL_ROOT="$(git rev-parse --show-toplevel)"  # このスキルを読んだ親リポジトリの checkout
uv run --project "$TOOL_ROOT/tools/devenv" --locked python \
  "$TOOL_ROOT/.agents/skills/pr-review-fix-loop/scripts/loop.py" start "<PR>" \
  --controller-model "<あなたの正確なモデル ID>" --controller-runtime "<ランタイム>" \
  <利用者が指定したオプション>
```

- `--controller-model` は、review-fix-planning が状況コメントに使う `MODEL_NAME` と同じ値にする。`--controller-runtime` は `claude-code`・`devin`・`pi`・`codex`・`cursor` のどれか。
- `--max-cycles N`: サイクルの上限（1〜10、既定 3）。
- `--hold-action skip|fix`: 利用者が指定したときだけ渡す。新規起動で未指定なら helper が `skip` を適用する。明示した `skip`・`fix` はそのまま適用する。
- `--assign ROLE=AGENT[,AGENT]`（複数可）: `inspect`（レビュアー、複数可）と、`implement`・`self-review`・`fix-check`（各 1 つ。review-fix-planning の `run_roles.py` に渡す）。agent は agent-runner の設定に定義された名前。
  - `inspect`・`self-review`・`fix-check` には、runtime が `codex` の担当（`codex` など）を一次担当にも fallback にも割り当てられない。codex は read-only の sandbox で起動し、helper を起動できない（理由は `tools/agent_runner/runtimes/codex.rst` の「制約・既知の限界」）。`implement` には割り当てられる。
  - `inspect`・`self-review` には、pr-review の prepare 対応外の runtime の担当も、一次担当にも fallback（`self` の後ろも含む）にも割り当てられない（#971。検査は `run_roles.py` の `reject_review_agents`）。agy は対応済みで、受け入れ・再利用には下の必須照合がある。`fix-check` はこの検査の対象外。
  - `start` は、`run_roles.py` が設定だけで拒否する fix の割り当て（上の codex の担当のほか、一次担当が 2 つ以上、`self-review`・`fix-check` の `writes = true` など）と、完了できない `inspect` の割り当て（codex の担当、prepare 対応外の runtime）を、run を作る前に終了コード 2（`config`）で止める。`reason` を利用者に伝えて止まる。別の担当や `self` に自分で切り替えない。
- `start` が作る新しい run は、レビュアーの skill・参照文書・helper を run の `tool_commit` に固定する（`run.json` の `pinned_review_tools: true`）。レビュアーは agent-runner が作った attempt worktree を起動 cwd とし、その版の skill・helper を使う。親 main checkout は `tools/devenv` の Python 環境と保存先にだけ使う。`start` 後に親の checkout が切り替わっても、run の `tool_commit` の版を使う。固定の印の無い旧 run は従来どおり親 checkout の skill・helper を使い、新しい司令塔でも続けられる。固定が有効な run は旧版の司令塔では厳格な記録検証で開けない。
- `--template`: agent-runner の設定（既定は雛形 `.devcontainer/agent-runner.toml`）。
- `--fresh-review`: 現在の HEAD のレビューの成果があっても、レビュアーを起動する。
- `--base-merge <SHA>`: `--issue-number` と同じく、司令塔が base の取り込みの手順（[base-conflict.md](references/base-conflict.md)）で新しい run を始めるときに渡す内部の文脈である。利用者のオプションではなく、issue-to-pr の `loop_args` には足さず、`check-options` の対象でもない。`start` は、値が完全な SHA で、対象リポジトリにある 2 つの親を持つ commit で、PR の HEAD の祖先（HEAD 自身を含む）であることを GitHub API で確かめ、違えば終了コード 2 で止まる。`run.json` の `base_merge` に保存し、その run のすべてのサイクルのレビュアーへの依頼文に入れる。
- `check-options`: `start` と同じオプション（`--fresh-review` を除く）と agent-runner の設定だけを、`start` と同じ関数で検査する。PR・ロック・run・GitHub・Herdr に触れず、記録を書かない。成功の出力の `options`・`assignments` は `start` が `run.json` に保存するものと同じで、`next` は null。issue-to-pr が `--merge` のとき、worktree を作る前に呼ぶ。終了コード 2 なら `reason` を利用者に伝えて止まる。
- 対象は `usaturn` 配下の open な PR だけ（review-fix-planning と同じ）。
- 終了コード 3（`lock_held`）は、別の run がこの PR を使っていることを示す。`next`（`status`）で持ち主を確かめ、利用者に報告して止まる。古く見えても消さない。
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
     - この停止では `details.unverified` の担当、本文と候補一覧のパス・SHA-256、未照合の理由を読み、成果は変更・削除しない。`next` の `finish --abort`（`--abort=external: 固定した版で照合できない保存済みの成果がこの run の担当で置き換わらない`）でこの run を閉じる。利用者が指定した担当の割り当てを変えずに置き換える経路が無いことと、今の版には計画の入力から外す正規の経路が無いことを、[.agents/recoverable-failures.md](../../recoverable-failures.md) の「最終停止の条件」4・5 として、保全した成果とともに記録する。
     - 保存済み agy 成果は、同じ成果を指す実行記録の `runner` 欄（runner の後処理 attach-runner が書く）に停止確認済みの成功観測があり、model/session が一致することも必要である。この照合に失敗した成果は、終了コード 4（`reuse`、`next` は `finish --abort`）で止め、計画に渡さない。成果は変更・削除しない。この検査も `--fresh-review` で省かない。
   - 終了コード 4（`base_conflict`）: PR が base と競合している（`mergeable: false` かつ `mergeable_state: dirty`）。サイクルは作られない。`next` の `finish --abort` で終え、[base-conflict.md](references/base-conflict.md) の取り込みの手順に進む。レビュアーは起動しない。`mergeable` が `null`（計算中）・`true`、または `mergeable_state` がそれ以外なら、今までどおり進む。
   - `base_merge` のある run（`run.json`）の 1 サイクル目は、同じ HEAD の成果がレビューディレクトリにあっても再利用しない（`review.mode` は `run`）。解消を必ずレビュアーに確かめさせるためである。レビュアーは、PR の履歴にあるすべての取り込みの merge commit（前の run がレビューを経ずに終わった取り込みを含む）と、追随で直した箇所を確かめる（[base-conflict.md](references/base-conflict.md) の 10 節）。
2. **`review`**: 全レビュアーが終わるまで同期で待つ（「監視」）。`accepted` と `rejected` を確かめる。`rejected` は失敗したレビュアーで、指摘 0 件ではない。`rejected_stage` は却下した段階（`runner`・`payload`・`binding`・`head`・`artifacts`）である。返った `next` が `review` のとき（再実行待ち。対象は `rerun.agents`）は、runner は成功したが結果を受け付けられなかったレビュアーを、同じサイクルで 1 回だけ起動し直す。次に何を実行するかは `next` だけで決める（`rerun` は再実行を終えた後の出力にも残る）。計画に進まず、その `next` を同じように同期で待って実行する。runner の失敗（期限切れ・認証待ち・起動失敗）は再実行しない。ただし、起動前の設定不足を修復できたレビュアーだけは、下の `repair` の後に同じサイクルで 1 回再実行する。保存の後に失敗した（後片付けの失敗、期限切れなど）レビュアーの成果は、このサイクルの HEAD のままレビューディレクトリに残ることがあり、review-fix-planning はそれも読む。状況コメントには、loop の判定（`rejected` と理由）と、そのレビュアーの成果を計画の入力にしたかを書く。補って受け付けたレビュアーは、補った欄（`supplemented_fields`）と `warnings` の内容もレビュアーの欄に書く。`retained` のパスは最終報告に書く。終了コード 6 は全員の失敗である（「終わり方」）。
   - 失敗した担当がいるレビュアーには、試行ごとの診断（`diagnostic_file`）がある。fallback が成功して受け付けたレビュアーや、終了コード 6 のエラー出力の `rejected` にも含まれる。原因の分類（`cause`）・上書き前に観測した状態（`reported_state`）・取得できなかった情報（`unavailable`）は診断で調べる（[records.md](references/records.md) の 4.1 節）。成功していない試行の原因を分類できなかった（`cause: unknown`）ときや、保存した診断を読み直せないときは、その回の runner のログを含む出力を消さずに残し、`retained` に返す。`reported_state` は参考記録で、採否や再試行の判断には使わない。
   - **起動前の設定不足の修復**: Pi のランチャー（`piodg` など）が Pi を起動する前の確認で止まったレビュアーは、診断の `cause` が `launcher_setup`（設定不足）か `authentication`（資格情報不足）になり、`launcher_preflight` に修復の方法と次の操作（`next_action`）が入る。修復できる見込みがあると、`review` は計画へ進まず、出力の `repair` と `next` に `repair --run <run_dir>` を返す。そのときは追加の確認をせずに `next` を実行する。`repair` は許可リストの修復（`zsh scripts/setup_pi_superagents.zsh`（`--if-absent` なし。**全ランチャーの tier 設定をリポジトリの定義で置き直す**）、`pi-opendesign-go-reasoning.ts` の `install`、provider の `zsh scripts/setup_pi_<provider>.zsh`（**担当の環境で実行し、担当の agent dir が `~/.pi/agent` のときだけ**）、`pidid` の `zsh scripts/setup_pi.zsh`（DeepInfra。**担当の環境で実行し、`DEEPINFRA_TOKEN` を補って渡す。担当の agent dir が `~/.pi/agent` のときだけ**）、`pi update --models`（**レビュアーの担当の環境で実行し、担当の agent dir が `~/.pi/agent` のときだけ**。`~/.pi/agent/models-store.json` を pi.dev のカタログで書き換える）、または run の間だけ転送する環境変数の名前の追加）を `tool_root` で実行し、`<launcher> --version` で確かめてから、成功した担当を再実行に載せる（`next` は `review`）。修復は鍵ごとに run で 1 回、修復による再実行はレビュアーごとに run で 1 回までで、全員が runner で失敗したサイクルでは修復しない。修復できなかった担当は `rejected` のまま計画へ進み（指摘 0 件として扱わない）、`next_action`（`refresh_pi_models`・`provide_credential`・`install_bwrap`・`update_pi`・`inspect_launcher` など）を最終報告に書く。記録は `run.json` の `repairs`・`env_overrides`・`repaired_agents` と、サイクルの `review.repair`（[records.md](references/records.md) の 3 章・4 章）。状況コメントのレビュアーの欄には、修復と再実行の結果を書く。
   - 固定した run では、`review_tools`（`commit`・`worktree`）を run の `tool_commit` と停止確認済みの試行の `work_dir` に照合し、その checkout の HEAD・追跡差分と候補一覧の主スキルのパス・SHA-256 も確かめる。payload に欄の欠けや写し違いがあっても、試行の `request.json`、pr-review の実行記録、成果 2 件の照合で値が決まり、補った後の検査も通れば受け付けて続ける。補った欄と根拠はサイクルの `review.reviewers[]` の `supplemented` に残し、`warnings` にも補ったことを記録する（[records.md](references/records.md) の 4 章「payload の欄を補う条件」）。
     - 成果が実際に別の版・HEAD・PR・試行のもの、または根拠が足りず照合できないときは、成功した成果として受け付けず、変更・削除せずに保全する。司令塔は、`rejected`（停止時は `details.rejected`）の `reason`・`problems` の全件・`preserved` のパスと、サイクルの `review.batch.result_file`（再実行分は `review.rerun.batch.result_file`）の原文を確かめる。
     - 固定した版の照合に失敗したときや、成功を確認できない停止済みの試行が未照合の成果を残したときは `identity_rejected` になる。`review.unverified_saved` のうち、依頼先または実際の担当の対も確認する。本文と記録した候補一覧のどちらかが同じ SHA-256 のまま残っていれば、今回の runner が失敗して成果を残さなかったときも `identity_rejected`（`rejected_stage: artifacts`、`problems` の `field: unverified_saved`）になる。いずれも終了コード 4（`review`）で止まり、他のレビュアーが成功しても計画へ進まない。固定した checkout の版が変わった失敗は、診断の `cause` が `review_tool_changed` になる。
     - `identity_rejected` の `next` は `finish --abort`（`--abort=external: レビュー成果の版または帰属を照合できない`）。依頼し直しは `loop-review-recover` が足す経路であり、今の版では実行しない。[.agents/recoverable-failures.md](../../recoverable-failures.md) の「最終停止の条件」5 として、保全した成果、検査の全エラー、今の run を閉じる操作、後続で足すべき依頼し直しの操作と再検証を分けて記録する。固定した版や agy の必須照合による停止ではなく、runner は成功したが受け付けられなかった場合は、今までどおり `next` に従い同じサイクルで 1 回だけ再実行する。
   - 診断を保存できなかった（`diagnostic_error`）ときや、失敗の原因を分類できずにログを残したときは、その理由と出力先の完全パス（`retained`。終了コード 6 では `run.json` の `resources`）を利用者に伝える。保存した診断を読み直せなかった場合も同様に報告する。生ログやモデル本文、秘密値は転載しない。
   - agy のレビュアーは受け入れの前に必須の照合がある（runner の成功・停止・exit 0 と、同じ attempt の init 観測・成果の帰属の照合。fallback 後は最後の成功 attempt と実担当の設定 runtime を使う）。照合の失敗は `rejected`（`identity_rejected`）になり、他のレビュアーが成功しても終了コード 4（`review`）で工程を止め、計画へ進まない。再実行もしない（`next` は `finish --abort`）。fallback の成否に関わらず、同じ実行で失敗した agy 試行が未照合の成果を残していれば同じく却下（`identity_rejected`）して工程を止める（全件収集に混ざるため）。agy が成果を保存した後に payload を出さず終了した場合も、保存成果の provenance をその attempt の request と突き合わせて検出する。成果を残さない失敗からの fallback は引き続き受け入れる。保存済み成果は変更・削除しない。
3. **計画**: review-fix-planning の SKILL.md を読み、`planning.review_dir`（レビューディレクトリの完全パス）を第 1 引数にして、その手順を最後まで行う。
   - `planning.hold_action` をこの run の Hold 方針として渡す。新規 run は未指定時の既定 `skip` または利用者の明示 `skip`・`fix` であり、既定の適用を利用者の明示選択と書かない。このループの既定 `skip` は Hold にだけ適用し、理由付き `Skip` として判断を残す（`Resolved` にしない）。必須修正や `Unverified` は、review-fix-planning の既存規則で扱う。
   - 旧 run の `planning.hold_action` が null なら未選択のまま扱い、Hold が残れば review-fix-planning の認可不足で `stopped` にする。単独の review-fix-planning の未指定時の規則は変えない。
   - `run_roles.py` の呼び出しには、`planning.run_roles_options` をそのまま足す。
   - 挙動の再現が要るときは、review-fix-planning 2 章の専用 worktree で確かめる。
   - 関連検証が失敗したら、review-fix-planning の規則どおり原因を診断して直す。loop は計画の結果を待ち、サイクルを終えない。
   - 各 `run_roles.py` の出力は、結果の転記・取込・accept の後に review-fix-planning の `cleanup_roles.py` で worktree の登録だけを外す。`roles.json`・ログ・receipt・出力は `cycle-end` が読むので残す。retained/exit2/`roles.json` 不在のときは消さず、完全パスと理由を最終報告へ渡す。
   - review-fix-planning は、状況コメント（判断の記録）を投稿して、`fixes_pushed`・`no_fix_needed`・`stopped` のどれかで終わる。
4. **`cycle-end`**: 呼ぶ前に、この計画の全 role-run の cleanup が済んだことを planner の報告で確認する（role-run が無いサイクルはこの確認を省略する）。`ROUND_DIR` と role 出力はまだ消さない。次の引数を付けて呼ぶ。
   - `--role-run <dir>`: この計画で実行した `run_roles.py` の出力ディレクトリ（`--output-dir`）ごとに 1 つ。cleanup 後も `roles.json` を読めるので、出力ディレクトリの完全パスを渡す。実際の割り当てに加え、試行の観測・診断と保護対象の変化を記録する（[records.md](references/records.md) 4.3 節）。
     - self-review を復旧した run では、`roles.json` を持つ復旧側の出力先を渡す。さらに、`cycle-end` を呼ぶ時点で復旧の記録（`<planning_file>.recovery`）の `previous.output_dir` に `roles.json` が通常ファイルとしてあれば、復旧元の出力先も `--role-run` で渡す。復旧時の `previous.roles_sha256` ではなく、呼び出す時点のファイルの有無で決める。無ければ復旧側だけを渡す（`roles.json` が無い出力先を渡すと `cycle-end` は終了コード 2 で止まる）。
   - `--finalize-result <file>` と `--round-dir <dir>`: 結果が `no_fix_needed` のとき。finalize.py の `--result-file` と、記録・本文・検証記録を置いたディレクトリ（`ROUND_DIR`）。
   - `--record-file <file>`: 状況コメントを投稿できなかったときだけ。投稿しようとした記録の JSON。
5. `next` が `cycle-begin` なら 1 へ戻る。`finish` なら「終わり方」へ進む。

`cycle-end` が成功したら、planner が `cleanup_roles.py` の exit 0 と retained なしを確認し（role-run が無いサイクルはこの確認を省略する）、消してよいと示した `ROUND_DIR`（および自分の scratch）だけを、AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）で削除する。cleanup が exit 1/2、`roles.json` 不在、`cycle-end` の失敗、記録の取込み待ち・復旧待ちなら、`ROUND_DIR` と role 出力を残し、完全パスと保持理由を報告する。`finish` の `retained: []` は loop 自身が作った資源の結果であり、role-run の片付けの証拠にしない。

`cycle-end` が返す主な拒否:

| 終了コード・`stage` | 意味と対応 |
| --- | --- |
| 4 `record_missing` | このサイクルの HEAD の判断の記録が、まだ PR に無い。計画を最後まで進めて投稿してから呼び直す。状態は変わらない |
| 4 `record_inconsistent` | 記録が前の判断と食い違う（引き継いだ判断の状態を根拠なく変えた、など）。review-fix-planning の規則で記録を直して投稿し直す |
| 4 `pushed_head_mismatch`・`merge_mismatch` | 記録と PR の実際の状態（HEAD・マージ）が合わない。実際の状態を確かめて利用者に報告する |
| 2 `arguments` | `no_fix_needed` なのに `--finalize-result` が無い、など。正しい引数で呼び直す |

## 終わり方

ループの結果は、最後のサイクルの結果である。

| 結果 | 意味 |
| --- | --- |
| `no_fix_needed` | 修正不要を確かめ、マージと関連 Issue の更新まで終えた |
| `stopped` | 権限・環境・外部の具体的な障害で止まった（`stop_reason`） |
| `fixes_pushed`（`ended_by: cycle_limit`） | 修正を push したが、サイクルの上限に達した。マージしていない |

- `next` の `finish` を実行する。ロックを解放し、要約を返す。
- 結果が `stopped` で [base-conflict.md](references/base-conflict.md) の手順に入る条件（停止の原因が競合で、読み直した PR が `CONFLICTING`）を満たすときは、その手順で取り込み、新しい run を `start` から始める（`--base-merge` 付き）。競合のたびに、base-conflict.md 1 節の取り込みの回数の上限まで繰り返す。上限に達した後の競合では、取り込まずに止まって利用者に戻す。
- サイクルの途中で続けられなくなったとき（全レビュアーの失敗、計画を実行できない障害など）は、`finish --run <run_dir> --abort "<permission|environment|external>: <具体的な障害>"` で終える。
- `finish` の終了コード 7（`resources`）は、runner の試行の停止を確認できない資源があることを示す。ロックは保持される（「止まったとき」）。

## 止まったとき（中断・再開・回収）

- 失敗を直して続けるか止まるかの分類は `.agents/recoverable-failures.md` に従う。復旧してよい失敗は停止理由にせず、上限の中で直して続ける。
- **再開**: `status --run <run_dir>`（PR しか分からなければ `status <PR>`）の `next` を実行する。状態は `<review_dir>/loop/` にだけあり、会話の記憶に頼らない。保存済みの `options.hold_action`（旧 run の null を含む）を維持し、新規起動の既定値で上書きしない。
- **廃止した `--config` で始めた旧 run（終了コード 2 `config`）**: 続けられないため、`finish --abort` で終えてから `start` し直す（`status`・`finish --abort`・`recover` は使える）。
- **`review` の終了コード 3（`interrupted_review`）**: 前のレビューが結果を残さずに止まった。レビュアーを起動し直さない。runner とレビュアーのプロセスが残っていないことを `ps` などで確かめ、その事実を `recover --run <run_dir> --operator-confirmed-stopped "<確かめた事実>"` に渡す。記録した資源だけを回収し、run は `abandoned` になる。続けるときは `start` からやり直す。
- **終了コード 3（`interrupted_repair`）**: 前の `repair` が結果を残さずに止まった（`repairs` に `started` のままの修復がある）。修復を実行し直さない。修復のコマンド（setup のスクリプトなど）のプロセスが残っていないことを確かめ、その事実を `recover --run <run_dir> --operator-confirmed-stopped "<確かめた事実>"` に渡す。確認なしの `recover`・`finish` は拒否される。
- **終了コード 7（`resources`）**: 同じく、停止を確かめてから `recover` に事実を渡す。確かめられないときは、ロックと資源を残したまま、完全パスを利用者に報告して止まる。
- **`review` の終了コード 4（`head_moved`）**: `cycle-begin` の後に PR の HEAD が動いた。`next` のとおり `finish --abort` で止め、新しい run を始める。
- **`review` の終了コード 5（`runner`）**: runner がレビュアーを起動できなかった。何も起動していなければ `next` は `review` で、原因（agent-runner の設定、入れ子の起動など）を直してからやり直す。出力が残っているときは `status` で状態を確かめる。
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
- 起動前の設定不足の修復をしたとき: `run.json` の `repairs` の修復ごとの方法・状態・終了コードと、再実行した担当。`setup_pi_superagents` が `succeeded`（`rewrote_all_tiers` が真）なら「全ランチャーの tier 設定をリポジトリの定義で置き直した。既存スクリプトは差分があった設定だけを `.bak.<日時>` に退避した（差分が無ければ退避しない）」と書く。修復できなかった担当は `next_action`
- 最終の結果、`ended_by`、マージしたか、`stop_reason`
- 関連 Issue は、finalize の結果に含まれる、更新後に観測した state を書く。GitHub 側の自動 close を含め、Issue が閉じたことを要件が完了したことの証明として扱わない（要件の評価は review-fix-planning の記録に従う）
- 残した資源（`retained`）の完全パスと、回収の操作。原因を分類できなかった失敗のログを含む出力先も書く。残した出力を削除するのは利用者。planner の role-run cleanup の exit・retained（role-run が無ければその旨）、`cycle-end` 後に削除した scratch も別に書く。`finish` の `retained: []` を role-run の片付けの証拠にしない
- 所要時間（全体とサイクルごと）

## 記録

loop の記録の形式・置き場所・終了コードは [references/records.md](references/records.md) にある。記録は進行と参考データの索引で、レビュー・確認・判断の中身は既存の成果（レビューファイル、`findings/`、`verified/`、判断の記録）をパスと SHA-256 で参照する。

## ランタイムごとの違い

- **起動**: Claude Code は `/pr-review-fix-loop <PR> ...`、Pi は `/skill:pr-review-fix-loop <PR> ...`。そのほかのランタイムは、このスキル（`.agents/skills/pr-review-fix-loop`）を明示して呼ぶ。
- **`disable-model-invocation: true`**: Claude Code がモデルの判断でこのスキルを起動しないようにする設定。ほかのランタイムでも、本文の「明示的に起動したときだけ使う」を守る。issue-to-pr が `--merge` で呼ぶときは、Skill ツールで起動できないので、親の main worktree のこのファイルを読んで従う。
- **`--controller-model`**: Pi は pi-model-name で `PI_PROVIDER` と `PI_MODEL` を確かめる。ほかのランタイムも、現在提示されている正確なモデル ID を使い、設定や過去の記録から推測しない。
- **監視の手段**: 上の「監視」と `.agents/monitoring-runtimes.md`。
