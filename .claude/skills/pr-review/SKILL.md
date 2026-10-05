---
name: pr-review
description: GitHub の指定した PR をレビューする。PRのメタデータ、説明、差分（diff）を gh CLI で取得し、使い捨て git worktree 上で検証した指摘を Severity・位置・根拠付きで 親の main worktree の reviews/<owner>/<repo>/#PR-branch/model.md に作成または更新する。PR番号（親リポジトリの PR）・PR の URL（任意のリポジトリの PR）を指定したコードレビュー依頼で使用する
allowed-tools: Read, Grep, Glob, Bash(gh *), Bash(git *), Bash(date *), Bash(mktemp *), Bash(uv run --no-project python *pr_review_workspace.py *), Bash(uv run --no-project python *review_target.py *), Bash(uv run --no-project python *review_findings.py *), Bash(sha256sum *), Bash(uv run *loop_worker request-inspect *), Bash(uv run *loop_worker input-write *), Bash(uv run *loop_worker review-prepare *), Bash(uv run *loop_worker review-complete *), Bash(uv run *loop_worker fail *), Bash(uv run --no-project python *agent_tmp.py *), Bash(uv run --no-project python *review_records.py *), Edit(//tmp/pr-review-*/review-backup/**), Write(//tmp/pr-review-*/review-backup/**), Edit(tmp/agents/pr-review-scratch-*/**), Write(tmp/agents/pr-review-scratch-*/**), Agent
---

# GitHub PR レビュー（Claude Code 版）

GitHub 上の指定された Pull Request（PR）に対して高品質なコードレビューを行います。Claude Code の git worktree・サブエージェント機能を活用し、ユーザの作業ブランチ・working tree に触れずにレビューします。

ヘルパースクリプトは `.agents/skills/pr-review/scripts/pr_review_workspace.py` の実体を相対シンボリックリンクで共有しています。Codex 版と同一の実装・同一の保存ロックを使うため、両ランタイムのレビューが同じリポジトリへ並行して保存できます。

## 規約

- [時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md)を最初の PR API 呼び出しより前に全文を読む。開始時刻・期限・委譲可否・打ち切りはその規約に従う
- [指摘の根拠と判断の記録の規約](../../../.agents/skills/pr-review/references/evidence.md)も、最初の PR API 呼び出しより前に全文を読む。レビューファイルに書く欄・値と判断の記録の意味は、形式の定義元 [review-records](../../../.agents/review-records.md) に従う（根拠の欄は 4 章、D1 の材料は 5 章、判断の記録の読み方は 8.1〜8.3 節）
- レビュー出力は助言として扱われる
- プロダクトコード・テストを編集しない
- レビュー中に `./scripts/ci/verify.sh` を実行しない。実装時に確認済みであり、レビューで再実行すると時間がかかり冗長だからである。関連する pytest、REPL、最小再現スクリプトなど、verify.sh 以外の検証は実行してよい。helper の `verify`（destination フィンガープリント確認）は `./scripts/ci/verify.sh` ではない。この禁止は `CLAUDE.md` の検証プロファイル規定より優先する
- レビュー中は `git clean`、`git checkout -f`、`git reset --hard` を実行しない。既存 worktree を再利用・初期化しない
- 自セッションの worktree と pinned ref `refs/pr-review/<PR_NUMBER>` の削除は helper の `cleanup` だけが行う。`git worktree remove`、`git update-ref -d`、`rm -rf` などの削除コマンドを自分で組み立てない。`cleanup` が拒否した場合も手で代行しない
- `cleanup` は保存成功（`$DESTINATION` の内容が `$DRAFT` と一致）を検証できたときだけ削除する。検証できない場合は何も削除せず停止し、`$WT` と `$DRAFT` の完全パスを報告してユーザの判断に委ねる
- レビュー中に生成した検証ログ・スクリーンショット・一時スクリプト等の証跡を `$WT` に残さない。あとで見返す必要がある内容はレビュー本文の「根拠」に転記し、`$DESTINATION` だけで完結させる
- 最終応答で `$WT` 配下のパスを参照しない（`cleanup` 成功後は `$WT` が存在しないため）。`cleanup` の失敗または停止確認不能による省略時は、残った `$WT`・セッション・`refs/pr-review/<PR_NUMBER>` の完全パスを報告する
- `pr-review-<PR_NUMBER>-*` は `pr_review_workspace.py` が作成・管理するセッション専用名前空間であり、ログ・進捗記録・検証成果物などの追加スクラッチには使わない。必要な場合だけ、親の main worktree の `tmp/agents/` に `SCRATCH="$(uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" mkdir "pr-review-scratch-${PR_NUMBER}")" && printf 'SCRATCH=%s\n' "$SCRATCH"` で作成する（CLAUDE.md の「コミットしないファイルの置き場所」）。シェル変数は Bash の呼び出しをまたいで残らないので、以降は表示された絶対パスを使う。helper の `session.json` を複製しない。必要な証跡だけを `$DRAFT` へ転記する。不要と確認できた追加スクラッチは、`SCRATCH=<表示された絶対パス>` を設定し直してから `rm -rf -- "${SCRATCH:?}"` で消す（`SCRATCH` が空なら `:?` が失敗し、何も消さない）。内容を確認して不要と確認できない追加スクラッチは削除せず保持して報告し、その完全パスを最終報告に含める
- Claude Code では追加スクラッチの Edit/Write 許可先を、親の main worktree の `tmp/agents/pr-review-scratch-*` に限定している。この許可パターンは cwd 基準の相対パスなので、親 checkout の root から起動したセッションで有効になる。helper セッションの `review-backup/` は、絶対パスのパターン `//tmp/pr-review-*/review-backup/**` で許可している
- 独立したレビューを行うため、親の main worktree の `reviews/<owner>/<repo>/#<PR番号>-<変換後ブランチ名>/` にある他モデルのレビュー本文は、候補の洗い出し・重点観点の収集・重複確認・自分の指摘の検証を含むいかなる目的でも読まない。レビュー完了後も読まない。親の側（旧配置の `reviews/#<PR番号>-*`・`public/reviews/#<PR番号>-*` を含む）と `$WT` 側（PR に同梱された `reviews/`）のどちらも対象とする
- PR は `review_target.py resolve` で解決する。番号（`3`・`#3`）は親リポジトリの `origin` のリポジトリ、URL はその URL のリポジトリの PR であり、親との関係（`origin` の一致、submodule の登録）を開始の条件にしない。保存先の基準（親の main worktree）と Git 操作の対象（親・登録済み submodule の checkout か、セッション専用の一時 clone）は、helper が resolve の結果から決める。番号の PR が親に無いときに、別のリポジトリから同じ番号を探さない
- 自モデルの既存レビューはライブの `$DESTINATION` ではなく、`create` が返した `$PREVIOUS_REVIEW`（セッション内 snapshot）だけを読む。`$PREVIOUS_REVIEW` が空なら既存レビューなしとして扱う
- Claude Code ランタイムが提示する正確なモデル識別子を `MODEL_NAME` として記録し、`create --model-name "$MODEL_NAME"` に一度だけ渡す。モデル系列の説明、設定ファイル、既存レビューのファイル名から推測・短縮・一般化しない（`/`・空白を含む形式もそのまま渡してよい。ヘルパーがファイル名用に `/`・空白類を `-` へ置換する）
- 正確なモデル識別子を取得できない場合、または置換後も安全なファイル名にならない場合は、代替名・ファイル名からの推測で続行せず停止してユーザに確認する
- draft と destination は `create` が返した値をそのまま使用する。`save` では model、draft、destination を再指定しない
- 初回・更新とも `gh pr diff "$PR_URL"` が返す現在の PR 全体差分をレビューする。更新時も、前回からの増分だけを読んで PR 全体を読んだことにしない
- PR 内の各 commit と親 commit の差分、前回 HEAD と現在 HEAD のローカル diff はレビュー対象にしない。指摘の対象は PR 全体差分のままとし、前回の修正の範囲（手順 3）は重点的に確かめる箇所を決めるためにだけ使う
- 更新時は既存 active 指摘と前回の Pending previous findings を現在の差分と `$WT` のコードで再検証する。次回更新で Pending previous findings も再検証する
- 継続指摘は ID・タイトル・検出時 HEAD を維持し、位置と根拠を現在値へ更新する
- 解消済み指摘は active Severity セクションから `Resolved findings` へ移す。未再検証の指摘を Resolved にしない。再検証できなかった前回 active 指摘は Pending previous findings に元 ID・検出時 HEAD・前回内容と根拠を保持して移す
- 旧形式に存在しない過去 HEAD を推測しない
- 旧形式の active 指摘を安全に解釈できない場合は既存成果物を上書きせず停止する
- rebase または force-push 後も commit 単位の review range は計算せず、現在の `gh pr diff` 全体をレビューする
- サブエージェントは `$WT` 上のコードと PR 差分（`gh pr diff` の結果）のみ調査する。`reviews/` 全体と `$PREVIOUS_REVIEW` の読解はメインエージェントだけが行う。判断の記録（手順 3 の集約の結果）もメインエージェントだけが読み、委譲 prompt に含めない
- 委譲時は `reviews/` を調査範囲から明示的に除外する。既存 review 本文・その要約・そこから抽出した観点を委譲 prompt に含めない。他モデルのレビュー本文・その要約・そこから抽出した観点をサブエージェント経由で受け取らない
- 実際のコードパスと周辺ファイルを読んで指摘を検証する
- 指摘は報告前に反証を試みる（「この指摘が誤りだとしたらどこか」を自問し、反証に成功した候補は報告しない）
- 指摘がパッケージの挙動に依存する場合は、依存関係ファイルを読む
- diff に含まれない既存コードの問題は原則対象外。ただし diff が既存の潜在バグを顕在化させる場合は指摘対象
- 非現実的なエッジケース、推測ベースのリスク、大規模な書き直し、過度に複雑な修正提案を避ける
- 適切な責務境界での小さな修正を優先する
- 重大で実行可能な問題に集中する
- 指摘が不確かな場合は【確認推奨】と明記する
- 実行可能な指摘がない場合は、その旨を明確に伝える
- レビューは日本語で返す
- レビュー結果は常に `create` が返した `$DESTINATION` に作成する。`$DESTINATION` はヘルパーが親の main worktree の `reviews/<owner>/<repo>/#<PR番号>-<変換後ブランチ名>/<model>.md` へ配置する（`<owner>/<repo>` は PR が存在するリポジトリ。fork の head 側ではない）。ブランチ名とモデル識別子に含まれる `/`・空白類およびディレクトリ名に使えない記号はヘルパーが使える記号へ変換する（例: `usaturn/maatlog-poc` の PR 160・ブランチ `feature/issue-148-fail-fast` は `reviews/usaturn/maatlog-poc/#160-feature-issue-148-fail-fast/` 配下、モデル `opencode/deepseek-v4-flash-free` は `opencode-deepseek-v4-flash-free.md`、モデル `Cursor Grok 4.6` は `Cursor-Grok-4.6.md`）。`create` が返す `model_name` もこの変換後の値であり、エージェントが手で組み立てない
- 同じ PR を同じモデルで再レビューする場合は、同一ファイルの内容全体を上書きし、別名ファイルを作らない。別モデルの結果は同じ PR ディレクトリ内の別ファイルへ保存する
- PR 上で既に指摘済みの問題は重複報告しない（触れる場合は「既出」と明記する）
- 件数表は active findings のみから計算する。重大度判定は active findings、確認不足判定は coverage と pending も参照する。Resolved findings は件数・重大度判定に含めない。Decided findings と Unverified candidates も件数・重大度判定に含めない
- 新規 ID は active / pending / resolved 全体で ID の衝突を避ける。pending と resolved の ID を再利用しない。Unverified candidates（`U-<n>`）と Decided findings の ID とも衝突させない
- 補助委譲の省略・中断だけで本体が必要範囲を確認済みなら判定を悪化させない
- 確認不足・時間切れを理由に既存の保存拒否条件（HEAD 不一致・API 失敗・destination 変更・既存レビューの解釈不能）を飛ばさない。拒否時は上書きせず、エラーと保存前 draft の場所を報告する
- 停止確認不能なら cleanup を省略する。停止確認不能のときだけ cleanup を省略する限定条件であり、helper が失敗した場合の既存停止規則（削除を手で代行せず停止してパスを報告する）は保持する
- 最終応答には save/cleanup の結果と開始からの経過・全体実時間を載せ、保存済みレビューを後から直接書き換えない
- 既存 Review history と Resolved findings は削除・並べ替えず、今回分だけ追記する。同じ HEAD の再レビューでも Review history 行を追加する

## PR 修正ループの private review request

この分岐は、指示に `LOOP_CONTEXT_V1=` と controller request / canonical parent main root の両方がある場合に限り使う。marker が無い通常レビューは従来の手順をそのまま行う。loop worker は助言用 review を作るだけであり、コード・テストを変更しない。

- 最初に controller が提示した `python -m tools.herdr_pr_review.loop_worker request-inspect --request "$REQUEST" --main-root "$MAIN_ROOT"` を含む完全な `uv run ...` command を実行する。成功 JSON の role=`reviewer` と run/round/phase/repository/PR/HEAD が marker・依頼と完全一致することを確認する。これは現在の request hash と owner token を検証する private helper であり、エージェントの署名認証ではない。失敗・古さ・不一致なら成果を書かずに停止し、再送もしない（停止理由は末尾の `fail` 手順で記録する）。
- controller が示す `review-prepare` command の `--model-name` placeholder だけを、実行ランタイムが提示する正確な model ID へ置き換えて一度実行する。返された pinned HEAD の fresh `worktree`、`draft`、`state_file`、destination、`previous_review` 以外を探したり再構成したりしない。`previous_review` がある場合も `## Review history` の履歴行だけを参照し、過去の指摘を今回の入力・finding・receiptとして扱わない。今回の finding sidecar は現在の pinned HEAD を独立にレビューして作る。通常のレビュー手順のうち PR/head の再解決、worktree/helper の手動作成、ライブ destination の読取、save/cleanup、PR comment、時間予算・委譲は行わない。
- その fresh worktree の現在 PR 全体差分とコードを review し、本文を返却された draft に保存する。
- 候補一覧の JSON（review-findings）は作らない。`findings_draft` を使わず、`--findings` も付けない（loop への組み込みは別の Issue で扱う）。
- 判断の記録は読み書きしない（loop はまだ判断の記録を使わない）。[指摘の根拠と判断の記録の規約](../../../.agents/skills/pr-review/references/evidence.md)を読み、「実行による確認と判断の記録」の規則のうち判断済みの指摘を除くものを同じく適用する。前回の修正の範囲は、`previous_review` の Review history の最後の行の HEAD を起点に求め、`前回の修正との関係` の欄は書かない（規約の 6.1 節）。sidecar の `content` には、指摘の本文と同じ根拠の欄（`再現` から `同種箇所` まで）を複数行で入れ、`id` は Markdown の指摘 ID と同じ値にする。JSON のキーは足さない。
- GitHub の差分 API を使う場合も PR と repository を明示し、取得前後の `headRefOid` が controller request の固定 SHA と一致することを確認する。不一致・確認不能なら成功扱いにせず停止する。live HEAD が進んだ状態の diff を固定 HEAD のレビューに混ぜない。finding ID は一意な安全な ID、content は現在のレビュー指摘の根拠を含む本文とする。controller が提示した `input-write` command に、shell-safe に single-quote した version-1 JSON を here-string で標準入力から渡す。incoming path へ直接 Write/Edit したり、別 path を選んだりしない。input-write は完全な JSON で一度だけ実行する。既存の入力は上書きできないため、拒否されたら再実行せず停止する。`previous_review` から過去の finding を今回の sidecar に移さない。

  ```bash
  <controller が提示した input-write command> <<< '{"schema_version":1,"findings":[{"id":"F1","content":"現在の HEAD で確認した指摘"}]}'
  ```
- controller が提示した `review-complete --request ... --main-root ... --state "$STATE_FILE" --findings ...` を一度実行する。helper の receipt 保存と fresh review workspace cleanup の両方が成功したことを確認する。destination へ直接保存したり、receipt を手で作ったりせず、typed result を返して終了する。
- request の current 性、固定 HEAD、reviewer 枠、destination、保存と cleanup は helper/controller が検証する。検証失敗・stale request・レビュー成果物の不整合時に通常レビュー手順へフォールバックしない。
- 成果を作らずに停止するとき（request-inspect の不一致、input-write の拒否、固定 HEAD を確認できないなど）は、controller が提示した `fail --request ... --main-root ... --reason '<一行の理由>'` を一度だけ実行してから停止する。`review-complete` が拒否した場合も再実行せず、同じ `fail` を一度だけ実行して停止する。helper が既に失敗結果を記録していれば `fail` は拒否されるので、それ以上何もしない。

## 手順

0. **時間予算の開始**:
   - [時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md)に従い、最初の PR API 呼び出しより前に開始時刻（UTC と epoch 秒）と予算（全体・調査期限・予約枠）を確定し、値をセッションの進捗記録に保持する。ユーザー指定の予算がある場合は開始時に値を確定する。
1. **PR の解決と情報の取得**:
   - ユーザが PR 番号または URL を指定している場合は、指定値の前後空白を除去して `PR_ARG` に入れる。指定がない場合は、`PR_ARG=$(gh pr view --json url --jq .url)` で現在のブランチに関連付けられた PR の URL を `PR_ARG` にする。関連付けられた PR が無い場合はユーザに PR 番号か URL の指定を促す。
   - `PR_ARG` を次で解決する。番号（`3`・`#3`）は親リポジトリの `origin` が示すリポジトリの PR、GitHub の PR URL はその URL のリポジトリの PR として、リポジトリを明示して GitHub に照会する。URL の PR では、親リポジトリとの関係（`origin` の一致、submodule の登録）を開始の条件にしない。番号へ正規化しない（URL の owner/repository を失うと、別リポジトリの同じ番号の PR を取得する）。

     ```bash
     TOPLEVEL=$(git rev-parse --show-toplevel)
     TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" resolve "$PR_ARG")
     ```

   - 終了コードが 0 以外なら、標準エラーの理由をそのまま報告して止まる。PR が無いことと、確認できなかったことを混同しない。親に無い番号を、submodule・別の remote・保存済みレビューから探して代用しない。

     | 終了コード | 状態 | 対応 |
     | --- | --- | --- |
     | 2 | 指定を解釈できない | 番号・`#番号`・PR の URL での指定を求める |
     | 3 | PR が存在しない（リポジトリは存在する） | 「`<owner/repo>` に PR #<番号> は存在しません」と報告する。別リポジトリの PR なら URL での指定を求める |
     | 4 | リポジトリが存在しないか、アクセス権が無い | そのまま報告する |
     | 5 | 認証・権限の問題 | `gh auth login`・`gh auth status` を案内する |
     | 6 | 通信・API の失敗 | PR が無いとは判定せず、そのまま報告する |
     | 7 | 親の main worktree・`origin`・submodule を使えない | 番号の指定で親の `origin` を解決できないときは、PR URL での指定を求める |

   - 解決した値を一度だけ取り出す。以後、値を推測・再構築しない。`PR_REPO` は PR が存在するリポジトリ（base 側）の正式名であり、fork からの PR でも head 側のリポジトリは使わない。

     ```bash
     PR_REPO=$(printf '%s' "$TARGET_JSON" | jq -r .repository)
     PR_NUMBER=$(printf '%s' "$TARGET_JSON" | jq -r .number)
     PR_URL=$(printf '%s' "$TARGET_JSON" | jq -r .url)
     HEAD_BRANCH=$(printf '%s' "$TARGET_JSON" | jq -r .head_ref)
     PR_HEAD=$(printf '%s' "$TARGET_JSON" | jq -r .head_sha)
     PARENT_ROOT=$(printf '%s' "$TARGET_JSON" | jq -r .parent_root)
     ```

   - `PR_JSON=$(gh pr view "$PR_URL" --json number,title,body,baseRefName,headRefName,headRefOid,url,additions,deletions,changedFiles)` を実行し、PR のタイトル、説明、ベースブランチ、規模などのメタ情報を取得してコンテキストを把握する。以降 `gh pr view`・`gh pr diff` には `"$PR_URL"` を使い、カレントリポジトリへの暗黙解決に依存しない。
   - `gh pr view "$PR_URL" --comments` で既存のレビューコメント・議論を取得し、既出の指摘を把握する。
   - gh が未認証・API エラーの場合はエラー内容をそのまま報告し、`gh auth login` を案内する。
2. **worktree への展開**:
   - ユーザの作業ブランチ・working tree に触れないため、`gh pr checkout` は使わない。
   - `HELPER="$TOPLEVEL/.claude/skills/pr-review/scripts/pr_review_workspace.py"` を記録する。スキルとヘルパーは親リポジトリにだけあるので、PR が公開リポジトリや外部リポジトリのものでも `$TOPLEVEL` から解決する。Git コマンドはカレントディレクトリへ暗黙に作用させず、`git -C` で対象を明示する。
   - Claude Code ランタイムが提示する正確なモデル識別子を `MODEL_NAME` に設定する（`/`・空白を含む形式もそのまま渡してよい。ヘルパーがファイル名用に `/`・空白類を `-` へ置換する）。取得できない場合は既存 filename や系列名から推測せず停止してユーザに確認する。
   - `create` は `TARGET_JSON` から次を行う。値を手で渡し直したり、fetch・worktree の操作を自分で組み立てたりしない。
     - 保存先の基準 `PARENT_ROOT` が親の main worktree であり、`reviews/` が git に無視されていることを確かめる。保存先は `PARENT_ROOT` の `reviews/<owner>/<repo>/#<PR番号>-<変換後ブランチ名>/` であり、PR のリポジトリの checkout や一時 clone の下には置かない。
     - Git 操作の対象を決める。`target_root`（親か、親に登録された submodule の checkout）があれば、その `origin` の設定値が `PR_REPO` と一致することを確かめて使う。無ければセッションディレクトリの `repo/` に一時 clone を作る。親や既存 checkout の作業ブランチ・index・未コミット変更・remote 設定は変えない。
     - PR head を PR 番号ごとの専用 ref `refs/pr-review/<PR_NUMBER>` に fetch し、それが `PR_HEAD` と一致することを確かめる。先行セッションの `cleanup` が ref を削除していた場合だけ一度 fetch し直す。一致しない（resolve の後に PR が更新された）ときは止まるので、手順 1 からやり直す。共有の擬似参照 `FETCH_HEAD` は書き換えない。create・save 後に手順 9 の `cleanup` がこの ref を削除する（後続セッションが別 SHA に pin し直していれば残す）。create が fetch の後に失敗した場合は ref が残り、既存 checkout なら repo-cleanup-after-merge の手順 9 で残存 ref を確認する（一時 clone の ref はセッションディレクトリの中にある）。
     - 親リポジトリとレビュー対象の PR に共通の履歴は求めない。
   - ランタイムから取得済みの正確な `MODEL_NAME` を使って `create` を一度だけ実行する。ヘルパーは `/tmp/pr-review-<PR_NUMBER>-<ランダム値>/worktree` に新しい detached worktree を作り（`--temp-root /tmp` で固定。`allowed-tools` の Edit/Write 許可と一致させる）、保存先 `$DESTINATION` の create 時フィンガープリント（存在有無、通常ファイル・directory・symlink・その他の種別、通常ファイルの内容 SHA-256 または symlink target text の SHA-256）を `session.json` に保存する。既存パスは再利用しない。destination が通常ファイルの場合はセッション backup へ snapshot し、そのパスを `previous_review` として返す。destination が directory・symlink・特殊 entry の場合は fail-closed で停止する。

     ```bash
     SESSION_JSON=$(uv run --no-project python "$HELPER" create --target "$TARGET_JSON" --model-name "$MODEL_NAME" --temp-root /tmp)
     ```

   - `--model-name` を省略した場合、helper は worktree 作成前に停止する。モデル識別子に含まれる `/`・空白類はヘルパーが `-` に置換してファイル名に使う（例: `Cursor Grok 4.6` → `Cursor-Grok-4.6`）。`..` など置換後も安全なファイル名にならない識別子は fail-closed で拒否する。
   - `create` の後、次で GitHub の head と `PR_HEAD` の一致を確認する（HEAD consistency check 1/3）。不一致、空値、`gh` failure の場合は履歴を追記せず保存しない。

     ```bash
     CURRENT_PR_HEAD=$(gh pr view "$PR_URL" --json headRefOid --jq .headRefOid)
     test "$CURRENT_PR_HEAD" = "$PR_HEAD"
     ```

   - `SESSION_JSON` の JSON から以下を一度だけ取得する。値を推測・再構築しない。ヘルパーが失敗した場合は、手動で代替 Git コマンドを実行せず停止してエラーを報告する（エラーにセッションディレクトリのパスがあれば、その完全パスも報告する）。

     ```bash
     WT=$(printf '%s' "$SESSION_JSON" | jq -r .worktree)
     STATE_FILE=$(printf '%s' "$SESSION_JSON" | jq -r .state_file)
     DRAFT=$(printf '%s' "$SESSION_JSON" | jq -r .draft)
     FINDINGS_DRAFT=$(printf '%s' "$SESSION_JSON" | jq -r .findings_draft)
     DESTINATION=$(printf '%s' "$SESSION_JSON" | jq -r .destination)
     MODEL_NAME=$(printf '%s' "$SESSION_JSON" | jq -r .model_name)
     MODEL_SOURCE=$(printf '%s' "$SESSION_JSON" | jq -r .model_source)
     PREVIOUS_REVIEW=$(printf '%s' "$SESSION_JSON" | jq -r '.previous_review // empty')
     SHORT_HEAD=$(git -C "$WT" rev-parse --short=12 "$PR_HEAD")
     ```

   - `$SHORT_HEAD` は固定した `$PR_HEAD` の 12 文字短縮 hash である。一時 clone の場合は親リポジトリに当該 object が無いので、`$WT` で実行する。
   - `$PREVIOUS_REVIEW` が空なら Mode は `Initial`、helper が返した通常ファイル snapshot なら Mode は `Update` とする。ライブ `$DESTINATION` と他モデル files は読まない。
   - 以降のファイル読解・テスト実行は `$WT` を対象に行う。ただし `./scripts/ci/verify.sh` は実行しない。レビュー成果物は `create` が返した `$DESTINATION`（親の main worktree の `reviews/<owner>/<repo>/` 配下）に書き、`$WT` 内には書かない。
3. **既存レビューと判断の記録の読解**:
   - 初回・更新とも、PR のコメントにある判断の記録を集約する。シェル変数が残っていない場合は、`TOPLEVEL`・`PR_REPO`・`PR_NUMBER` を手順 1・2 で確定した値で設定し直してから実行する。

     ```bash
     gh api --paginate --slurp "repos/$PR_REPO/issues/$PR_NUMBER/comments" \
       | uv run --no-project python "$TOPLEVEL/.agents/scripts/review_records.py" fold --repo "$PR_REPO" --pr "$PR_NUMBER"
     ```

   - 出力の `decisions`（`sources`・`state`・`history`）と、`rounds` の最後の巡の `reviewed_head`・`outcome`・`commit` を把握する。扱いは[指摘の根拠と判断の記録の規約](../../../.agents/skills/pr-review/references/evidence.md)の 7 章に従う。記録が無いことは異常ではない。`gh` の失敗や終了コード 0 以外のときは記録なしで続け、理由を Review coverage に書く。記録を新しい指摘の候補を探す情報源にしない。
   - 前回の修正の範囲を求める。起点は、判断の記録に巡があれば最後の巡の `reviewed_head`、無ければ `$PREVIOUS_REVIEW` の Review history の最後の行の HEAD とし、`git -C "$WT" log --first-parent --no-merges --format='%h %s' "<起点>..$PR_HEAD"` の commit を範囲とする。起点を解決できない、または現在の HEAD の祖先でないときの扱いと、`前回の修正との関係` の欄を書く条件は、規約の 6 章に従う。
   - `$PREVIOUS_REVIEW` が空でない場合だけ、その snapshot ファイルを読む。ライブ `$DESTINATION`、他モデルのレビュー本文、ディレクトリ一覧から自モデルを推測して読むことはしない。この読解はメインエージェントのみが行い、サブエージェントに委譲しない。既存 review 本文を委譲 prompt に含めない。
   - snapshot から active findings、Pending previous findings、Decided findings、既存の Review history、Resolved findings を把握する。旧形式で過去 HEAD が無い場合は推測せず、今回の Review history から開始し、旧形式 active 指摘の検出時 HEAD は `不明（旧形式）` とする。
   - 旧形式の active 指摘を安全に解釈できない場合は既存成果物を上書きせず停止する。
4. **差分収集**:
   - 次で PR 全体の差分を取得する。PR 内の各 commit 差分や前回 HEAD とのローカル diff は使わない。

     ```bash
     PR_DIFF=$(gh pr diff "$PR_URL")
     ```

   - `gh pr diff` 失敗時は履歴を追記せず保存しない。
   - 取得直後に HEAD consistency check 2/3 を実行する。不一致、空値、`gh` failure の場合は履歴を追記せず保存しない。

     ```bash
     CURRENT_PR_HEAD=$(gh pr view "$PR_URL" --json headRefOid --jq .headRefOid)
     test "$CURRENT_PR_HEAD" = "$PR_HEAD"
     ```

   - 規模判定は手順 1 で取得済みの `PR_JSON` の `additions`・`deletions`・`changedFiles` を使う（規模だけの API 往復を増やさない）。`additions + deletions` と `changedFiles` を上記 2/3 で確認した同一 HEAD に対応付け、空値・取得失敗・不一致は 0 にせず小規模とみなさない。変更量 300 行以下かつ変更ファイル 3 個以下の両方を満たせば既定は本体のみとする。バイナリ差分・規模不明・セキュリティ等は行数だけで軽量判定しない。詳細は[時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md)の「規模判定」に従う。

5. **コンテキスト読解（条件付き早期委譲）**:
   - 変更ファイル本体は、メインコンテキストで diff だけでなくファイル全体を読む。指摘の根拠となる精読をサブエージェント任せにしない。
   - 変更箇所の呼び出し元・呼び出し先の調査、依存関係ファイル（pyproject.toml / package.json / lock ファイル等）の確認、変更に対応する既存テストの探索は、[時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md)の「委譲」の起動条件をすべて満たす場合だけ、読み取り専用の補助委譲として最大 1 件を本体精読と並行して起動してよい。委譲先の調査範囲は `$WT` 上のコードと PR 差分のみとする。`reviews/` と既存 review 本文は委譲範囲・prompt から除外する。残り調査枠 10 分未満、停止手段なし、追加委譲・再委譲はしない。prompt の必須欄（対象・期限・制約・中間出力・終了）は具体値で埋める。
6. **プロジェクト固有観点の取り込み**: CLAUDE.md とプロジェクト内の規約・設計ドキュメントがあれば読み、そのプロジェクトの重点観点（例: XSS 多層防御、並列・増分ビルド互換性）を優先順位のチェックリストに加える。メインリポジトリ側と `$WT` 側の `reviews/` にある他モデルのレビューは情報源にしない（サブエージェントに委譲する場合も調査範囲から除外する）。
7. **候補洗い出し → 検証 → 報告**:
   - 優先順位に沿って候補指摘を洗い出し、検証プロトコルと「実行による確認と判断の記録」を通過したものだけを指摘フォーマットで報告する。
   - 調査期限・委譲期限を確認し、期限超過後は新規調査を止めて取得済み根拠で保存へ進む（[時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md)の「打ち切り」）。
   - 更新時は既存 active 指摘と前回の Pending previous findings を現在の差分と `$WT` のコードで再検証し、active・resolved・pending に分類する。未再検証の指摘を Resolved にせず、再検証できなかった前回 active 指摘は Pending previous findings へ移す。未読箇所を解消としない。再検証の最終判定と `$PREVIOUS_REVIEW` の解釈はメインエージェントが行う。
   - 継続指摘は ID・タイトル・検出時 HEAD を維持し、位置と根拠を現在値へ更新する。
   - 解消済み指摘は active Severity セクションから `Resolved findings` へ移し、解消確認時 HEAD に今回の `$SHORT_HEAD` と確認根拠を記録する。
   - Pending previous findings へ移す指摘は過去 ID・タイトル・元 Severity・検出時 HEAD・前回内容と根拠・今回未確認の理由を記録する。
   - 新規指摘には検出時 HEAD として今回の `$SHORT_HEAD` を設定する。
   - 判断の記録で `skip` の問題は、新しい根拠が無ければ Decided findings に書く（前回 active だった自分の指摘は ID・タイトル・検出時 HEAD を保って移す）。新しい根拠があれば active にして `見直しの根拠` を書く。
   - 新規 ID は active / pending / resolved / Unverified candidates / Decided findings 全体で ID の衝突を避ける。既存の Review history と Resolved findings は順序ごと維持する。
8. **レビュー結果の保存**:
   - draft 完成時の時刻を次で取得する。

     ```bash
     REVIEWED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
     ```

   - Review history に今回分を 1 行だけ追記する（既存行は削除・並べ替えない）。列は Reviewed at (UTC)・HEAD（`$SHORT_HEAD`）・Mode（`Initial` または `Update`）。同じ HEAD でも追記する。
   - draft/save 直前に HEAD consistency check 3/3 を実行する。不一致、空値、`gh` failure の場合は履歴を追記せず保存しない。

     ```bash
     CURRENT_PR_HEAD=$(gh pr view "$PR_URL" --json headRefOid --jq .headRefOid)
     test "$CURRENT_PR_HEAD" = "$PR_HEAD"
     ```

   - 完成したレビュー本文を `create` が返した `$DRAFT` へ書く。`$DRAFT` は親リポジトリ・Git 操作の対象・`$WT` の外部にあり、保存するまではレビュー本文がここにしか無い。保存後は手順 9 の `cleanup` がセッションディレクトリごと削除する。あとで見返す必要がある内容は `$DRAFT` の本文に含め、セッションディレクトリにしか無いファイルを残さない。保存先と draft は `create` が確定して返した `$DESTINATION`・`$DRAFT` のみを使い、パスを自分で組み立てない。
   - 時間切れでも HEAD チェックやフィンガープリント検証を飛ばさない。保存拒否時は上書きせず、エラーと保存前 draft の場所を報告する。
   - 保存は `uv run --no-project python "$HELPER" save --state "$STATE_FILE" --findings` だけを実行する（候補一覧の JSON を直せないときだけ `--findings` を外す。「候補一覧の JSON」の節）。`--findings` では、レビューファイルを保存する前に、候補一覧の下書き `$FINDINGS_DRAFT` を検査してレビューファイルと突き合わせる。`save` は共有ロック（親リポジトリの Git 共通ディレクトリの `flock`。別々の一時 clone から保存しても同じロックを使う）で最終検証とアトミックなコピーを直列化し、保存直前の検証として、確定した `$DESTINATION` が create 時フィンガープリントと一致することを確認してからアトミックに保存する。親の `reviews/` 配下の無関係な他モデル・他リポジトリのファイルも、`reviews/` 外の親リポジトリや Git 操作の対象の変更（tracked ファイルの編集、untracked ファイルの追加、HEAD・branch の移動）も `save` を妨げない。ただし確定した `$DESTINATION` はこのセッションが保存するまで不変でなければならない。resolved path は `reviews/` 外への脱出検証だけに使い、fingerprint とアトミックな置換は lexical destination entry を対象にする。同じ PR・モデルの再レビューでは内容全体を上書きし、別名ファイルは作らない。
   - 途中確認用の `uv run --no-project python "$HELPER" verify --state "$STATE_FILE"` は残してよいが、`verify` も同じ共有ロックと上記の destination フィンガープリント検証を行う。ただし保存の安全性はその事前実行に依存しない。
   - 別モデルのレビュー結果は、`create` が返した `$DESTINATION` に従って同じ PR ディレクトリ内の別ファイルへ保存する。レビュー成果物を `$WT` 内には書かない。
9. **後片付けと報告**:
   - `save` が成功したら、続けて次を実行し、このセッションの worktree・セッションディレクトリ（`$DRAFT`・`previous-review.md`・`session.json`、一時 clone を作った場合は `repo/` を含む）を削除する。保存したレビューは親の `reviews/` に残る。pinned ref `refs/pr-review/<PR_NUMBER>` は自セッションの commit を指す場合だけ削除する。

     ```bash
     uv run --no-project python "$HELPER" cleanup --state "$STATE_FILE"
     ```

   - `cleanup` は共有ロック下で、`$DESTINATION` が通常ファイルとして存在し内容が `$DRAFT` と一致すること（= 保存成功）と、削除対象が state file に固定された自セッションの linked worktree であることを確認してから、worktree・セッションディレクトリ・`refs/pr-review/<PR_NUMBER>` を削除する。ただし ref は state file の commit と一致する場合だけ条件付きで削除し、別 SHA を指す場合は残す。どちらかを満たさない場合は何も削除せず失敗する。
   - `cleanup` の JSON 出力で `pr_ref_status` が `repinned` なら、後続セッションの ref を残した理由と `refs/pr-review/<PR_NUMBER>` の完全名を報告する。`deleted` は削除済み、`missing` は元から不在を示す。
   - `cleanup` が失敗した場合は削除を手で代行せず停止し、`$WT`・セッションディレクトリ・`$DESTINATION` の完全パスと失敗理由を報告し、`refs/pr-review/<PR_NUMBER>` が残っている場合はその完全名も報告してユーザの判断に委ねる。
   - `cleanup` は他の worktree、Git 操作の対象の checkout の working tree、親の `reviews/` 配下の他ファイル、当該 PR 以外の `refs/pr-review/*` を変更しない。
   - 停止確認不能なら cleanup を省略する。停止確認不能のときだけ cleanup を省略する限定条件であり、helper が失敗した場合の既存停止規則は保持する。省略時は残った委譲 ID・停止状態・WT とセッションの完全パス・`refs/pr-review/<PR_NUMBER>` の完全名を報告し、このターンを終了する。
   - 最終応答では save/cleanup の結果、`$DESTINATION` の完全パス、削除したセッションディレクトリのパスと `refs/pr-review/<PR_NUMBER>`（`repinned`・省略・失敗時は残した完全名と理由）、開始からの経過と全体実時間を報告する。保存済みレビューを後から直接書き換えない。`cleanup` 成功後は `$WT` 配下のパスは既に存在しないため案内に含めない。

## 検証プロトコル

候補指摘 1 件ごとに、以下を順に行う:

1. **精読**: 指摘に関わる実コードパスを最後まで読む（途中の早期 return・ガード・呼び出し規約を見落とさない）
2. **反証試行**: 「この指摘が誤りだとしたらどこか」を明示的に検討する（既存のガード、テストによる固定、ドキュメント化された意図的トレードオフ等）。反証に成功したら報告しない
3. **実行検証**: 実行時の挙動についての Critical・High・Medium の候補は、worktree 側のコードで最小再現を実行して確かめる（関連する pytest、REPL、最小再現スクリプト）。それ以外も、挙動が不確かなら実行する。`$WT` の中にファイルを作らず、一時ファイルは追加スクラッチに置く。テストの実行方法が分からなくても、最小再現スクリプトで確かめる。`./scripts/ci/verify.sh` は実行しない。外部からの入力・新しい作業環境を扱うコードでは、入力・環境の変化も試す（「実行による確認と判断の記録」）。一時ホームが必要な場合は `env HOME="$tmpdir" ...` のワンショットだけを使い、永続シェルへ `export HOME=...` してはならない（後続の `gh` が別ホームを見て未認証になる）
4. **同種箇所**: 欠陥を確かめたら、同じパターンを PR の差分の全ファイルで検索し、該当箇所を 1 件の指摘にまとめる
5. **期限確認**: phase 境界・呼び出し復帰時・委譲開始前・新規候補や実行検証の開始前に現在時刻を確認し、調査期限と委譲期限（絶対期限・実質無進捗 5 分）を再評価する。期限超過後は新規調査を増やさず保存へ進む

反証試行のための追加委譲はしない。手順 5 で起動した 1 件の割当範囲内で得た報告は利用してよいが、確度ラベルの最終判定は、メインコンテキストが根拠（コードパス・実行結果）を直接確認した上で行う。サブエージェントの報告のみを根拠に【検証済み】を付けない。

検証結果に応じて、各指摘に確度ラベルを付ける:

- **【検証済み】**: コード精読または実行検証で裏付けがある。ただし実行時の挙動についての Critical・High・Medium は、実行した再現があるものに限る（コードを読んだだけなら【確認推奨】）
- **【確認推奨】**: もっともらしいが裏付けが不完全（実行時の挙動についての Critical・High・Medium で、再現を実行できなかったものを含む。足りない根拠を書く）
- **【要設計判断】**: 挙動は確認済みだが、修正すべきか仕様とすべきかはユーザの判断が必要

## 実行による確認と判断の記録

挙動についての判断は、実行した結果で示す。手順と記入例は[指摘の根拠と判断の記録の規約](../../../.agents/skills/pr-review/references/evidence.md)、欄の定義は形式の定義元 [review-records](../../../.agents/review-records.md) の 4 章にある。

- **実行した再現**: 実行時の挙動についての Critical・High・Medium は、最小再現を実行し、`再現` にコマンド・場所・条件・結果を書く。実行できなかった、または再現しなかった指摘は【確認推奨】にし、`再現: 実行しなかった（<理由>）` と足りない根拠を書く
- **入力・環境の変化**: PR が外部からの入力（エージェントの出力、利用者の文章、ファイル、環境変数）を受け付けるコードや、新しい作業環境（新しい worktree、サブプロセス、一時ディレクトリ）で動くコードを含むときは、少なくとも 1 つの入力・環境の変化を試す（例: 複数行・空・非 ASCII の文章、区切り文字を含む値、仮想環境の無い作業ディレクトリ、submodule の状態の違い、空白を含むパス）。試せないときは、Review coverage の未実施の検証に理由を書く
- **「安全か」と「動くか」**: 拒否・停止を確かめたことを、通常の利用経路で目的の操作が完了する根拠にしない。「失敗時は安全側（停止側）に倒れる」だけを理由に、実環境で確かめていない挙動を問題なしとしない。Review coverage の「実行した確認」に、入口ごとに「<条件> → 動く／止まる」を書く
- **同種箇所**: 欠陥を 1 つ確かめたら、守るべき性質を 1 文にし、PR の差分の全ファイルで同じパターンを検索する。該当箇所はすべて同じ 1 件の指摘の `同種箇所` にまとめ、実際に実行した検索のコマンドを書く（実行していないコマンドを書かない）。別の指摘に分けない
- **同じ種類の別の入力**: 欠陥を確かめた性質ごとに、同じ性質に反しうる別の入力（同じ文法の別の書き方、同じ状態の別の値、境界の値）を挙げて実行する。報告された入力の形（例: 報告された 1 つの日時の書式）だけで性質を書かない。結果は候補一覧の `variants` に、確かめなかった入力も理由を付けて書く（[規約](../../../.agents/skills/pr-review/references/evidence.md)の 2 章）
- **条件を述べる文書との照合**: PR が、受け付ける・拒否する状態や、動く・止まる条件を変えたときは、その条件を述べている README・スキル・`interfaces.rst`・ヘルプを検索し、両方向から照合する（文書が述べる条件を実装が満たすか、実装の新しい条件を文書が正しく述べているか）。結果は候補一覧の `statement_sites` に書き、食い違いは指摘にする
- **安全性の経路**: 資格情報・秘密情報が想定していない相手へ渡る、意図した範囲の外を書き換える・削除する、権限の確認や書き込み前の検査を迂回できる、のどれかに当たる指摘は、経路（入口・入力・環境と、渡る先・書き換える先、または迂回される検査）を `内容` と候補一覧の `failure_scenario` に書く。重大度を引き上げるかどうかは決めない（review-fix-planning の安全性の再評価だけで判断する）
- **判断しなかったもの**: 読まなかった範囲、確かめなかった観点・入力は、Review coverage と候補一覧の `coverage.declined` に、対象と理由を書く。無ければ「無し」と書く
- **前回の修正の重点確認**: 前回の修正の範囲（手順 3）がある場合は、その変更が新しく足した仕組み・拒否条件・規則の写しと、「同じ規則」「同等」などの主張を重点的に確かめる。規則の写しは写し元と同じ入力で比べ、主張は実行して確かめる
- **判断済みの指摘**: 判断の記録で `skip`（対応しない）の判断と同じ問題は、新しい根拠（形式の定義元 8.2 節）が無ければ active にせず、`## Decided findings`（テンプレートどおり `## Pending previous findings` の後、`## Test suggestions` の前）に書く。新しい根拠があれば active にして `見直しの根拠` を書く。表現の違い、別の席が同じ指摘を出したこと、重大度の表記だけの引き上げは、新しい根拠に当たらない
- **D1 の材料**: 実行時の挙動についての全指摘に `利用経路` と `結果の種類` を、全指摘に `PR 起因` を書く。採否（Fix・Skip）は決めない
- **未読範囲**: 更新時も PR 全体差分を読む。読めなかった範囲が残るときは、Merge recommendation を Approve にしない

## Severity 判定基準

| Severity | 基準                                                                                         |
| -------- | -------------------------------------------------------------------------------------------- |
| Critical | データ破壊・セキュリティ侵害・主要機能の停止が、通常の利用経路で発生する                     |
| High     | 実行時バグ・セキュリティ問題・破壊的挙動変更が、現実的な条件で発生する                       |
| Medium   | 特定条件下の実挙動不具合、互換性リスク、仕様未定義の挙動（設計判断が必要なものを含む）       |
| Low      | 実害は限定的だが対応が望ましい欠陥（依存下限未指定、稀なエッジケース、性能の二次的コスト等） |
| Info     | 実害なし。ドキュメント追随漏れ、スタイル逸脱、将来の再検討事項                               |

重大度は「影響 × 発生しやすさ」で判定し、迷ったら低い方に倒す（Severity インフレを防ぐ）。

## 指摘 1 件のフォーマット

各指摘は次のテンプレートに従う:

```markdown
### <ID>: <一行タイトル>【検証済み|確認推奨|要設計判断】

- 位置: `path/to/file.py:123`（複数箇所あれば列挙）
- 検出時 HEAD: `<12文字のshort-sha>` または `不明（旧形式）`
- 内容: 何が・どの条件（入力・状態・操作列）で起きるか
- 根拠: 読んだコードパス、実行した検証とその結果
- 再現: 実行した | 実行しなかった（<理由>） | 該当なし
  - コマンド: `<実行したコマンド>`
  - 場所: <PR head の隔離 worktree か一時ディレクトリと、そこに置いたもの>
  - 条件: <入力・環境>
  - 結果: <終了コードと出力の要点>
- 利用経路: 通常 | 限定的 | 不明 | 該当なし — <入口・入力・環境>
- 結果の種類: 機能停止 | 誤った結果 | 安全性 | 性能 | 保守性 | 文書 | その他（<何が止まる・誤るか>）
- PR 起因: 持ち込み | 顕在化 | 既存 | 不明（<根拠>）
- 同種箇所: 該当なし（<理由>） | 性質「<守るべき性質>」／範囲 <検索した範囲>／検索 `<コマンド>`／結果 <該当箇所の一覧、または「他に無し」>
- 前回の修正との関係: 該当なし | 前回の修正が足した仕組み | 規則の写し | 「同じ規則」の主張 | 不明（<説明>）
- 見直しの根拠: <判断 ID と新しい根拠>
- 推奨対応: 適切な責務境界での最小の修正案（あわせて固定すべきテスト）
```

- ID は Severity 別の連番（Critical: C-1、High: H-1、Medium: M-1、Low: L-1、Info: I-1）。Unverified candidates は `U-1` からの連番
- `再現` から `見直しの根拠` までの欄の値と、どの指摘で必須かは、形式の定義元の 4.2 節に従う。実行時の挙動についての Critical・High・Medium には `再現` を、実行時の挙動についての全指摘には `利用経路` と `結果の種類` を、全指摘には `PR 起因` を、Critical・High・Medium の欠陥には `同種箇所` を、判断の記録に前の巡がある場合の全指摘には `前回の修正との関係` を書く。`見直しの根拠` は `skip` の判断を active に戻す指摘だけに書く。必須でない欄は行ごと省いてよい。文書の指摘は `再現: 該当なし`・`利用経路: 該当なし`・`結果の種類: 文書` とする
- 「内容」には具体的な発生条件を必ず書く。「〜の可能性がある」だけの指摘は書かない
- 新規指摘の検出時 HEAD は今回の `$SHORT_HEAD` を設定する。継続指摘は検出時 HEAD を維持する。旧形式から移行する指摘で過去 HEAD が無い場合は `不明（旧形式）` とし、hash を生成・推測しない

## 優先順位

1. 実行時バグ
2. セキュリティ問題
3. 破壊的な挙動変更
4. 依存関係の互換性リスク
5. 不足しているテスト
6. 保守性リスク

## コメントしないこと

- 無害なフォーマット差分
- 命名の好み
- 根拠のない理論上の問題
- 差分と無関係な広範なリファクタリング
- 差分外の既存コードの問題（diff が顕在化させる場合を除く）
- 重要な不変条件を隠していないコメント不足
- リンタ・フォーマッタで機械的に検出できる指摘だけの列挙

## 出力

以下のテンプレートを使用する。指摘が 0 件の Severity セクションは省略する。件数表は active findings のみから計算する。重大度判定は active findings、確認不足判定は coverage と pending も参照する。

```markdown
- 対象: PR #<N> / head <12文字のshort-sha> / <YYYY-MM-DD>
- レビュアー: <モデル識別子>（ランタイム: <ランタイム>）

## Review history

| Reviewed at (UTC) | HEAD                  | Mode                  |
| ----------------- | --------------------- | --------------------- |
| <RFC3339 UTC>     | `<12文字のshort-sha>` | Initial または Update |

## Summary

（総評 2〜4 文。何をレビューし、何を実行検証したかを含める）

| Severity | 件数 |
| -------- | ---- |
| Critical | n    |
| High     | n    |
| Medium   | n    |
| Low      | n    |
| Info     | n    |

## Critical

## High

## Medium

## Low

## Info

（各指摘は「指摘 1 件のフォーマット」に従う）

## Review coverage

（読んだ範囲・読めなかった範囲・実行検証・未実施の検証・委譲状態と省略・中断理由を記載する。判断の記録の集約の結果（記録なし・読めなかった理由を含む）と前回の修正の範囲も書く。「実行した確認」には、入口ごとに「<条件> → 動く／止まる（<要点>）」を 1 行で書く）

## Unverified candidates

（各候補を `### U-<n>: <一行の疑い>` の見出しにし、検出時 HEAD・位置・具体的な疑い・確認済み根拠・不足根拠・次の確認方法を記載する。なければ「なし」と書く）

## Pending previous findings

（過去 ID・タイトル・元 Severity・検出時 HEAD・前回内容と根拠・今回未確認の理由を記載する。該当なしなら省略可）

## Decided findings

（判断の記録で `skip` の問題のうち、新しい根拠が無いもの。各指摘に判断 ID・位置・検出時 HEAD・新しい根拠（なし。見直す条件）を書く。件数表・重大度判定・Merge recommendation に数えない。該当なしなら省略可）

## Test suggestions

（番号付きリスト。各項目にどの指摘（ID）を固定するテストかを明記する）

## Review timing

（開始 UTC・全体予算・調査期限・draft 時点経過・phase 内訳・委譲時刻と状態・超過理由を記載する）

## Merge recommendation

（下記基準で 1 つを選び、理由を 1 文添える）

## Resolved findings

### <過去のID>: <過去の指摘タイトル>

- 検出時 HEAD: `<12文字のshort-sha>` または `不明（旧形式）`
- 解消確認時 HEAD: `<今回の12文字のshort-sha>`
- 確認根拠: <現在のコードパスまたは実行検証による根拠>
```

- Review history の時刻は `$REVIEWED_AT`（`date -u +"%Y-%m-%dT%H:%M:%SZ"`）を使う。HEAD は `$SHORT_HEAD`（12 文字）。Mode は `$PREVIOUS_REVIEW` が空なら `Initial`、snapshot があれば `Update`
- 既存 Review history 行と既存 Resolved findings は削除・並べ替えず、今回分だけ追記する。同じ HEAD でも追記する
- Resolved findings が無い初回で解消も無い場合はセクションを省略してよい。更新で既存 Resolved findings がある場合は維持する
- `レビュアー` の行には、ランタイムが提示した正確なモデル識別子（`create` の `--model-name` に渡した値。Codex では `create` が session metadata から確定した値）と、ランタイムの小文字の名前（Claude Code は `claude-code`、Devin は `devin`、Codex は `codex`、pi は `pi`）を書く（形式の定義元 3 章）
- Merge recommendation は `Request changes`・`Needs manual verification`・`Approve` のどれかをそのまま先頭に書き、続けて理由を 1 文書く
- `## Review history` の見出しと 3 つの列は変えない（PR 修正ループが読む）

Merge recommendation の判定基準:

- **Request changes**: 【検証済み】の Critical / High が 1 件以上ある
- **Needs manual verification**: 【検証済み】の Critical / High がなく、active な【確認推奨】の High 以上・重要な未検証候補・未再検証の過去指摘・必要な検証の未実施・差分の実質的な未読箇所がある
- **Approve**: 上記に該当せず、【検証済み】の Critical / High が 0 件で残る指摘が Medium 以下または【要設計判断】のみ。補助委譲の省略・中断だけで本体が必要範囲を確認済みなら判定を悪化させない
- 実行時の挙動についての Critical / High は、実行した再現が無ければ【確認推奨】になるため、Request changes の根拠にならず、Needs manual verification の条件（active な【確認推奨】の High 以上）に入る。Decided findings は件数・判定に数えない

## 候補一覧の JSON

レビューファイルの指摘を、機械で読める候補一覧（[review-findings](../../../.agents/review-findings.md) の `kind: "candidates"`、`source: "reviewer"`）にも書く。review-verify がこれを読み、全レビュアーの候補を確かめてまとめる。

- 書く場所は `create` が返した `$FINDINGS_DRAFT` だけにする。保存は手順 8 の `save --state "$STATE_FILE" --findings` で行う。helper が候補一覧を検査してレビューファイルと突き合わせてから、レビューファイルと一緒に `findings/<model>-<HEAD 先頭 12 文字>.json` に保存する。どちらかの検査に通らなければ、どちらも保存しない
- `findings` はレビューファイルの active な指摘（Critical〜Info）と同じ ID・重大度・位置にし、`unverified_candidates` は Unverified candidates と同じ ID にする。Decided・Pending・Resolved は入れない
- 指摘ごとに、レビューファイルの欄（再現・利用経路・結果の種類・PR 起因・同種箇所・前回の修正との関係）の値に加えて、`failure_scenario`（入口・入力・環境・操作の順番・期待する結果・実際の結果）、`property`（守るべき性質）、`variants`、`statement_sites` を書く。`suggested_fix` には推奨対応を書くが、仮説として書き、確かめていないことを確かめたと書かない
- `reviewed_head` と `base` は固定した `$PR_HEAD` と merge-base（`$WT` で `origin/<baseRefName>` との merge-base を求める。一時 clone でも `origin/<baseRefName>` がある）の 40 文字、`skill` は読んだ SKILL.md のリポジトリ相対パスと `sha256sum` の値、`timing` は Review timing と同じ開始・終了・秒数、`coverage` は読んだ範囲・実行した確認・判断しなかったもの（`declined`）にする
- 保存の前に、`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate "$FINDINGS_DRAFT"` と `uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" check-pair "$DRAFT" "$FINDINGS_DRAFT"` で確かめる（`save` も同じ検査をする）
- 検査に通らず、予約枠の中で直せないときは、`save --state "$STATE_FILE"`（`--findings` なし）でレビューファイルだけを保存し、Review coverage に「候補一覧の JSON なし（<理由>）」と書く。review-verify はそのレビューファイルを自由記述として読む。`--findings` なしの `save` は、同じ HEAD の古い候補一覧を消す（新しいレビューファイルと食い違う一覧を残さない）
- 秘密の値を書かない

## 出力前セルフチェック

- `PR_HEAD`、`gh pr diff`、`$WT` が同じ headRefOid に対応しているか（3 地点の HEAD consistency check がすべて成功したか）
- 自モデルの `$PREVIOUS_REVIEW` 以外（ライブ `$DESTINATION`、他モデルのレビュー本文）を読んでいないか。既存 review 本文をサブエージェントへ渡していないか
- Review history に UTC、12 文字 HEAD、Mode（`Initial` または `Update`）が今回分として 1 行だけ追加されているか。既存行を削除・並べ替えていないか
- active 指摘の検出時 HEAD が維持または新規設定されているか。旧形式の不明 hash を生成していないか（`不明（旧形式）` を使う）
- 解消済み指摘が active counts から除かれ、Resolved findings に存在する（検出時 HEAD・解消確認時 HEAD・確認根拠付き）か
- 未再検証の指摘を Resolved にせず Pending previous findings に保持したか。新規 ID が active / pending / resolved 全体で ID の衝突を避けているか
- Review coverage・Unverified candidates・Pending previous findings・Review timing を記載したか（Pending previous findings は該当なしなら省略可）
- 最終応答に save/cleanup の結果と開始からの経過・全体実時間を記載したか
- 件数表と本文の active 指摘数が一致しているか
- 全指摘に位置（`file:line`）・具体的な発生条件・確度ラベルがあるか
- 各指摘に反証を試みたか
- `./scripts/ci/verify.sh` を実行していないか。verify.sh 以外の検証は実行してよい
- 「コメントしないこと」に該当する指摘が紛れていないか
- 親の `reviews/<owner>/<repo>/#<PR番号>-<変換後ブランチ名>/`（旧配置を含む）と `$WT` 側の `reviews/` にある他モデルのレビュー本文を、自分でもサブエージェント経由でも開いたり検索対象に含めたりしていないか
- Merge recommendation が判定基準と整合しているか。重大度判定は active findings、確認不足判定は coverage と pending も参照する
- PR を `review_target.py resolve` で解決し、`create --target "$TARGET_JSON"` に渡したか。番号だけの指定を親の `origin` 以外のリポジトリに当てはめていないか。resolve の終了コードを区別して報告したか
- `create` が返した `model_name`、`draft`、`destination`、`previous_review` を変更・再構築せず使用したか
- 正確な `$MODEL_NAME` を `--model-name "$MODEL_NAME"` で渡し、filename から推測していないか
- `save` を `--state "$STATE_FILE"` と `--findings` だけで実行し、caller-selected path を渡していないか
- 候補一覧の JSON をレビューファイルと同じ指摘（ID・重大度・位置）で書き、`variants`・`statement_sites`・`coverage.declined` を埋めて `--findings` で保存したか。保存できなかったときは、Review coverage に「候補一覧の JSON なし」と理由を書いたか
- `save` の返却した destination が存在し、最終応答にその完全パスを記載したか
- 同じ PR・モデルの再レビューで既存ファイルの内容全体を上書きし、別名ファイルを作っていないか
- レビュー成果物が `create` が返した `$DESTINATION` に書かれ、`$WT` 配下に無いか
- `git clean`、強制 checkout/reset を実行していないか。worktree の削除を `cleanup` 以外の手段で行っていないか
- 保存前に検証（確定 `$DESTINATION` のフィンガープリントが不変）が成功し、`save` の出力先が存在するか
- あとで見返す必要がある根拠をレビュー本文に転記し、`$WT` とセッションディレクトリにしか無い証跡ファイルに依存していないか
- `save` の成功後に `cleanup --state "$STATE_FILE"` を実行し、worktree・セッションディレクトリが削除されたか。ref の `pr_ref_status` を確認し、`repinned` または停止確認不能で省略した場合は、理由と残した ref の完全名を報告したか
- `cleanup` が失敗した場合に `git worktree remove`・`git update-ref -d`・`rm -rf` を手で組み立てず、停止してパスと残った `refs/pr-review/<PR_NUMBER>` の完全名を報告したか
- 最終応答に `$DESTINATION` の完全パスと削除したセッションディレクトリ・ref の結果を記載し、`$WT` 配下のパスを参照していないか（`repinned` または省略時は理由と残した ref の完全名を報告する）
- `- 対象:` の次に `- レビュアー:` の行（正確なモデル識別子とランタイム）があるか
- 実行時の挙動についての Critical・High・Medium の【検証済み】に、実行した再現（コマンド・場所・条件・結果）があるか。再現の無いものを【確認推奨】にし、足りない根拠を書いたか
- 外部からの入力・新しい作業環境を扱うコードで、入力・環境の変化を試したか（試せなければ未実施の検証に書いたか）。「実行した確認」で「動く」と「止まる」を分けたか
- 同じ原因の箇所を 1 件の指摘にまとめ、`同種箇所` に実際に実行した検索のコマンドを書いたか
- 判断の記録を集約したか（できなければ理由を Review coverage に書いたか）。前回の修正の範囲を求め、足した仕組み・規則の写し・「同じ規則」の主張を確かめたか
- `skip` の判断と同じ問題を、新しい根拠なしに active にしていないか。Decided findings を件数表・判定に入れていないか
- 読めなかった範囲が残るのに Approve にしていないか
